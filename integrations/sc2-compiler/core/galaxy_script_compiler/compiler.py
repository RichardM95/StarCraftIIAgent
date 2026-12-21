"""
Modified by StarCraftIIAgent: optional function syntax replay, reduction dispatch and call conversion proofs.
Standalone StarCraft II Galaxy Script compiler front-end:
- LALR(1) parser state machine driven by tables.json
- Contextual error diagnostics (all 105 compile-time error codes)
- Full AST semantic, type, l-value, const, and memory-limit validation
- Built-in registry of 2,874 StarCraft II Galaxy native function signatures
"""
from __future__ import annotations
import json
from functools import lru_cache
import os
from pathlib import Path
from types import MappingProxyType
from dataclasses import dataclass, field, replace
from typing import Callable, Optional

from . import addressing, bytecode, emission, expressions, jump_bounds, layout_trace
from .expressions import ExprNode
from .source_text import prepare_source
from .input_evidence import check_read_path
from .control_flow import Flow
from .diagnostics import CheckResult, Diagnostic, ERROR_DESCRIPTIONS
from .linker import LinkRecords
from .official import OfficialLibraries
from .include_paths import decode_include, galaxy_path, script_prefixes
from .source_text import HOST_SOURCE_LIMIT, source_size
from .lexer import (
    GalaxyLexer,
    KEYWORDS,
    OPS_2,
    TOK_EOF,
    TOK_GLOBAL_VAR,
    TOK_NATIVE_FUNC,
    TOK_NEW_IDENT,
    TOK_STRUCT_FIELD,
    TOK_STRING_LIT,
    TOK_TYPEDEF_SYM,
    TOK_USER_FUNC,
    Token,
)
from .symbols import GlobalSymbols, Symbol
from .typesys import GType, TypeSystem

_PARSER_CAPACITY = 10000  # 0xACAA87 and 0xACD396
_RETAIN_TOKEN = frozenset((TOK_STRING_LIT, OPS_2["&&"], OPS_2["||"], *(KEYWORDS[name] for name in ("if", "while", "do", "for", "return", "break", "continue"))))

@lru_cache(maxsize=1)
def load_tables() -> dict:
    with open(os.path.join(os.path.dirname(__file__), "tables.json"), encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def error_ids() -> dict[str, int]:
    return {name: int(code) for code, name in load_tables()["errors"].items()}


@lru_cache(maxsize=1)
def _native_signatures():
    """Share only immutable descriptors. Each compilation owns its types and symbols."""
    return MappingProxyType({
        native["name"]: (native["ret"] or "-", tuple(native["params"]), index)
        for index, native in enumerate(load_tables()["natives"])
    })


@dataclass(slots=True)
class StmtNode:
    # Semantic virtual slots on the original statement tree. A sequence
    # delegates +40 to its latest child even if that child never executes.
    returns: bool = False          # +40
    warns: bool = False            # +48 on this node
    child_warns: bool = False      # +48 on the latest child, queried by ACE2A0
    constant_recovery: bool = False  # unresolved +32 request in the emitted tree
    terminates: bool = False       # control-flow facts used for inline/link analysis
    has_unreachable: bool = False
    single_return: Optional[ExprNode] = None
    inline_reads: tuple[Symbol, ...] | None = None
    layout: jump_bounds.Layout = jump_bounds.UNKNOWN
    flow: Flow = Flow.NEXT
    inline_barrier: bool = False
    blockers: dict | None = None
    inline_suffix: tuple | None = ()
    direct_return_value: int | None = None


@dataclass
class GalaxyCompiler:
    """Reusable compiler configuration. Each compile call starts a fresh translation unit."""

    include_dirs: Optional[list[str]] = None
    include_resolver: Optional[Callable[[str], Optional[tuple[str, str]]]] = None
    load_builtin_natives: bool = True
    strict_includes: bool = False
    allow_unknown_externs: Optional[bool] = None
    max_errors: int = 100
    official: Optional[OfficialLibraries] = None
    standalone_script: bool = field(default=False, kw_only=True)
    include_digests: bool = field(default=False, kw_only=True)
    read_roots: tuple[str, ...] | None = field(default=None, kw_only=True)
    layout_backend: str = field(default="auto", kw_only=True)

    GLOBAL_MEMORY_LIMIT = 0x1000000
    GLOBAL_RESERVED_BYTES = 4  # 0xAC65C5 reserves the null address
    LOCAL_MEMORY_LIMIT = 0x7FFF

    def __post_init__(self) -> None:
        self._check_limit()
        self.include_dirs = [os.path.abspath(d) for d in self.include_dirs or [] if d]

    def _check_limit(self) -> None:
        if type(self.max_errors) is not int or self.max_errors < 1:
            raise ValueError("max_errors must be a positive integer")
        if self.layout_backend not in ("auto", "layout", "records"):
            raise ValueError("layout_backend must be auto, layout or records")

    def compile(self, filename: str, source: str) -> CheckResult:
        from .backend import compile_unit
        self._check_limit()  # A reusable configuration may have changed.
        return compile_unit(self, filename, source)


_PRIM_MAP = MappingProxyType({
    17: "?", 18: "1", 19: "'", 20: "2", 21: "{", 22: "3", 23: "4", 24: "s",
    26: "a", 27: "i", 28: "e", 29: "j", 30: "b", 31: "z", 32: "c", 33: "M",
    34: "k", 35: "q", 36: "h", 37: "m", 38: "o", 39: "l", 40: "p", 41: "r",
    42: "R", 43: "n", 44: "d", 45: "x", 46: "t", 47: "y", 48: "T", 49: "U",
    50: "f", 51: "u", 52: "v", 53: "W", 54: "w", 55: "g", 64: "-",
})
_PASS_THROUGH = frozenset((12, 13, 14, 59, 60, 61, 62, 63, 122, 140, 146, 147, 163, 164, 165, 166, 187, 210, 211, 215, 251))


class _Compilation:
    """Mutable lexer, symbols and diagnostics owned by exactly one check."""

    def __init__(self, config: GalaxyCompiler, *, capture=None) -> None:
        self._config = config
        self._capture = capture
        self._layout_backend = config.layout_backend
        self.bison = load_tables()["bison"]
        self.err_to_id = error_ids()
        self.ts = TypeSystem()

        # Helper to safely extract GType / ExprNode
        def as_type(obj: object) -> GType:
            return obj if isinstance(obj, GType) else self.ts.prim("4")

        def as_expr(obj: object) -> ExprNode:
            if isinstance(obj, ExprNode):
                return obj
            return ExprNode(self.ts.prim("4"))

        # Reset expected error helper (LABEL_178 in C sets *(compiler+40) = e_syntaxError)
        def reset_err() -> None:
            self.expected_error = "e_syntaxError"

        self._reduction_helpers = as_type, as_expr, reset_err

        self.include_dirs = list(config.include_dirs or ())
        self._read_roots = (None if config.read_roots is None
                            else tuple(Path(root).resolve() for root in config.read_roots))
        self.include_resolver = config.include_resolver
        self.include_digests = config.include_digests
        self.official = config.official
        self.standalone_script = config.standalone_script
        self._missing_mods = self.official.unresolved_mods if self.official else {}
        self._unknown_parents = self.official.report["unknown_parents"] if self.official else []
        self._incomplete_mod_graph = bool(self._missing_mods or self._unknown_parents)
        self._official_sources: set[str] = set()
        self.strict_includes = config.strict_includes
        self.allow_unknown_externs = config.allow_unknown_externs
        self.max_errors = config.max_errors
        self._suppressed_errors = 0
        self._jump_sites: list[dict] = []
        self._unmeasured: list[dict] = []
        self._function_layouts: list[dict] = []
        self._unmeasured_globals: list[dict] = []

        self.errors: list[Diagnostic] = []
        self.warnings: list[Diagnostic] = []
        self._included_files: set[str] = set()
        self._frozen_includes: dict[str, tuple[str, dict]] = {}
        self._replay = False
        self._check_constant_requests = False
        self._uncertain_selection = False
        self._function_constant_error = False
        self._loaded_includes: list[dict[str, object]] = []
        self._missing_includes: list[str] = []
        self._missing_include_details: list[dict[str, object]] = []
        self._stubbed_includes: list[dict[str, str]] = []
        self._external_symbols: set[str] = set()
        self._inferred_externs: dict[str, dict[str, object]] = {}
        self._undeclared_calls: dict[str, tuple[str, int, int]] = {}
        self._failed_call: tuple[str, int] | None = None
        self._unregistered_natives: set[str] = set()
        self._references = LinkRecords()
        self._jump_checks = 0
        self._image = bytecode.ImageSize()
        self._jump_overflow: jump_bounds.Overflow | None = None
        self._global_overflow: jump_bounds.Overflow | None = None
        self._parser_states: list[int] = [0]

        # Symbol tables
        self.symbols = GlobalSymbols()
        self.locals: Optional[dict[str, Symbol]] = None
        self.active_struct: Optional[GType] = None        # set during struct decl or after '.'
        self.declaring_struct: Optional[GType] = None     # set only during struct { ... } definition
        self.in_params: bool = False
        self._param_offset = -12
        self.current_func_ret: Optional[GType] = None
        self.current_func_sym: Optional[Symbol] = None
        self._body_start: tuple[str, int, int] | None = None
        self._track_inline = False
        self.loop_depth: int = 0
        self.global_mem_bytes: int = 0
        self.string_literal_bytes = 0
        self.local_mem_bytes: int = 0
        self._local_offset = 0

        # Contextual syntax error code override for pending grammar productions
        self.expected_error = "e_syntaxError"

        self.engine_natives = _native_signatures() if config.load_builtin_natives else {}

        self.lexer = GalaxyLexer(self._classify_ident, self._report_lex)

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------
    def _report_lex(self, code: str, filename: str, line: int, col: int, detail: Optional[str], severity: str) -> None:
        self._add_diag(code, filename, line, col, detail=detail, severity=severity)

    def _report_code(self, code: str, detail: Optional[str] = None, severity: str = "error",
                     category: str = "source") -> None:
        f, l, c = self.lexer.current_loc()
        self._add_diag(code, f, l, c, detail=detail, severity=severity, category=category)

    def _report_conversion(self, code: str, expected: GType, value: ExprNode, detail: str) -> None:
        target = expected.strip_const()
        actual = value.gtype.strip_const()
        reason = None
        if target.kind == "funcref" and actual.is_func_like():
            difference = target.signature_difference(actual)
            if difference:
                name = f" {value.sym.name}" if value.sym else ""
                reason = "callback_signature_mismatch"
                detail = f"{detail} (callback{name} differs at {difference})"
        self._add_diag(code, *self.lexer.current_loc(), description=reason,
                       detail=detail, expression=value.source_range())

    def _add_diag(
        self,
        code: str,
        filename: str,
        line: int,
        col: int,
        detail: Optional[str] = None,
        severity: str = "error",
        category: str = "source",
        description: Optional[str] = None,
        expression: dict | None = None,
        failed_call: bool = False,
    ) -> None:
        if severity == "error" and len(self.errors) >= self.max_errors:
            self._suppressed_errors += 1
            return
        msg_en, hint_zh = ERROR_DESCRIPTIONS.get(description or code, (code, ""))
        err_id = self.err_to_id.get(code)
        src_line = self.lexer.get_source_line(filename, line)
        editor_line = None
        if code == "e_noDataRefGlobals":
            editor_line = self.lexer.editor_line_at_terminator()
        elif code == "e_illegalArraySize":
            editor_line = self.lexer.editor_line_in_package(self._frozen_includes.values())
        elif (code == "e_errorParsingFunction" and len(self._loaded_includes) == 1
              and len(self._included_files) == 1 and self._input["raw_sha256"] == self._input["sha256"]):
            row = self._loaded_includes[0]
            if row["raw_sha256"] == row["text_sha256"] and any(t for t, _ in self._frozen_includes.values()):
                editor_line = self.lexer.editor_line_after_include(row)
        diag = Diagnostic(
            severity=severity,
            code=code,
            code_id=err_id,
            file=filename,
            line=line,
            column=col,
            message=msg_en,
            hint_zh=hint_zh,
            detail=detail,
            reason=description,
            source_line=src_line,
            category=category,
            expression=expression,
            editor_line=editor_line,
        )
        diag.editor_order = len(self.warnings) + len(self.errors)
        if self._failed_call is not None:
            if failed_call:
                diag.editor_code = "e_errorParsingFunction"
                diag.editor_order = self._failed_call[1]
            else:
                diag.editor_order += 1
        if severity == "warning":
            self.warnings.append(diag)
        else:
            self.errors.append(diag)

    # ------------------------------------------------------------------
    # Contextual identifier classification (type/typedef/native/const/var/func)
    # ------------------------------------------------------------------
    def _token_has_explicit_action(self, state: int, tok_id: int) -> bool:
        b = self.bison
        yyn = b["yypact"][state]
        if yyn == b["YYPACT_NINF"]:
            return False
        sym = b["yytranslate"][tok_id] if tok_id <= 0x160 else 2
        idx = yyn + sym
        if 0 <= idx <= b["YYLAST"] and b["yycheck"][idx] == sym:
            act = b["yytable"][idx]
            return act != 0 and act != b["YYTABLE_NINF"]
        return False

    def _use_lenient_externs(self) -> bool:
        if self.allow_unknown_externs is not None:
            return self.allow_unknown_externs
        return not self.strict_includes and bool(self._missing_includes or self._incomplete_mod_graph)

    def _can_shift_identifier(self, states: list[int], token: int,
                              reductions: list[int] | None = None) -> bool:
        """Probe Bison default reductions without running semantic actions."""
        b = self.bison
        symbol = b["yytranslate"][token]
        stack = states.copy()
        while len(stack) < _PARSER_CAPACITY:
            state = stack[-1]
            offset = b["yypact"][state]
            index = offset + symbol
            if offset != b["YYPACT_NINF"] and 0 <= index <= b["YYLAST"] and b["yycheck"][index] == symbol:
                action = b["yytable"][index]
                if action >= 0 or action == b["YYTABLE_NINF"]:
                    return action > 0
                rule = -action
            else:
                rule = b["yydefact"][state]
            if not rule:
                return False
            if reductions is not None:
                reductions.append(rule - 2)
            count = b["yyr2"][rule]
            if count:
                del stack[-count:]
            lhs = b["yyr1"][rule] - b["YYNTOKENS"]
            index = b["yypgoto"][lhs] + stack[-1]
            target = b["yydefgoto"][lhs]
            if 0 <= index <= b["YYLAST"] and b["yycheck"][index] == stack[-1]:
                target = b["yytable"][index]
            stack.append(target)
        return False

    def _record_inferred_extern(self, name: str, inferred_kind: str, filename: str, line: int, col: int) -> None:
        self._external_symbols.add(name)
        entry = self._inferred_externs.get(name)
        if entry is None:
            self._inferred_externs[name] = {
                "name": name,
                "inferred_kind": inferred_kind,
                "file": filename,
                "line": line,
                "column": col,
                "count": 1,
            }
        else:
            entry["count"] = int(entry["count"]) + 1

    def _classify_ident(self, name: str, filename: str, line: int, col: int) -> tuple[int, object]:
        # 1. If looking up a struct member (after '.' or inside struct { ... }), check active_struct fields
        if self.active_struct is not None:
            if name in self.active_struct.fields:
                ft, _ = self.active_struct.fields[name]
                return TOK_STRUCT_FIELD, Symbol(name=name, kind=TOK_STRUCT_FIELD, gtype=ft)
            # If accessing a field on an external 'any' struct, allow any field name
            if self.active_struct.kind == "any":
                return TOK_STRUCT_FIELD, Symbol(name=name, kind=TOK_STRUCT_FIELD, gtype=self.ts.any_type, is_external=True)

        # 2. Look up the current file, then the shared namespace.
        sym = self.symbols.lookup(name, filename, self.locals)
        # 3. Bind an engine native only if no declaration matched.
        if sym is None and name in self.engine_natives:
            # Register on first mention, including a declaration or function reference.
            ret, params, index = self.engine_natives[name]
            signature = self.ts.make_func(self.ts.prim(ret), [self.ts.prim(p) for p in params], is_native=True)
            sym = Symbol(name=name, kind=TOK_NATIVE_FUNC, gtype=signature, native_index=index)
            self.symbols.declare(sym)
        if sym is not None:
            return sym.kind, sym

        # Lookup uses the post-lookahead domain, whereas a newly declared
        # name needs its physical origin for missing-definition diagnostics.
        if self.lexer.current is not None:
            filename = self.lexer.current.filename

        # 4. In lenient-externs mode (e.g. missing TriggerLibs/custom libs), disambiguate via Bison state!
        # Even with strict gates, recover through an unresolved reference after a missing
        # include so that independent errors in the rest of the function are still checked.
        state = self._parser_states[-1]
        if (self._missing_includes or self._incomplete_mod_graph or self.allow_unknown_externs) and not self._token_has_explicit_action(state, TOK_NEW_IDENT):
            nxt = self.lexer.peek_next_non_ws()
            # A declaration can accept a new name after default reductions.
            # The parse loop resolves the remaining ambiguity for function calls.
            if nxt == "(" or self._can_shift_identifier(self._parser_states, TOK_NEW_IDENT):
                return TOK_NEW_IDENT, Symbol(name=name, kind=TOK_NEW_IDENT, defined_file=filename, defined_line=line)
            accepts_func = self._token_has_explicit_action(state, TOK_USER_FUNC)
            accepts_var = self._token_has_explicit_action(state, TOK_GLOBAL_VAR)
            type_follows = nxt.isascii() and (nxt.isalpha() or nxt in ("[", ">"))
            if type_follows and self._token_has_explicit_action(state, TOK_TYPEDEF_SYM):
                self._record_inferred_extern(name, "type", filename, line, col)
                return TOK_TYPEDEF_SYM, Symbol(name=name, kind=TOK_TYPEDEF_SYM, gtype=self.ts.any_type, is_external=True)
            if accepts_func and not accepts_var:
                self._record_inferred_extern(name, "function", filename, line, col)
                return TOK_USER_FUNC, Symbol(name=name, kind=TOK_USER_FUNC, gtype=self.ts.any_func, is_external=True)
            if accepts_var or self.locals is not None:
                self._record_inferred_extern(name, "variable", filename, line, col)
                return TOK_GLOBAL_VAR, Symbol(name=name, kind=TOK_GLOBAL_VAR, gtype=self.ts.any_type,
                                              unresolved_constant=True, is_external=True)

        # 5. Brand-new identifier
        return TOK_NEW_IDENT, Symbol(name=name, kind=TOK_NEW_IDENT, defined_file=filename, defined_line=line)

    def _declare_global_variable(self, sym: Symbol, var_type: GType, *, is_static: bool = False) -> None:
        sym.kind = TOK_GLOBAL_VAR
        sym.gtype = var_type
        # c88 uses the active file at reduction after ';' (ACB41D).
        # The symbol's physical declaration remains in its original file.
        self.symbols.declare(sym, private_file=self.lexer.visibility_file() if is_static else None)
        if var_type.is_const_compile_time_primitive():
            return
        sym.offset = self.global_storage_bytes
        self._reserve_global(var_type.size)

    @property
    def global_storage_bytes(self) -> int:
        return GalaxyCompiler.GLOBAL_RESERVED_BYTES + self.global_mem_bytes + self.string_literal_bytes

    def _reserve_global(self, size: int, *, literal: Token | None = None) -> bool:
        # The symbol table and both literal allocations share context +0x18.
        end = self.global_storage_bytes + size
        if size < 0:
            end &= 0xFFFFFFFF  # Error recovery after a negative dimension.
        if end >= GalaxyCompiler.GLOBAL_MEMORY_LIMIT:
            if literal is not None:
                self._add_diag("e_noGlobalMemory", literal.file, literal.line, literal.col)
            else:
                self._report_code("e_noGlobalMemory")
            return False
        if literal is not None:
            self.string_literal_bytes += size
        elif size > 0:
            self.global_mem_bytes += size
        return True

    # ------------------------------------------------------------------
    # Include path resolution and deduplication
    # ------------------------------------------------------------------
    @staticmethod
    def _find_case_insensitive_path(base_dir: str, rel_path: str) -> Optional[str]:
        direct = os.path.join(base_dir, rel_path)
        if os.path.isfile(direct):
            return direct
        if not os.path.isdir(base_dir):
            return None
        cur = base_dir
        parts = [p for p in rel_path.replace("\\", "/").split("/") if p]
        for part in parts:
            nxt = os.path.join(cur, part)
            if os.path.exists(nxt):
                cur = nxt
                continue
            try:
                entries = os.listdir(cur)
            except OSError:
                return None
            part_l = part.lower()
            matched = next((e for e in entries if e.lower() == part_l), None)
            if matched is None:
                return None
            cur = os.path.join(cur, matched)
        return cur if os.path.isfile(cur) else None

    def _push_include(self, key: str, name: str, path: str, source: str, origin: dict) -> None:
        if source_size(source) > HOST_SOURCE_LIMIT:
            self._missing_includes.append(key)
            self._missing_include_details.append({"include": name, "attempted_paths": [path],
                                                  "reason": "include_too_large", **origin})
            self._report_code("e_cantFindInclude", detail=f"{name} exceeds 64 MiB", category="dependency")
            return
        text, evidence = prepare_source(source)
        if self.official is not None:
            self.official.check_script_origin(origin, path, evidence["raw_sha256"])
        self._loaded_includes.append({
            "include": name, "resolved_path": path, **origin,
            "sha256": evidence["raw_sha256"], "raw_sha256": evidence["raw_sha256"],
            "text_sha256": evidence["sha256"],
            "utf8_valid": "invalid_utf8" not in evidence["issues"], "issues": evidence["issues"],
        })
        self._frozen_includes[key] = (text, self._loaded_includes[-1])
        if text:
            self.lexer.push_source(path, text)
            if "local_package" in origin and not evidence["issues"]:
                # The lexer sees normalized text. Count original LF endings
                # before CRLF can become indistinguishable from a bare LF.
                end = source.find("\r")
                self.lexer.current.package_lf_prefix = source.count("\n", 0, end if end >= 0 else len(source))

    def _resolve_include(self, inc_path: str) -> bool:
        norm = inc_path.replace("\\", "/")
        norm_with_ext = galaxy_path(norm)
        key = norm_with_ext.lower()
        if key in self._included_files:
            return True
        # A94EC0 registers the logical name before asking the host to load it.
        self._included_files.add(key)

        attempted: list[str] = []
        filename, line, column = self.lexer.current_loc()
        origin = {"from_file": filename, "line": line, "column": column}
        if self._replay:
            frozen = self._frozen_includes.get(key)
            if not frozen or any(frozen[1][k] != v for k, v in origin.items()):
                self._input["issues"].append("constant_replay_drift")
                return True
            text, row = frozen
            self._loaded_includes.append(row)
            if text:
                self.lexer.push_source(row["resolved_path"], text)
            return True
        if (self._read_roots is not None or self.include_resolver is not None or filename in self._official_sources) and (
                norm.startswith("/") or ":" in norm or ".." in norm.split("/")):
            self._missing_includes.append(norm_with_ext)
            self._missing_include_details.append({"include": norm_with_ext, "attempted_paths": [], **origin})
            self._report_code("e_cantFindInclude", detail=f"invalid package-relative include: {inc_path}",
                              severity="error" if self.strict_includes else "warning", category="dependency")
            return True

        # 1. Custom resolver (e.g. MPQ / .SC2Map / directory map)
        if self.include_resolver is not None:
            res = self.include_resolver(norm_with_ext)
            if hasattr(self.include_resolver, "last_attempted"):
                for ap in getattr(self.include_resolver, "last_attempted"):
                    if ap not in attempted:
                        attempted.append(ap)
            if res is not None:
                fname, content = res
                self._push_include(key, inc_path, fname, content, origin)
                return True

        # A component map and an MPQ share one virtual namespace. Only loose
        # scripts acquire an extra search directory from their physical path.
        search_dirs: list[str] = []
        if self.include_resolver is None and self.lexer.current is not None:
            cur_file = self.lexer.current.filename
            # Avoid extracting a pseudo-directory from "<inline.galaxy>" or "map.SC2Map!MapScript.galaxy"
            archive_member = "!" in cur_file and not os.path.isfile(cur_file)
            if cur_file not in self._official_sources and not archive_member and not (cur_file.startswith("<") and cur_file.endswith(">")):
                cur_dir = os.path.dirname(cur_file)
                if cur_dir and os.path.isdir(cur_dir):
                    search_dirs.append(cur_dir)
        for d in self.include_dirs:
            if d and d not in search_dirs:
                search_dirs.append(d)

        prefixes = self.official.script_prefixes if self.official else script_prefixes()
        for d in search_dirs:
            for prefix in prefixes:
                candidate = prefix + norm_with_ext
                display_cand = os.path.join(d, candidate)
                if display_cand not in attempted:
                    attempted.append(display_cand)
                check_read_path(display_cand, self._read_roots)
                found = self._find_case_insensitive_path(d, candidate)
                if found is not None:
                    check_read_path(found, self._read_roots)
                    with open(found, "rb") as stream:
                        content = decode_include(stream.read())
                    self._push_include(key, inc_path, os.path.abspath(found), content, origin)
                    return True

        if self.official is not None:
            selected = self.official.find(norm_with_ext)
            if selected:
                package, path = selected
                with open(path, "rb") as stream:
                    content = decode_include(stream.read())
                self._official_sources.add(str(path))
                owner = "published_package" if package.startswith("bnet:") else "official_package"
                if package in self.official.report["local_packages"]:
                    owner = "local_package"
                self._push_include(key, inc_path, str(path), content, {owner: package, **origin})
                return True

        # Record missing include; distinguish TriggerLibs/natives builtin-signatures-only stub!
        self._missing_includes.append(norm_with_ext)
        self._missing_include_details.append({"include": norm_with_ext, "attempted_paths": attempted, **origin})
        tried_hint = f"; tried: {', '.join(attempted[:4])}" if attempted else "; no search directories configured"
        if len(attempted) > 4:
            tried_hint += f" (+{len(attempted) - 4} more)"

        if key == "triggerlibs/natives.galaxy" and self.engine_natives:
            self._stubbed_includes.append({
                "include": norm_with_ext,
                "reason": "builtin_native_signatures_only",
                "note": (
                    f"{len(self.engine_natives):,} engine native function signatures are available, but constants/typedefs/structs "
                    "from TriggerLibs/natives.galaxy (e.g. c_maxPlayers) are NOT loaded."
                ),
            })
            detail = (
                f"{inc_path} (file not found; built-in native function signatures are loaded, "
                f"but natives.galaxy constants/typedefs such as c_maxPlayers are missing; "
                f"pass -I pointing to the directory containing TriggerLibs{tried_hint})"
            )
            self._report_code("e_cantFindInclude", detail=detail,
                              severity="error" if self.strict_includes else "warning", category="dependency")
            return True

        parent_hint = (
            "pass -I pointing to the parent directory containing TriggerLibs"
            if key.startswith("triggerlibs/")
            else "pass -I/--include-dir to resolve"
        )
        self._report_code("e_cantFindInclude", detail=f"{inc_path} ({parent_hint}{tried_hint})",
                          severity="error" if self.strict_includes else "warning", category="dependency")
        return True

    # ------------------------------------------------------------------
    # Main Entrypoint: LALR(1) Parse Loop
    # ------------------------------------------------------------------
    def compile(self, filename: str, source: str) -> CheckResult:
        text, self._input = prepare_source(source)
        return self._parse_unit(filename, text)._result(filename)

    def _parse_unit(self, filename: str, source: str) -> _Compilation:
        """Replay for a late AC99F0 conflict or an uncaptured arithmetic request.

        The original emits global initializers before any function, so
        a later public definition can change a stored const object's +32
        read. Replay from this exact snapshot, without a second resolution.
        """
        self._parse(filename, source)
        late = self.symbols.late_bindings()
        # Late binding can expose a request only on the replay. Both reasons
        # share one frozen parse and can never schedule a third pass.
        audit_only = self._capture is None and (bool(late) or self._check_constant_requests)
        if (not late and not audit_only) or self.errors or self._missing_includes:
            self._frozen_includes.clear()
            return self
        capture = self._capture.fresh() if self._capture is not None else None
        if audit_only:
            # A9F430 emits statements before AA3546 removes dead tails. Use
            # the exact argument/arm requests, solely to validate that stage.
            from .record_emit import RecordCapture
            capture = RecordCapture()
        unit = _Compilation(self._config, capture=capture)
        unit.symbols.forward_slots = late
        unit._input = self._input
        unit._replay = True
        unit._frozen_includes = self._frozen_includes
        unit._parse(filename, source)
        if audit_only:
            capture.cancel()
            unit._capture = None
        unit._frozen_includes.clear()
        if unit._loaded_includes != self._loaded_includes or unit.symbols.late_bindings():
            unit._input["issues"].append("constant_replay_drift")
        return unit

    def _parse(self, filename: str, source: str) -> None:
        self.lexer.push_source(filename, source)
        capture = self._capture
        capture_actions = capture.actions if capture is not None else None

        yytranslate = self.bison["yytranslate"]
        yyr1 = self.bison["yyr1"]
        yyr2 = self.bison["yyr2"]
        yydefact = self.bison["yydefact"]
        yydefgoto = self.bison["yydefgoto"]
        yypact = self.bison["yypact"]
        yypgoto = self.bison["yypgoto"]
        yytable = self.bison["yytable"]
        yycheck = self.bison["yycheck"]
        YYNTOKENS = self.bison["YYNTOKENS"]
        YYPACT_NINF = self.bison["YYPACT_NINF"]
        YYTABLE_NINF = self.bison["YYTABLE_NINF"]
        YYLAST = self.bison["YYLAST"]
        YYFINAL = self.bison["YYFINAL"]

        state_stack = self._parser_states
        state_stack.clear()
        val_stack: list[object] = [None]
        state = 0
        errstatus = 0
        yychar = -2  # YYEMPTY
        yylval: object = None
        last_tok_text = ""
        shifted: Token | None = None
        undeclared_call = False
        syntax = getattr(self, "_function_syntax", None)
        capture_tree = replay = None

        while True:
            state_stack.append(state)
            if len(state_stack) >= _PARSER_CAPACITY:
                self._report_code("e_noMemory")
                break

            yyn = yypact[state]
            if yyn == YYPACT_NINF:
                if replay is not None:
                    step = next(replay, None)
                    if step is None or step[0] != state or step[1] != -1:
                        replay = capture_tree = None
                yyn = -step[2] if replay is not None else yydefact[state]
                if yyn == 0:
                    goto_error = True
                else:
                    goto_error = False
                    reduce_rule = yyn
            else:
                if yychar == -2:
                    tok = self.lexer.next_token()
                    yychar = tok.kind
                    # Keep keyword locations and decoded string lengths until reduction.
                    yylval = tok if tok.kind in _RETAIN_TOKEN else tok.value
                    last_tok_text = tok.text
                    undeclared_call = (yychar == TOK_NEW_IDENT and self.lexer.peek_next_non_ws() == "("
                                       and not self._can_shift_identifier(state_stack, TOK_NEW_IDENT)
                                       and self._can_shift_identifier(state_stack, TOK_USER_FUNC))
                    if (undeclared_call and tok.text not in self._unregistered_natives
                            and (self.standalone_script or self._incomplete_mod_graph or self._missing_includes or self.allow_unknown_externs)):
                        location = (tok.file, tok.line, tok.col)
                        if self._missing_includes and self.strict_includes and not self._undeclared_calls:
                            # Without our inferred function, a new identifier can
                            # close the function body (103/154), then hit a syntax
                            # error. 98370 has no shift on the error token. Keep
                            # scanning for the AI, but preserve this earlier stop.
                            reductions = []
                            self._can_shift_identifier(state_stack, TOK_NEW_IDENT, reductions)
                            if reductions and reductions[-1] in (103, 154):
                                self._failed_call = (tok.text, len(self.errors) + len(self.warnings))
                        self._undeclared_calls.setdefault(tok.text, location)
                        self._record_inferred_extern(tok.text, "function", *location)
                        yychar = TOK_USER_FUNC
                        yylval = Symbol(name=tok.text, kind=TOK_USER_FUNC, gtype=self.ts.any_func, is_external=True)

                # A cached tree describes the grammar only. The live lexer
                # reclassifies every identifier and the normal semantic actions
                # below bind symbols, constants and locations on every pass.
                action = None
                if replay is not None:
                    step = next(replay, None)
                    if step is not None and step[0] == state and step[1] == yychar:
                        action = step[2]
                    else:
                        replay = capture_tree = None
                if action is None:
                    if yychar <= 0:
                        yytoken = 0
                        yychar = 0
                    else:
                        yytoken = yytranslate[yychar] if yychar <= 0x160 else 2
                    idx = yyn + yytoken
                    if 0 <= idx <= YYLAST and yycheck[idx] == yytoken:
                        action = yytable[idx]
                        if action == YYTABLE_NINF:
                            action = 0
                    else:
                        action = -yydefact[state]
                    if capture_tree is not None:
                        capture_tree.append((state, yychar, action))
                if action > 0:
                    if action == YYFINAL:
                        break
                    if errstatus > 0:
                        errstatus -= 1
                    state = action
                    if yychar != 0:
                        yychar = -2
                    val_stack.append(yylval)
                    shifted = tok
                    continue
                goto_error = action == 0
                reduce_rule = -action

            if not goto_error:
                # Execute reduction for rule `reduce_rule`
                n_rhs = yyr2[reduce_rule]
                case_id = reduce_rule - 2
                # Unary identity rules leave the value stack untouched. Keep
                # statement layout, capture hooks and syntax evidence intact.
                if (n_rhs == 1 and case_id in _PASS_THROUGH and not 139 <= case_id <= 199
                        and (capture_actions is None or case_id not in capture_actions)):
                    if capture_tree is not None and yypact[state] == YYPACT_NINF:
                        capture_tree.append((state, -1, -reduce_rule))
                    state_stack.pop()
                    lhs_nt = yyr1[reduce_rule] - YYNTOKENS
                    top_state = state_stack[-1]
                    g_idx = yypgoto[lhs_nt] + top_state
                    state = (yytable[g_idx] if 0 <= g_idx <= YYLAST and yycheck[g_idx] == top_state
                             else yydefgoto[lhs_nt])
                    continue
                sem_val, force_err = self._reduce(case_id, n_rhs, val_stack)
                if syntax is not None:
                    if capture_tree is not None and yypact[state] == YYPACT_NINF:
                        capture_tree.append((state, -1, -reduce_rule))
                    if case_id == 102 and self.current_func_sym is not None:
                        capture_tree, replay = syntax.begin(self)
                    elif case_id == 104:
                        syntax.finish(self, capture_tree, replay)
                        capture_tree = replay = None
                if (self._track_inline and (case_id == 185 or 217 <= case_id <= 248)
                        and isinstance(sem_val, ExprNode)):
                    self._references.track_reads(case_id, val_stack, sem_val)
                if 221 <= case_id <= 230 and isinstance(sem_val, ExprNode):
                    sem_val.first_token = sem_val.last_token = shifted
                    # The +16 slot of each leaf is empty, including function
                    # names. A call on that name gets its own node at c185.
                    sem_val.statement_layout = jump_bounds.EMPTY
                elif case_id == 185 and isinstance(sem_val, ExprNode):
                    sem_val.first_token = getattr(val_stack[-4], "first_token", None)
                    sem_val.last_token = shifted
                elif 231 <= case_id <= 248 and isinstance(sem_val, ExprNode):
                    left, right = val_stack[-3], val_stack[-1]
                    if isinstance(left, ExprNode) and isinstance(right, ExprNode):
                        if case_id == 232 and sem_val.constant_errors and self.current_func_sym:
                            self._check_constant_requests = True
                            self._function_constant_error = True
                        sem_val.first_token, sem_val.last_token = left.first_token, right.last_token
                        sem_val.value_layout = emission.binary_layout(case_id, left, right, sem_val, token=val_stack[-2])
                        if case_id <= 246:
                            sem_val.statement_layout = expressions.discard_pair(left, right)
                            sem_val.discard_barrier = left.discard_barrier or right.discard_barrier
                        else:
                            # A9F1D0/A9F280 request +24 for the left and
                            # +16 for the right. A bypass still creates K7
                            # even if its destination is the next statement.
                            if left.has_known_value() and left.loop_test() is (case_id == 247):
                                sem_val.statement_layout = right.statement_layout
                                sem_val.discard_barrier = right.discard_barrier
                            else:
                                sem_val.discard_barrier = True
                        if case_id in (236, 237) or case_id >= 243:
                            sem_val.condition_layout = jump_bounds.condition_layout(case_id, left, right)
                        if case_id >= 245 and not sem_val.has_known_value():
                            sem_val.branch_truth = LinkRecords.branch_exit(case_id, left, right)
                elif 218 <= case_id <= 220 and isinstance(sem_val, ExprNode) and isinstance(val_stack[-1], ExprNode):
                    sem_val.constant_errors = val_stack[-1].constant_errors
                    sem_val.value_layout = emission.unary_layout(case_id, val_stack[-1], sem_val)
                    sem_val.statement_layout = val_stack[-1].statement_layout
                    sem_val.discard_barrier = val_stack[-1].discard_barrier
                    if case_id == 219:
                        sem_val.condition_layout = jump_bounds.condition_layout(case_id, val_stack[-1])
                        truth = val_stack[-1].loop_test()
                        if truth is not None:
                            sem_val.branch_truth = not truth
                if case_id in (216, 250) and isinstance(sem_val, ExprNode):
                    sem_val.first_token = getattr(val_stack[-4], "first_token", None)
                    sem_val.last_token = shifted
                    if isinstance(val_stack[-4], ExprNode):
                        if case_id == 250:
                            sem_val.statement_layout = val_stack[-4].statement_layout
                            sem_val.discard_barrier = val_stack[-4].discard_barrier
                        elif isinstance(val_stack[-2], ExprNode):
                            sem_val.statement_layout = expressions.discard_pair(val_stack[-4], val_stack[-2])
                            sem_val.discard_barrier = val_stack[-4].discard_barrier or val_stack[-2].discard_barrier
                elif 218 <= case_id <= 220 and isinstance(sem_val, ExprNode):
                    sem_val.first_token = getattr(val_stack[-1], "first_token", None)
                    sem_val.last_token = shifted
                if (case_id in (185, 216, 218, 219, 220, 250) or 231 <= case_id <= 248):
                    if (isinstance(sem_val, ExprNode) and sem_val.value_layout.encoded_bytes is None
                            and (case_id != 185 or sem_val.statement_layout.encoded_bytes is None
                                 or not sem_val.gtype.is_void())):
                        layout_trace.expression(sem_val, case_id, val_stack)
                elif 139 <= case_id <= 199 and isinstance(sem_val, StmtNode) and sem_val.layout.encoded_bytes is None:
                    layout_trace.statement(sem_val, case_id, val_stack, shifted)
                if self._references.pending and (n_rhs > 1 or case_id == 188):
                    self._references.reduce(case_id, len(val_stack) - n_rhs, val_stack,
                                            in_function=self.current_func_sym is not None, result=sem_val)
                # Freeze operands after token ranges and constants are known,
                # while the RHS stack entries still belong to this reduction.
                if capture_actions is not None and case_id in capture_actions and not force_err and not self.errors:
                    capture.reduced(self, case_id, n_rhs, val_stack, sem_val)
                if force_err:
                    # ACD2A8 already submitted the specific error. ACD2C0 pops
                    # the RHS and enters recovery without another syntax event.
                    if n_rhs > 0:
                        self._references.discard(len(val_stack) - n_rhs)
                        del state_stack[-n_rhs:]
                        del val_stack[-n_rhs:]
                    state = state_stack[-1]
                    errstatus = 3
                else:
                    if n_rhs == 1:
                        state_stack.pop()
                        val_stack[-1] = sem_val
                    else:
                        if n_rhs:
                            del state_stack[-n_rhs:]
                            del val_stack[-n_rhs:]
                        val_stack.append(sem_val)
                    lhs_nt = yyr1[reduce_rule] - YYNTOKENS
                    top_state = state_stack[-1]
                    g_idx = yypgoto[lhs_nt] + top_state
                    if 0 <= g_idx <= YYLAST and yycheck[g_idx] == top_state:
                        state = yytable[g_idx]
                    else:
                        state = yydefgoto[lhs_nt]
                    continue

            # Syntax error reporting and LALR(1) panic-mode recovery
            if errstatus == 0:
                if undeclared_call and yychar == TOK_NEW_IDENT:
                    description = ("unregistered_native_call" if last_tok_text in self._unregistered_natives
                                   else "unresolved_function_declaration")
                    self._add_diag(self.expected_error, *self.lexer.current_loc(), detail=last_tok_text, description=description)
                else:
                    near = f"near {last_tok_text!r}" if last_tok_text else "at end of file"
                    self._report_code(self.expected_error, detail=near)
            elif errstatus == 3 and goto_error:
                if yychar <= 0:
                    break
                yychar = -2

            errstatus = 3
            # Pop states until one can shift `error` token (yytoken == 1)
            recovered = False
            while True:
                p = yypact[state]
                if p != YYPACT_NINF:
                    eidx = p + 1
                    if 0 <= eidx <= YYLAST and yycheck[eidx] == 1:
                        nxt = yytable[eidx]
                        if nxt > 0:
                            state = nxt
                            recovered = True
                            break
                if len(state_stack) <= 1:
                    break
                state_stack.pop()
                val_stack.pop()
                self._references.discard(len(val_stack))
                state = state_stack[-1]

            if not recovered or state == YYFINAL:
                break
            val_stack.append(yylval)

    def _result(self, filename: str) -> CheckResult:
        unavailable_mods = self.official.unavailable_mods if self.official else set()
        for package in self._unknown_parents:
            self._add_diag("unknown_mod_parents", self.official.report["document_info"], 0, 0,
                           detail=package, severity="warning", category="dependency")
        for ref, reason in self._missing_mods.items():
            severity = "error" if self.strict_includes and ref not in unavailable_mods else "warning"
            self._add_diag("unresolved_mod_dependency", self.official.report["document_info"], 0, 0,
                           detail=f"{ref}: {reason}", severity=severity, category="dependency")
        includes_complete = not (self._missing_includes or self._stubbed_includes)
        missing_mods_only = includes_complete and self._incomplete_mod_graph and self._missing_mods.keys() == unavailable_mods
        deps_complete = includes_complete and not self._incomplete_mod_graph
        # An unavailable DocumentInfo mod can contain assets alone. With every
        # include loaded, uncertainty about external definitions is advisory.
        strict_externs = self.allow_unknown_externs is False and not missing_mods_only
        complete_context = deps_complete and not self.standalone_script
        check_undef_as_error = complete_context or strict_externs
        inferred_list = list(self._inferred_externs.values())
        private_functions = {name for (_, name), sym in self.symbols.private.items() if sym.kind == TOK_USER_FUNC}
        call_is_warning = missing_mods_only or self._use_lenient_externs() or (self.standalone_script and not strict_externs)
        for name, location in self._undeclared_calls.items():
            hidden = name in private_functions
            self._add_diag("unresolved_function_declaration", *location,
                           detail=f"{name} (file-private declaration)" if hidden else name,
                           severity="warning" if call_is_warning and not hidden else "error",
                           failed_call=self._failed_call is not None and name == self._failed_call[0],
                           category="source" if hidden else "context")
        other_externs = [ext for ext in inferred_list if ext["name"] not in self._undeclared_calls]
        if other_externs and (missing_mods_only or not self._use_lenient_externs()):
            first = other_externs[0]
            self._add_diag("unresolved_external", first["file"], first["line"], first["column"],
                           detail=f"{len(other_externs)} unresolved name(s), first: {first['name']}",
                           severity="warning" if missing_mods_only else "error", category="context")

        # Build 98370, 0xA9470E: a front-end error skips emission and linking.
        # Advisory missing-body warnings still describe partial source context.
        frontend_ok = not self.errors
        missing = self._references.unresolved(self._global_overflow or self._jump_overflow)
        link_errors = []
        primary_jump = None
        for sym, location in missing.items():
            if isinstance(sym, jump_bounds.Overflow):
                if frontend_ok and not link_errors:
                    primary_jump = sym
                continue
            hard_error = sym.is_static or check_undef_as_error
            if hard_error:
                if frontend_ok:
                    link_errors.append((sym, location))
                continue
            self._add_diag("e_undefFunction", *location,
                           detail=f"{sym.name} (declared at {sym.defined_file}:{sym.defined_line})",
                           severity="warning", category="context")
        if primary_jump:
            token = primary_jump.keyword
            self._add_diag("e_jumpOutOfBounds", token.file, token.line, token.col,
                           detail=f"{token.text} offset {primary_jump.offset:+d} bytes (allowed -32768..32767)")
        elif link_errors:
            # 0xAA0FC0 returns on the first unresolved patch. Preserve the
            # remaining candidates in full JSON without inventing more errors.
            sym, location = link_errors[0]
            detail = f"{sym.name} (declared at {sym.defined_file}:{sym.defined_line})"
            if len(link_errors) > 1:
                others = ", ".join(s.name for s, _ in link_errors[1:5])
                detail += f" (also missing: {others}{', ...' if len(link_errors) > 5 else ''})"
            self._add_diag("e_undefFunction", *location, detail=detail,
                           category="source" if sym.is_static or complete_context else "context",
                           description="missing_static_function_body" if sym.is_static else None)
        # 0xA94BC1: only a successful link reaches the image writer.
        intact = not self._input["issues"] and not any(row["issues"] for row in self._loaded_includes)
        uncertain_links = self._references.uncertain_count
        # A pure value can leave sizing incomplete with no unresolved
        # function reference. Reserve the link gap for uncertain selections.
        links_known = not uncertain_links and not self._uncertain_selection
        can_serialize = not self.errors and deps_complete and not inferred_list and not missing and intact and links_known
        image = self._image
        if can_serialize and image.exceeds_limit():
            self._add_diag("e_scriptTooLarge", *(image.end_location or (filename, 1, 1)),
                           detail=f"final instruction offset {image.last_offset} bytes "
                                  f"(must be below {bytecode.IMAGE_LIMIT})")
        global_symbols = (*self.symbols.public.values(), *self.symbols.private.values())
        result = CheckResult(
            ok=not self.errors,
            file=filename,
            source={"kind": "inline", "path": filename},
            errors=self.errors,
            warnings=self.warnings,
            dependencies={
                "complete": deps_complete,
                "input_evidence": self._input,
                "include_dirs": self.include_dirs,
                **({"official_libraries": self.official.report} if self.official is not None else {}),
                "builtin_natives_loaded": len(self.engine_natives),
                "loaded_includes": self._loaded_includes,
                "missing_includes": self._missing_include_details,
                "stubbed_includes": self._stubbed_includes,
                "inferred_externs": inferred_list,
            },
            coverage={
                "lexer": True,
                "parser_lalr1": True,
                "type_and_semantics": True,
                "referenced_functions_defined": frontend_ok and links_known and (
                    check_undef_as_error or (deps_complete and not any(isinstance(k, Symbol) for k in missing))
                ),
                "global_local_memory_limits": True,
                "input_integrity": intact,
                "link_analysis": frontend_ok and links_known,
                "jump_offset_bounds": frontend_ok and image.complete and all(
                    site["offset"] is not None for site in self._jump_sites),
                "bytecode_size_limit_8mb": can_serialize and image.complete,
            },
            stats={
                "parse_count": 2 if self._replay else 1,
                "tokens": self.lexer.token_count,
                "jump_sites": self._jump_sites if frontend_ok else [],
                "function_layouts": self._function_layouts if frontend_ok else [],
                "unmeasured_functions": self._unmeasured if frontend_ok else [],
                "unmeasured_global_initializers": self._unmeasured_globals if frontend_ok else [],
                "uncertain_links": uncertain_links,
                "uncertain_link_sites": self._references.uncertain_sites,
                "suppressed_errors": self._suppressed_errors,
                "jump_offsets_checked": self._jump_checks if frontend_ok else 0,
                **({"bytecode": image.report()} if can_serialize else {}),
                "globals": sum(s.kind == TOK_GLOBAL_VAR for s in global_symbols),
                "functions": sum(s.kind == TOK_USER_FUNC for s in global_symbols),
                "structs": len([s for s in self.symbols.public.values() if s.kind == TOK_TYPEDEF_SYM and s.gtype and s.gtype.kind == "struct"]),
                "typedefs": len([s for s in self.symbols.public.values() if s.kind == TOK_TYPEDEF_SYM and s.gtype and s.gtype.kind != "struct"]),
                "global_memory_bytes": self.global_mem_bytes,
                "string_literal_bytes": self.string_literal_bytes,
                "global_storage_bytes": self.global_storage_bytes,
                "loaded_includes_count": len(self._loaded_includes),
                "missing_includes": self._missing_includes,
                "stubbed_includes": [s["include"] for s in self._stubbed_includes],
                "external_symbols_count": len(self._external_symbols),
            },
        )
        if link_errors:
            result.dependencies["undefined_functions"] = [
                dict(name=s.name, file=file, line=line, column=column, static=s.is_static,
                     declaration_file=s.defined_file, declaration_line=s.defined_line)
                for s, (file, line, column) in link_errors
            ]
        if self._capture is not None:
            from .backend import finish_unit
            finish_unit(self, self._capture, result, frontend_ok=frontend_ok)
        result.refresh_status()
        return result

    # ------------------------------------------------------------------
    # Grammar Reduction Semantic Actions
    # ------------------------------------------------------------------
    def _reduce(self, c: int, n: int, vs: list[object]) -> tuple[object, bool]:
        """
        Executes semantic action for Bison rule (case_id = rule - 2).
        In C: `*v6` == `vs[-1]`, `*(v6 - k)` == `vs[-(k+1)]`, default `v31` == `vs[-n]` (or None if n==0).
        Returns (semantic_value, force_bison_error_recovery).
        """
        if c in _PASS_THROUGH:
            return vs[-1], False
        if c in (221, 222):
            # Global or local variable reference
            sym = vs[-1]
            if isinstance(sym, Symbol) and sym.gtype is not None:
                value = sym.semantic_value()
                integral = sym.gtype.kind == "any" or sym.gtype.strip_const().mangled in ("1", "'", "4")
                obj = sym.gtype.kind == "const" and sym.has_const_object_slot()
                is_ce = obj or sym.unresolved_constant or (value is not None and sym.gtype.is_const_compile_time_primitive())
                expr = ExprNode(sym.gtype, is_lvalue=True, is_const_expr=is_ce, const_val=value,
                                sym=sym, allows_array_dimension=integral, unresolved_constant=sym.unresolved_constant,
                                object_slot=0 if obj else None)
                if is_ce and not sym.unresolved_constant and self.current_func_sym:
                    slot = self.symbols.emission_slot(sym)
                    if slot is not None and slot != expr.evaluator_value():
                        expr.parse_view = replace(expr)
                        if obj:
                            expr.object_slot = slot
                        else:
                            expr.const_val = slot
                return expr, False
            return ExprNode(self.ts.prim("4"), is_lvalue=True), False

        if c == 223:
            return ExprNode(self.ts.prim("4"), is_const_expr=True, const_val=int(vs[-1]), literal=True), False
        if c == 224:
            return ExprNode(self.ts.prim("'"), is_const_expr=True, const_val=int(vs[-1]),
                            value_layout=emission.IMMEDIATE), False
        if c == 225:
            return ExprNode(self.ts.prim("3"), is_const_expr=True, const_val=int(vs[-1]),
                            allows_array_dimension=False, value_layout=emission.IMMEDIATE), False
        if c == 226:
            return ExprNode(self.ts.prim("?"), is_const_expr=True, const_val=1, allows_array_dimension=False, literal=True), False
        if c == 227:
            return ExprNode(self.ts.prim("?"), is_const_expr=True, const_val=0, allows_array_dimension=False, literal=True), False
        if c == 228:
            return ExprNode(self.ts.prim("."), is_const_expr=True, const_val=0), False
        if c == 229:
            # 0xACCC4C and 0xACCC87 allocate a link record, then the payload
            # and terminator. This runs before optimization, even in dead code.
            token = vs[-1]
            if isinstance(token, Token) and token.kind == TOK_STRING_LIT:
                offset = None
                if self._reserve_global(8, literal=token):
                    # AC7AD0 returns the start of the second allocation.
                    start = self.global_storage_bytes
                    if self._reserve_global(token.string_bytes + 1, literal=token):
                        offset = start
                nonempty = bool(token.value) and not token.value.startswith("\0")
                return ExprNode(self.ts.prim("s"), is_const_expr=True, string_nonempty=nonempty,
                                string_value=token.value, string_offset=offset), False
            return ExprNode(self.ts.prim("s"), is_const_expr=True), False
        if c == 230:
            # Function name expression (callee or funcref value)
            sym = vs[-1]
            if isinstance(sym, Symbol) and sym.gtype is not None:
                if sym.kind == TOK_USER_FUNC and not sym.is_external and not sym.has_body:
                    self._references.use(len(vs) - 1, sym, self.lexer.current_loc())
                return ExprNode(sym.gtype, is_lvalue=False, sym=sym), False
            return ExprNode(self.ts.prim("4")), False

        # Bind helpers once per compilation. Common expression reductions
        # need no scan of declaration and statement actions.
        as_type, as_expr, reset_err = self._reduction_helpers
        if 231 <= c <= 248:
            return expressions.binary(c, as_expr(vs[-3]), as_expr(vs[-1]), self.ts,
                                      self._report_code, self.max_errors), False

        # ---- Function call (cases 185, 188, 189) ----
        if c == 185:
            callee_expr = as_expr(vs[-4])
            args: list[ExprNode] = vs[-2] if isinstance(vs[-2], list) else []
            fn_t = callee_expr.gtype
            if fn_t.kind == "any" or (fn_t.is_func_like() and fn_t.params is None):
                return ExprNode(self.ts.any_type, is_lvalue=False), False
            if not fn_t.is_func_like():
                self._report_code("e_notFunction", detail=fn_t.pretty())
                return ExprNode(self.ts.prim("4")), False
            expected_params = fn_t.params or []
            if len(args) != len(expected_params):
                cname = callee_expr.sym.name if callee_expr.sym else fn_t.pretty()
                self._report_code(
                    "e_paramCountMismatch",
                    detail=f"{cname}: expected {len(expected_params)} arg(s), got {len(args)}",
                )
            elif not (args and getattr(self, "_call_proof", None) and
                      self._call_proof(self.current_func_sym, fn_t, args)):
                for idx, (arg, ptype) in enumerate(zip(args, expected_params)):
                    if arg.gtype.mangled != ptype.mangled:
                        ok, _ = self.ts.check_assign_convert(arg.gtype, ptype)
                        if not ok:
                            cname = callee_expr.sym.name if callee_expr.sym else fn_t.pretty()
                            self._report_conversion(
                                "e_paramTypeMismatch", ptype, arg,
                                f"{cname} arg #{idx+1}: expected {ptype.pretty()}, got {arg.gtype.pretty()}",
                            )
                            break
            ret_t = fn_t.inner if fn_t.inner is not None else self.ts.prim("-")
            call = ExprNode(ret_t)
            if callee_expr.sym and callee_expr.sym.kind == TOK_USER_FUNC:
                self._references.call_layouts(callee_expr, args, call,
                                              in_function=self.current_func_sym is not None)
            elif self.engine_natives:
                call.statement_layout = emission.call_layout(callee_expr, args, discard=True)
                if not ret_t.is_void():
                    call.value_layout = emission.call_layout(callee_expr, args, discard=False)
            return call, False
        if c == 188:
            return [as_expr(vs[-1])], False
        if c == 189:
            lst = list(vs[-3]) if isinstance(vs[-3], list) else []
            lst.append(as_expr(vs[-1]))
            return lst, False

        v31: object = vs[-n] if n > 0 else None

        # ---- Top-level & include ----
        if c == 0:
            self.loop_depth = 0
            return v31, False
        if c == 1:
            self.expected_error = "e_expectedInclude"
            return v31, False
        if c == 2:
            inc_path = vs[-1].value if isinstance(vs[-1], Token) else vs[-1]
            if isinstance(inc_path, str):
                self._resolve_include(inc_path)
            reset_err()
            return v31, False
        if c == 9:
            self._report_code("e_unexpectedBreak")
            return v31, False
        if c == 10:
            self._report_code("e_unexpectedContinue")
            return v31, False

        # ---- typedef (case 11) ----
        if c == 11:
            # typedef <type> <ident> [old_dim] ;
            src_type = as_type(vs[-4])
            sym = vs[-3]
            if isinstance(sym, Symbol):
                sym.kind = TOK_TYPEDEF_SYM
                sym.gtype = src_type
                self.symbols.declare(sym)
            reset_err()
            return v31, False

        # ---- Array type: type '[' expr ']' (case 15) ----
        if c == 15:
            dim = expressions.array_dimension(as_expr(vs[-2]), self._report_code)
            reset_err()
            return self.ts.make_array(as_type(vs[-4]), dim), False

        # ---- const <type> (case 16) ----
        if c == 16:
            reset_err()
            return self.ts.make_const(as_type(vs[-1])), False

        # ---- Primitive & handle type keywords (cases 17..55, 64) ----
        if c in _PRIM_MAP:
            return self.ts.prim(_PRIM_MAP[c]), False

        # Typedef symbol -> its GType (case 25)
        if c == 25:
            sym = vs[-1]
            if isinstance(sym, Symbol) and sym.gtype is not None:
                return sym.gtype, False
            return self.ts.prim("4"), False

        # ---- funcref<F>, arrayref<T>, structref<S> (cases 56, 57, 58) ----
        if c == 56:
            self.expected_error = "e_expectedRefFunc"
            sym = vs[-2]
            if isinstance(sym, Symbol) and sym.gtype is not None and sym.gtype.is_func_like():
                # Nested funcref inside funcref parameters is disallowed -> e_noNestedFunc
                if "%" in sym.gtype.mangled:
                    self._report_code("e_noNestedFunc")
                    # After a hard error keep the reference category without
                    # recursively expanding an invalid signature in later ones.
                    return self.ts.make_funcref(self.ts.any_func), False
                return self.ts.make_funcref(sym.gtype), False
            self._report_code("e_expectedRefFunc")
            return self.ts.prim("4"), False
        if c == 57:
            self.expected_error = "e_expectedRefArray"
            sym = vs[-2]
            if isinstance(sym, Symbol) and sym.gtype is self.ts.any_type:
                return self.ts.make_arrayref(self.ts.make_array(self.ts.any_type, None)), False
            if isinstance(sym, Symbol) and sym.gtype is not None and sym.gtype.tag_char() == "[":
                return self.ts.make_arrayref(sym.gtype), False
            self._report_code("e_expectedRefArray")
            return self.ts.prim("4"), False
        if c == 58:
            self.expected_error = "e_expectedRefStruct"
            sym = vs[-2]
            if isinstance(sym, Symbol) and sym.gtype is self.ts.any_type:
                return self.ts.make_structref(self.ts.any_type), False
            if isinstance(sym, Symbol) and sym.gtype is not None and sym.gtype.tag_char() == "<":
                return self.ts.make_structref(sym.gtype), False
            self._report_code("e_expectedRefStruct")
            return self.ts.prim("4"), False

        # ---- Contextual expected-error markers (cases 65..71, 73, 76, 79, 84..87, 92, 94, 103, 109, 129, 130, 134..138, 154, 182, 196, 200..208, 212, 213) ----
        if c == 65:
            self.expected_error = "e_expectedTypedefType"
            return v31, False
        if c == 66:
            self.expected_error = "e_expectedTypedefIdent"
            return vs[-1], False
        if c == 67:
            self.expected_error = "e_expectedTypedefSemicolon"
            return vs[-1], False
        if c == 68:
            self.expected_error = "e_expectedConstExpr"
            return v31, False
        if c == 69:
            self.expected_error = "e_expectedParams"
            return v31, False
        if c in (70, 71):
            self.expected_error = "e_expectedType"
            return v31, False

        # ---- struct definition (cases 72, 74, 75, 80, 83) ----
        if c == 72:
            sym = vs[-1]
            sname = sym.name if isinstance(sym, Symbol) else "<anon>"
            st = self.ts.make_struct(sname)
            if isinstance(sym, Symbol):
                sym.kind = TOK_TYPEDEF_SYM
                sym.gtype = st
                self.symbols.declare(sym)
            self.declaring_struct = st
            self.active_struct = st
            return st, False
        if c in (73, 76, 79):
            self.expected_error = "e_expectedStructSemicolon"
            return v31, False
        if c == 74:
            if self.declaring_struct is not None:
                self.declaring_struct.struct_complete = True
            self.declaring_struct = None
            self.active_struct = None
            reset_err()
            return v31, False
        if c == 75:
            # struct Foo; -> e_noForwardSupport
            self._report_code("e_noForwardSupport")
            reset_err()
            return v31, False
        if c == 80:
            # Struct field: <type> <field_name> [old_dim] ;
            ft = as_type(vs[-5])
            fsym = vs[-4]
            if ft.is_void_or_array_of_void():
                self._report_code("e_noVoidVars")
            if ft.contains_data_ref():
                self._report_code("e_noDataRefGlobals")
            if self.declaring_struct is not None and isinstance(fsym, Symbol):
                # Check self-nesting / incomplete struct definitions
                if self._contains_incomplete_struct(ft, self.declaring_struct):
                    self._report_code("e_noNestedStruct", detail=fsym.name)
                elif fsym.name in self.declaring_struct.fields:
                    self._report_code("e_redefinedField", detail=fsym.name)
                else:
                    off = self.declaring_struct.size
                    self.declaring_struct.fields[fsym.name] = (ft, off)
                    self.declaring_struct.field_order.append(fsym.name)
                    self.declaring_struct.size += ft.size
            self.expected_error = "e_errorParsingStruct"
            return v31, False
        if c == 83:
            self._report_code("e_redefinedField")
            return None, True
        if c == 84:
            self.expected_error = "e_expectedStructIdent"
            return v31, False
        if c == 85:
            self.expected_error = "e_expectedStructOpenBrace"
            return vs[-1], False
        if c == 86:
            self.expected_error = "e_expectedFieldType"
            return v31, False
        if c == 87:
            self.expected_error = "e_expectedFieldName"
            return vs[-1], False

        # ---- Global variable declarations (cases 88, 89, 90, 95) ----
        if c in (88, 89):
            is_static = (c == 88)
            vt = as_type(vs[-5])
            sym = vs[-4]
            init = vs[-2]
            if vt.is_void_or_array_of_void():
                self._report_code("e_noVoidVars")
            if vt.contains_data_ref():
                self._report_code("e_noDataRefGlobals")
            if isinstance(sym, Symbol):
                self._declare_global_variable(sym, vt, is_static=is_static)
            if init is not None:
                init_e = as_expr(init)
                self._validate_assign(vt, init_e, is_init=True, lhs_is_lvalue=True)
                if isinstance(sym, Symbol) and vt.is_const_compile_time_primitive() and init_e.is_const_expr:
                    sym.const_val = init_e.constant_as(vt)
                    sym.unresolved_constant = init_e.unresolved_constant
            elif vt.is_const():
                self._report_code("e_constInitRequired")
            self._measure_initializer(sym, vt, as_expr(init) if init is not None else None, len(vs) - 1)
            reset_err()
            return None, False
        if c == 90:
            # const <handle_type> <name> = null ;
            vt = self.ts.make_const(as_type(vs[-5]))
            sym = vs[-4]
            if isinstance(sym, Symbol):
                self._declare_global_variable(sym, vt)
            null = ExprNode(self.ts.prim("."), is_const_expr=True, const_val=0)
            self._validate_assign(vt, null, is_init=True, lhs_is_lvalue=True)
            self._measure_initializer(sym, vt, null, len(vs) - 1)
            reset_err()
            return None, False
        if c in (91, 156, 160, 183, 186, 209):
            return None, False
        if c == 92:
            self.expected_error = "e_errorInitializingVar"
            return v31, False
        if c == 93:
            reset_err(); return vs[-1], False
        if c in (94, 109):
            self.expected_error = "e_errorFuncOrVar"
            return vs[-1], False
        if c == 95:
            self._report_code("e_expectedUnusedGlobalName")
            return None, True

        # ---- Functions & Prototypes (cases 101..111) ----
        if c == 101:
            # Prototype only: func_header ;
            self._pop_local_scope()
            reset_err()
            return None, False
        if c == 102:
            # Opening '{' of function body — check if function already defined!
            sym = vs[-1]
            if isinstance(sym, Symbol):
                if sym.has_body:
                    self._report_code("e_redefinedFuncName", detail=sym.name)
                sym.has_body = True
            self.current_func_sym = sym if isinstance(sym, Symbol) else None
            self._body_start = self.lexer.current_loc()
            signature = self.current_func_sym.gtype if self.current_func_sym else None
            self._track_inline = bool(signature and signature.params is not None and len(signature.params) <= 32)
            reset_err()
            return v31, False
        if c in (103, 154):
            self.expected_error = "e_errorParsingFunction"
            return v31, False
        if c == 104:
            # Function definition complete: check local frame size and return paths
            fn_sym = vs[-6]
            body = vs[-3]
            # ACE2A0 returns immediately on a local storage failure. The
            # unreachable and missing-return predicates do not run then.
            frame_fits = self.local_mem_bytes <= GalaxyCompiler.LOCAL_MEMORY_LIMIT
            if not frame_fits:
                self._report_code("e_localsTooLarge", detail=f"{self.local_mem_bytes} bytes > 32767")
            elif isinstance(body, StmtNode) and body.has_unreachable:
                self._report_code("e_unreachableCode", severity="warning")
                # Keep the checker's broader flow warning available to callers.
                # The editor only checks the last child of the body.
                self.warnings[-1].editor_reported = body.child_warns
            ret_t = self.current_func_ret
            layout = body.layout if isinstance(body, StmtNode) else jump_bounds.EMPTY
            void = bool(ret_t and ret_t.is_void())
            if void:
                layout = layout.resolve_join(void_end=True)
            request_location = None
            request_gap = None
            if self._capture is not None and not self.errors:
                prior = self._capture.interruption
                self._capture.definition(self, vs)
                # A9F430 requests values even in a suffix dropped by AA3546.
                # Charge a proven failure only to the function that emitted
                # it. A prior interruption cannot prove a later request.
                interruption = self._capture.interruption
                if self._function_constant_error and interruption:
                    if not prior:
                        request_gap, request_location = interruption
                        if request_gap != "constant_recovery" or self._capture.uncertain_selection:
                            self._uncertain_selection = True
                    elif prior[0] != "constant_recovery":
                        self._uncertain_selection = True
                        request_gap = "constant_request_incomplete"
            self._function_constant_error = False
            if isinstance(body, StmtNode) and body.constant_recovery:
                self._uncertain_selection = True
                request_gap = "constant_recovery"
            elif layout.encoded_bytes is None:
                # Already incomplete: retain the original blockers and
                # counts, independent of the first failed value request.
                request_gap = request_location = None
            if request_gap:
                # Unknown total length does not invalidate a measured inner
                # edge, including an earlier overflow in the same function.
                layout = jump_bounds.Layout(reason=request_gap, checked=layout.checked,
                                            sites=layout.sites, overflow=layout.overflow)
            location = self.lexer.current_loc()
            start_bytes = self._image.function_bytes
            previous = self._image.unknown_functions
            self._image.add_function(layout, void, location)
            name = fn_sym.name if isinstance(fn_sym, Symbol) else ""
            file, line, column = self._body_start or location
            definition = {"function": name, "file": file, "line": line, "column": column}
            measured = self._image.unknown_functions == previous
            self._function_layouts.append({
                **definition, "bytes": self._image.function_bytes - start_bytes if measured else None,
            })
            if not measured:
                self._unmeasured.append({
                    **definition,
                    "reason": layout.reason or "unsupported_layout",
                    "blockers": layout_trace.report(None if request_location else body,
                                                    request_location or self._body_start or location, layout.reason),
                })
            if isinstance(body, StmtNode):
                self._record_sites(layout, name)
                if layout.overflow and not self._jump_overflow:
                    self._jump_overflow = layout.overflow
                    self._references.jump(len(vs) - 3, layout.overflow)
            if frame_fits and ret_t is not None and not ret_t.is_void():
                if not (isinstance(body, StmtNode) and body.returns):
                    fname = fn_sym.name if isinstance(fn_sym, Symbol) else ""
                    self._report_code("e_expectedReturn", detail=f"in function '{fname}'")
            if isinstance(fn_sym, Symbol):
                self._references.define(fn_sym, empty=body is None,
                                        local_bytes=self.local_mem_bytes, layout=layout, has_jumps=layout.checked > 0,
                                        unreachable=isinstance(body, StmtNode) and body.has_unreachable,
                                        inline_suffix=body.inline_suffix if isinstance(body, StmtNode) else (),
                                        inline_barrier=body.inline_barrier if isinstance(body, StmtNode) else False,
                                        statement_reads=body.inline_reads if isinstance(body, StmtNode) else None,
                                        returned=body.single_return if isinstance(body, StmtNode) else None,
                                        locals_by_name=self.locals or {})
            self._pop_local_scope()
            self.current_func_ret = None
            self.current_func_sym = None
            self._body_start = None
            self._track_inline = False
            reset_err()
            return None, False
        if c in (105, 107):
            # Before '(' of function header: ret_type func_name
            ret_t = as_type(vs[-3])
            sym = vs[-2]
            if ret_t.contains_data_ref():
                self._report_code("e_noDataRefGlobals")
            if isinstance(sym, Symbol):
                if sym.kind == TOK_NEW_IDENT:
                    sym.kind = 258  # pending function
                    self.symbols.declare(sym, private_file=self.lexer.visibility_file() if c == 105 else None)
                elif c == 105 and sym.kind == TOK_USER_FUNC and not sym.is_static and not sym.is_external:
                    self.symbols.declare(sym, private_file=self.lexer.visibility_file())
            if ret_t.is_const():
                self._report_code("e_constNotAllowedHere")
            self._push_local_scope(in_params=True)
            return v31, False
        if c in (106, 108):
            # Complete function header: [static] ret_type name ( params )
            ret_t = as_type(vs[-6])
            sym = vs[-5]
            params = vs[-2] if isinstance(vs[-2], list) else []
            fn_t = self.ts.make_func(ret_t, params, is_native=False)
            if isinstance(sym, Symbol):
                if sym.kind == 258:
                    sym.kind = TOK_USER_FUNC
                    sym.gtype = fn_t
                elif sym.gtype is not None and not sym.gtype.matches_known_shape(fn_t):
                    difference = sym.gtype.signature_difference(fn_t)
                    self._report_code(
                        "e_prototypeMismatch",
                        detail=f"{sym.name}: expected {sym.gtype.pretty()}, got {fn_t.pretty()}"
                               + (f" (different {difference})" if difference else ""),
                    )
            self.in_params = False
            self.current_func_ret = ret_t
            self.expected_error = "e_expectedFuncBody"
            return sym, False
        if c == 110:
            self._report_code("e_expectedUnusedFuncName")
            return None, True
        if c == 111:
            self._report_code("e_redefinedFuncName")
            return None, True

        # ---- Parameters (cases 121..132) ----
        if c == 121:
            return [], False  # empty parameter list
        if c == 123:
            return [as_type(vs[-1])], False
        if c == 124:
            lst = list(vs[-3]) if isinstance(vs[-3], list) else []
            lst.append(as_type(vs[-1]))
            return lst, False
        if c == 125:
            # Unnamed param type (prototype)
            self._param_offset -= 4
            pt = as_type(vs[-1])
            if pt.is_void_or_array_of_void():
                self._report_code("e_noVoidVars")
            elif not pt.is_valid_param_type():
                self._report_code("e_badParameterType", detail=pt.pretty())
            return pt, False
        if c == 126:
            # Named param: type name [old_dim]
            pt = as_type(vs[-3])
            psym = vs[-2]
            if pt.is_void_or_array_of_void():
                self._report_code("e_noVoidVars")
            elif not pt.is_valid_param_type():
                self._report_code("e_badParameterType", detail=pt.pretty())
            if isinstance(psym, Symbol) and self.locals is not None:
                # ACBB94 clones an existing global. Name conflicts are
                # resolved by the identifier token and the grammar, not by
                # a second lookup of the spelling after this reduction.
                self.locals[psym.name] = psym.local_copy(pt, self.lexer.current_loc()[0], self._param_offset)
            self._param_offset -= 4
            return pt, False
        if c == 129:
            self.expected_error = "e_errorFuncOrVar"
            return vs[-1], False
        if c == 130:
            self.expected_error = "e_errorParsingParameter"
            return v31, False
        if c == 132:
            self._push_local_scope(in_params=True)
            return v31, False

        # ---- native declaration (case 133..138) ----
        if c == 133:
            ret_t = as_type(vs[-7])
            sym = vs[-6]
            params = vs[-3] if isinstance(vs[-3], list) else []
            fn_t = self.ts.make_func(ret_t, params, is_native=True)
            if isinstance(sym, Symbol):
                if sym.kind == TOK_NATIVE_FUNC:
                    if sym.gtype is not None and not sym.gtype.matches_known_shape(fn_t):
                        self._report_code(
                            "e_nativeMismatch",
                            detail=f"{sym.name}: engine expects {sym.gtype.pretty()}, declared {fn_t.pretty()}",
                        )
                elif not self.engine_natives:
                    # With preloading disabled, explicit declarations supply the signatures.
                    # With the engine registry, action 133 only checks existing native symbols.
                    sym.kind = TOK_NATIVE_FUNC
                    sym.gtype = fn_t
                    self.symbols.declare(sym)
            self._pop_local_scope()
            reset_err()
            return None, False
        if c == 134:
            self.expected_error = "e_errorNativeReturnType"
            return v31, False
        if c == 135:
            self.expected_error = "e_expectedNativeName"
            return vs[-1], False
        if c == 136:
            self.expected_error = "e_errorNativeFunc"
            return vs[-1], False
        if c == 137:
            self.expected_error = "e_errorNativeFunc"
            if self.engine_natives:
                sym = vs[-1]
                sname = sym.name if isinstance(sym, Symbol) else str(sym)
                self._unregistered_natives.add(sname)
                self._report_code("e_expectedNativeName", detail=f"'{sname}' is not a registered SC2 native", severity="warning")
            return vs[-1], False
        if c == 138:
            self.expected_error = "e_expectedNativeSemicolon"
            return v31, False

        # ---- Local declarations & statement lists (cases 139..162) ----
        if c in (139, 142, 157, 158, 159):
            a = vs[-2] if n >= 2 else None
            b = vs[-1]
            # ACBCC0 returns the original list, including a null pointer.
            # A9EEF7 distinguishes this from a real node emitting zero bytes.
            if c in (157, 158) and b is None:
                return a, False
            if isinstance(a, StmtNode) and not a.flow.falls_through:
                self._references.discard(len(vs) - 1)
            sequence = self._seq_stmt(a, b)
            if c == 158 and sequence.single_return is not None:
                # A block adds a list node around its inner return. Retain
                # the expression for inline reads but not the 30 -> 29 shape.
                sequence.direct_return_value = None
            if sequence.layout.overflow and (
                not isinstance(a, StmtNode) or sequence.layout.overflow is not a.layout.overflow
            ):
                # Preserve the first measured jump's position relative to
                # subsequent calls, even if a later definition satisfies them.
                prior = isinstance(a, StmtNode) and a.layout.join
                slot = 2 if prior and prior.keyword is sequence.layout.overflow.keyword else 1
                self._references.jump(len(vs) - slot, sequence.layout.overflow)
            return sequence, False
        if c == 141:
            return vs[-1], False
        if c == 143:
            # Local variable declaration: type name [old_dim] [= init] ;
            vt = as_type(vs[-5])
            sym = vs[-4]
            init = vs[-2]
            if vt.is_void_or_array_of_void():
                self._report_code("e_noVoidVars")
            local_sym: Optional[Symbol] = None
            if isinstance(sym, Symbol) and self.locals is not None:
                local_sym = sym.local_copy(vt, self.lexer.current_loc()[0])
                self.locals[sym.name] = local_sym
                # 0xAC6F77 skips the physical slot for numeric consts. The
                # independent scope total at 0xAC6FF7 still counts their size.
                if not vt.is_const_compile_time_primitive():
                    local_sym.offset = self._local_offset
                    self._local_offset += vt.size
                self.local_mem_bytes += vt.size
            if init is not None:
                init_e = as_expr(init)
                self._validate_assign(vt, init_e, is_init=True, lhs_is_lvalue=True)
                if local_sym is not None and vt.is_const_compile_time_primitive() and init_e.is_const_expr:
                    local_sym.const_val = (init_e.parse_view or init_e).constant_as(vt)
                    local_sym.unresolved_constant = init_e.unresolved_constant
                    if init_e.has_known_value():
                        self.symbols.emit_local_constant(local_sym.name, init_e.constant_as(vt))
            elif vt.is_const():
                self._report_code("e_constInitRequired")
            layout = emission.local_layout(vt, as_expr(init) if init is not None else None,
                                           local_sym.name if local_sym is not None else "*")
            return StmtNode(layout=layout), False
        if c == 145:
            # Old C-style array dimension after identifier -> e_oldStyleDimension!
            self._report_code("e_oldStyleDimension")
            return v31, False
        if c == 148:
            self._report_code("e_redefinedParam")
            return None, False
        if c == 153:
            reset_err(); return v31, False
        if c == 155:
            return vs[-3], False
        if c == 162:
            call = as_expr(vs[-2])
            return StmtNode(layout=call.statement_layout,
                            inline_reads=call.statement_reads), False
        if c in (161, 184, 214):
            return vs[-2], False

        # ---- Statements: break / continue / breakpoint (cases 167, 168, 169) ----
        if c == 167:
            if self.loop_depth == 0:
                self._report_code("e_unexpectedBreak")
            return StmtNode(terminates=True, inline_barrier=True, flow=Flow.BREAK,
                            layout=jump_bounds.loop_transfer(vs[-2])), False
        if c == 168:
            if self.loop_depth == 0:
                self._report_code("e_unexpectedContinue")
            return StmtNode(terminates=True, inline_barrier=True, flow=Flow.CONTINUE,
                            layout=jump_bounds.loop_transfer(vs[-2])), False
        if c == 169:
            return StmtNode(layout=jump_bounds.BREAKPOINT, inline_reads=()), False

        # ---- Assignments (cases 170..180) ----
        if 170 <= c <= 180:
            lhs = as_expr(vs[-3])
            operand = as_expr(vs[-1])
            # ACC14A..ACC197 wrap the binary node in the same assignment as
            # action 170. Reuse the reduced lvalue, including an indexed call.
            rhs = operand if c == 170 else expressions.binary(
                addressing._COMPOUND_ACTIONS[c - 171], lhs, operand, self.ts, self._report_code, self.max_errors)
            self._validate_assign(lhs.gtype, rhs, is_init=False, lhs_is_lvalue=lhs.is_lvalue)
            if (lhs.sym is not None and lhs.gtype.is_const_compile_time_primitive()
                    and rhs.is_const_expr and not rhs.unresolved_constant and rhs.const_val is not None):
                # ACE0B0 rejects a const write before conversion, but ACC0F4
                # still binds the RHS value for diagnostics during recovery.
                lhs.sym.recovery_value = rhs.const_val
            if c != 170:
                return StmtNode(layout=addressing.compound_layout(c, lhs, operand, rhs.gtype)), False
            layout = emission.assignment_layout(lhs, rhs)
            # A direct global store has no local address operand. A closed
            # RHS therefore remains a closed statement across the raw limit.
            closed = (lhs.sym and lhs.sym.kind == TOK_GLOBAL_VAR and rhs.inline_reads == ()
                      and layout.encoded_bytes is not None and not layout.sites)
            return StmtNode(layout=layout, inline_reads=() if closed else None), False

        # ---- return statement (cases 181, 182) ----
        if c == 181:
            ret_expr = vs[-1]
            expected_ret = self.current_func_ret or self.ts.prim("-")
            if ret_expr is not None:
                e = as_expr(ret_expr)
                if expected_ret.is_void():
                    self._report_code("e_unexpectedReturn")
                elif not e.gtype.could_have_scalar_size():
                    self._report_code("e_noBulkCopy", detail=e.gtype.pretty())
                else:
                    ok, err = self.ts.check_assign_convert(e.gtype, expected_ret)
                    if not ok and err:
                        self._report_conversion(err, expected_ret, e,
                                                f"cannot return {e.gtype.pretty()} as {expected_ret.pretty()}")
            else:
                if not expected_ret.is_void():
                    self._report_code("e_expectedReturn")
            reset_err()
            # ACE840 replaces the expression via ACD7F0 before A9EE90
            # compares the two return values to 1 and 0. In a fixed
            # function the integer literal 1 therefore becomes 4096.
            returned = ret_expr if isinstance(ret_expr, ExprNode) else None
            direct_value = returned.constant_as(expected_ret) if returned and returned.has_known_value() else None
            return StmtNode(returns=True, terminates=True, flow=Flow.STOP,
                            layout=emission.return_layout(as_expr(ret_expr) if ret_expr is not None else None,
                                                          expected_ret.mangled),
                            inline_reads=getattr(ret_expr, "inline_reads", None),
                            inline_barrier=ret_expr is None,
                            single_return=returned, direct_return_value=direct_value), False
        if c == 182:
            self.expected_error = "e_expectedReturnSemicolon"
            return v31, False

        # ---- Control flow: if / while / do-while / for (cases 190..199) ----
        if c == 190:
            # if (cond) { body }
            cond = self._condition_operand(as_expr(vs[-3]))
            ok, err = self.ts.check_bool_cond(cond.gtype)
            if not ok and err:
                self._report_code(err, detail=cond.gtype.pretty())
            body = vs[-1] if isinstance(vs[-1], StmtNode) else StmtNode(layout=jump_bounds.EMPTY)
            # 0xA9EE90 selects the emitted branch only after both branches
            # have passed through the parser and all their type checks.
            selected = cond.constant_condition()
            # A9EE90 asks for +32 before testing whether either arm exists.
            # Constant recovery during emission is not a parser diagnostic.
            recovery = bool(cond.constant_errors) or (selected is not False and body.constant_recovery)
            if cond.constant_errors:
                self._references.discard(len(vs) - 1)
            # The editor's condition emitter skips a literal-decided RHS.
            # A discarded condition (empty arm) and a value use different slots.
            short_circuit = selected is None and vs[-1] is not None and cond.branch_truth is not None
            if short_circuit:
                selected = cond.branch_truth
            if selected is False:
                self._references.discard(len(vs) - 1)
                layout = jump_bounds.EMPTY
                flow = Flow.NEXT
            elif selected is True:
                layout = body.layout
                flow = body.flow
            else:
                layout = jump_bounds.branch(vs[-5], cond, body.layout, empty_arm=vs[-1] is None)
                flow = body.flow | Flow.NEXT
            if short_circuit:
                layout = jump_bounds.Layout(checked=layout.checked, overflow=layout.overflow,
                                            sites=layout.sites, reason="short_circuit_layout",
                                            end_targets=layout.end_targets)
            if cond.constant_errors:
                # Only exits shared by both potential selections can prove
                # that a subsequent patch survives constant recovery.
                flow = body.flow & Flow.NEXT
            reset_err()
            # The inline scan sees the original K7 records. Only a +72
            # constant selects an arm before emission. A fixed short-circuit
            # exit is learned later, when removing dead patches.
            barrier = short_circuit or (body.inline_barrier if selected is True else (
                selected is None and LinkRecords.branch_barrier(cond, vs[-1])))
            return StmtNode(warns=body.warns, has_unreachable=body.has_unreachable, layout=layout, flow=flow,
                            constant_recovery=recovery, inline_barrier=barrier), False
        if c in (191, 192):
            # if (cond) { then } else { else } / else if ...
            cond = self._condition_operand(as_expr(vs[-5]))
            ok, err = self.ts.check_bool_cond(cond.gtype)
            if not ok and err:
                self._report_code(err, detail=cond.gtype.pretty())
            then_s = vs[-3] if isinstance(vs[-3], StmtNode) else StmtNode(layout=jump_bounds.EMPTY)
            else_s = vs[-1] if isinstance(vs[-1], StmtNode) else StmtNode(layout=jump_bounds.EMPTY)
            selected = cond.constant_condition()
            recovery = (bool(cond.constant_errors)
                        or selected is not False and then_s.constant_recovery
                        or selected is not True and else_s.constant_recovery)
            if cond.constant_errors:
                self._references.discard(len(vs) - 3)
                self._references.discard(len(vs) - 1)
            uses_value = LinkRecords.returns_condition(cond, then_s, else_s)
            short_circuit = (selected is None and not uses_value and cond.branch_truth is not None
                             and (vs[-3] is not None or vs[-1] is not None))
            if short_circuit:
                selected = cond.branch_truth
            layout = jump_bounds.UNKNOWN
            flow = then_s.flow | else_s.flow
            if selected is not None:
                self._references.discard(len(vs) - (1 if selected else 3))
                chosen = then_s if selected else else_s
                layout, flow = chosen.layout, chosen.flow
                if short_circuit:
                    layout = jump_bounds.Layout(checked=layout.checked, overflow=layout.overflow,
                                                sites=layout.sites, reason="short_circuit_layout",
                                                end_targets=layout.end_targets)
            elif uses_value:
                # 0xA9F00B emits the boolean in value context, then opcode 69.
                # ACDA40 has already wrapped a non-bool operand.
                # A9DC00 appends a null comparison for lowercase handles.
                raw = emission.value_raw(cond)
                if raw and cond.gtype.is_handle_lowercase():
                    raw += ((0, None), (59, None))
                layout = (emission.expression_layout(raw + ((69, None),)) if raw
                          else jump_bounds.Layout(reason="converted_return_condition"))
            elif vs[-3] is None:
                layout = jump_bounds.branch(vs[-7], cond, else_s.layout, inverted=True, empty_arm=vs[-1] is None)
            elif vs[-1] is None:
                layout = jump_bounds.branch(vs[-7], cond, then_s.layout)
            else:
                layout = jump_bounds.branch(vs[-7], cond, then_s.layout, otherwise=else_s.layout)
            if cond.constant_errors:
                flow = then_s.flow & else_s.flow
            reset_err()
            return StmtNode(
                layout=layout, flow=flow,
                constant_recovery=recovery,
                inline_barrier=(chosen.inline_barrier if selected is not None and not short_circuit else
                                LinkRecords.branch_barrier(cond, vs[-3], vs[-1])),
                returns=then_s.returns and else_s.returns,
                # ACDF00 does not visit the else arm if the then pointer is null.
                warns=vs[-3] is not None and (then_s.warns or else_s.warns),
                terminates=then_s.terminates and else_s.terminates,
                has_unreachable=then_s.has_unreachable or else_s.has_unreachable,
            ), False
        if c in (193, 195, 198):
            self.loop_depth += 1
            return v31, False
        if c == 194:
            # while (cond) { body }
            cond = self._condition_operand(as_expr(vs[-4]))
            ok, err = self.ts.check_bool_cond(cond.gtype)
            if not ok and err:
                self._report_code(err, detail=cond.gtype.pretty())
            body = vs[-1] if isinstance(vs[-1], StmtNode) else StmtNode(layout=jump_bounds.EMPTY)
            test = cond.loop_test()
            if test is False or cond.constant_errors:
                self._references.discard(len(vs) - 1)
            self.loop_depth = max(0, self.loop_depth - 1)
            reset_err()
            # A9F5EA and A9EA2B always emit a back edge for while and for.
            # The inline scan sees that patch even for an empty trip count.
            return StmtNode(has_unreachable=body.has_unreachable, inline_barrier=True,
                            flow=body.flow.after_loop(True if cond.constant_errors else test),
                            constant_recovery=body.constant_recovery or bool(cond.constant_errors),
                            layout=jump_bounds.branch(vs[-6], cond, body.layout, locals_by_name=self.locals)), False
        if c == 196:
            self.expected_error = "e_expectedDoWhileSemicolon"
            return v31, False
        if c == 197:
            # do { body } while (cond) ;
            cond = self._condition_operand(as_expr(vs[-4]))
            ok, err = self.ts.check_bool_cond(cond.gtype, do_while=True)
            if not ok and err:
                self._report_code(err, detail=cond.gtype.pretty())
            body = vs[-7] if isinstance(vs[-7], StmtNode) else StmtNode(layout=jump_bounds.EMPTY)
            if not body.flow.reaches_iteration_end:
                self._references.discard(len(vs) - 4)
            self.loop_depth = max(0, self.loop_depth - 1)
            reset_err()
            # The editor's do-while node can fall through even when its body returns.
            test = cond.loop_test()
            return StmtNode(has_unreachable=body.has_unreachable,
                            constant_recovery=body.constant_recovery or bool(cond.constant_errors),
                            inline_barrier=body.inline_barrier or test is not False,
                            flow=body.flow.after_loop(True if cond.constant_errors else test, post_test=True),
                            layout=jump_bounds.branch(vs[-9], cond, body.layout, locals_by_name=self.locals)), False
        if c == 199:
            # for (init; cond; step) { body }
            cond = None if vs[-6] is None else self._condition_operand(as_expr(vs[-6]))
            if cond is not None:
                ok, err = self.ts.check_bool_cond(cond.gtype)
                if not ok and err:
                    self._report_code(err, detail=cond.gtype.pretty())
            body = vs[-1] if isinstance(vs[-1], StmtNode) else StmtNode(layout=jump_bounds.EMPTY)
            test = True if cond is None else cond.loop_test()
            recovery = bool(cond and cond.constant_errors)
            if test is False or recovery:
                self._references.discard(len(vs) - 1)
            if test is False or recovery or not body.flow.reaches_iteration_end:
                self._references.discard(len(vs) - 4)
            # 0xA9E830 places the step before the back edge, outside the
            # initializer. Unsupported step instructions keep the size unknown.
            iteration = body.layout
            def for_part(node: object) -> jump_bounds.Layout:
                if node is None:
                    return jump_bounds.EMPTY
                return node.layout if isinstance(node, StmtNode) else as_expr(node).statement_layout

            step = for_part(vs[-4]) if body.flow.reaches_iteration_end else jump_bounds.EMPTY
            loop = jump_bounds.branch(vs[-10], cond, iteration, step=step, locals_by_name=self.locals)
            self.loop_depth = max(0, self.loop_depth - 1)
            reset_err()
            return StmtNode(has_unreachable=body.has_unreachable, inline_barrier=True,
                            flow=body.flow.after_loop(True if recovery else test),
                            constant_recovery=body.constant_recovery or recovery,
                            layout=for_part(vs[-8]).then(loop)), False

        # Control flow contextual error markers
        if c in (200, 201, 206):
            self.expected_error = "e_expectedLeftParen"
            return v31, False
        if c in (202, 205):
            self.expected_error = "e_expectedOpenBrace"
            return v31, False
        if c == 203:
            self.expected_error = "e_expectedBoolExpr"
            return v31, False
        if c in (204, 208):
            self.expected_error = "e_expectedRightParen"
            return vs[-1], False
        if c in (207, 213):
            self.expected_error = "e_expectedForSemicolon"
            return vs[-1], False
        if c == 212:
            self.expected_error = "e_expectedForSemicolon"
            return None, False

        # ---- Expressions (cases 216..252) ----
        if c == 216:
            # Array subscript: arr[idx]
            arr = as_expr(vs[-4])
            idx = as_expr(vs[-2])
            at = arr.gtype.strip_const()
            if at.kind == "any":
                if idx.gtype.kind != "any" and idx.gtype.strip_const().mangled != "4":
                    self._report_code("e_illegalIndex", detail=f"index has type {idx.gtype.pretty()}")
                return ExprNode(self.ts.any_type, is_lvalue=True), False
            if at.tag_char() not in ("[", "|"):
                self._report_code("e_notArray", detail=arr.gtype.pretty())
                return ExprNode(self.ts.prim("4"), is_lvalue=True), False
            if idx.gtype.kind != "any" and idx.gtype.strip_const().mangled != "4":
                self._report_code("e_illegalIndex", detail=f"index has type {idx.gtype.pretty()}")
            # Element type: for arrayref<T[N]>, unwrap '|' then '['
            inner = at.inner
            if at.tag_char() == "|" and inner is not None and inner.tag_char() == "[":
                elem_t = inner.inner or self.ts.prim("4")
            elif inner is not None:
                elem_t = inner
            else:
                elem_t = self.ts.prim("4")
            return addressing.subscript(arr, idx, ExprNode(elem_t, is_lvalue=True)), False

        if 217 <= c <= 220:
            return expressions.unary(c, as_expr(vs[-1]), self._report_code), False

        # ---- Struct member access: expr '.' field (cases 249, 250, 252) ----
        if c == 249:
            lhs = as_expr(vs[-2])
            lt = lhs.gtype.strip_const()
            if lt.kind == "any":
                self.active_struct = self.ts.any_type
            elif lt.tag_char() == "<":
                self.active_struct = lt
            elif lt.tag_char() == "," and lt.inner is not None:
                self.active_struct = lt.inner.strip_const()
            else:
                self._report_code("e_requireStruct", detail=lhs.gtype.pretty())
                self.active_struct = None
            return v31, False
        if c == 250:
            self.active_struct = self.declaring_struct
            fsym = vs[-1]
            if isinstance(fsym, Symbol) and fsym.gtype is not None:
                # Field and subscript nodes have their own writable slots
                # (0xACA950 and 0xACA940), independent of the base expression.
                field = ExprNode(fsym.gtype, is_lvalue=True)
                return addressing.field(as_expr(vs[-4]), fsym.name, field), False
            return as_expr(vs[-4]), False
        if c == 252:
            self._report_code("e_notStructField")
            self.active_struct = self.declaring_struct
            return None, True

        return v31, False

    # ------------------------------------------------------------------
    # Helper methods
    # ------------------------------------------------------------------
    def _push_local_scope(self, in_params: bool = False) -> None:
        self.locals = {}
        self.in_params = in_params
        self._param_offset = -12  # 0xAC7A7D, each formal consumes one 4-byte slot
        self.local_mem_bytes = 0
        self._local_offset = 0

    def _pop_local_scope(self) -> None:
        self.locals = None
        self.in_params = False
        self.local_mem_bytes = 0
        self._local_offset = 0

    def _record_sites(self, layout: jump_bounds.Layout, name: str) -> None:
        self._jump_checks += layout.checked
        for site in layout.sites:
            self._jump_sites.append({
                "function": name, "file": site.file, "line": site.line, "column": site.column,
                "keyword": site.keyword, "offset": site.offset, "reason": site.reason,
            })

    def _measure_initializer(self, symbol: object, target: GType, value: ExprNode | None, slot: int) -> None:
        layout = bytecode.initializer_layout(target, value)
        if layout.sites:
            self._record_sites(layout, "<global:" + getattr(symbol, "name", "") + ">")
            if layout.overflow and not self._global_overflow:
                self._global_overflow = layout.overflow
                self._references.jump(slot, layout.overflow)
        width = layout.encoded_bytes if bytecode.patches_complete(layout) else None
        location = self.lexer.current_loc()
        self._image.add_initializer(width, location)
        if width is None:
            file, line, column = location
            self._unmeasured_globals.append({
                "variable": getattr(symbol, "name", ""), "file": file, "line": line,
                "column": column, "reason": "initializer_encoding",
                "blockers": layout_trace.report(value, location, "initializer_encoding"),
            })

    def _contains_incomplete_struct(self, t: GType, target: GType) -> bool:
        return any(item is target for item in t.storage_types())

    def _validate_assign(self, lhs_type: GType, rhs: ExprNode, is_init: bool, lhs_is_lvalue: bool) -> None:
        self._validate_conversion(lhs_type, rhs, is_init, lhs_is_lvalue)
        rhs = rhs.parse_view or rhs
        if rhs.constant_errors and lhs_type.is_const_compile_time_primitive():
            self._constant_diagnostics(rhs)

    def _condition_operand(self, expr: ExprNode) -> ExprNode:
        # c229 has no +72 constant. A9DC00 emits the handle followed by
        # 0, 59, then AA3CB3 folds the comparison and K7/72 into K7/74.
        # The empty-string opcode 1 is still a runtime operand here.
        if expr.string_nonempty is not None:
            value = emission.value_layout(expr)
            expr.condition_layout = jump_bounds.TestLayout(
                value.encoded_bytes, 74, first_opcode=value.first_opcode,
                leading_raw=emission.value_raw(expr) or ())
            return expr
        # A non-bool ! keeps its operand's type. The wrapper requests
        # its +8 value (A9D480 appends 18), bypassing +24's inversion.
        value = expr.value_layout
        if (value.last_opcode == 18 and value.encoded_bytes is not None
                and expr.gtype.tag_char() not in ("?", "3")):
            expr.condition_layout = jump_bounds.TestLayout(
                value.encoded_bytes, 74 if expr.gtype.is_handle_lowercase() else 72,
                first_opcode=value.first_opcode, leading_raw=value.raw or (),
                value_sites=value.sites, value_overflow=value.overflow)
            return expr
        # ACDA40 / A9DC00: converting a runtime fixed to bool appends
        # immediate 12 and SAR. The discard slot just forwards the request.
        if expr.gtype.mangled != "3" or expr.is_const_expr:
            return expr
        raw = emission.value_raw(expr)
        layout = (emission.expression_layout(raw + ((2, 12), (50, None))) if raw
                  else jump_bounds.Layout(reason="fixed_condition"))
        return ExprNode(self.ts.prim("?"), value_layout=layout, statement_layout=expr.statement_layout,
                        discard_barrier=expr.discard_barrier,
                        first_token=expr.first_token, last_token=expr.last_token, blockers=expr.blockers)

    def _constant_diagnostics(self, value: ExprNode) -> None:
        for code in value.constant_errors:
            self._report_code(code)

    def _validate_conversion(self, lhs_type: GType, rhs: ExprNode, is_init: bool, lhs_is_lvalue: bool) -> None:
        """Validate assignment and variable initialization semantics."""
        if lhs_type.is_const():
            if not is_init:
                self._report_code("e_constAssigned")
                return
            if lhs_type.is_const_compile_time_primitive() and not rhs.is_const_expr:
                self._report_code("e_constNotAllowedHere", detail="const primitive requires compile-time constant")
                return
        else:
            if not lhs_is_lvalue:
                self._report_code("e_badLValue")
                return
        ok, err = self.ts.check_assign_convert(rhs.gtype, lhs_type)
        if not ok and err:
            self._report_conversion(err, lhs_type, rhs,
                                    f"cannot assign {rhs.gtype.pretty()} to {lhs_type.pretty()}")

    @staticmethod
    def _seq_stmt(a: object, b: object) -> StmtNode:
        sa = a if isinstance(a, StmtNode) else None
        sb = b if isinstance(b, StmtNode) else None
        if sa is None and sb is None:
            return StmtNode()
        if sa is None:
            # The first element still gains one sequence wrapper. Collapse
            # that wrapper in place, preserving the child's warning predicate.
            sb.child_warns = sb.warns
            return sb  # type: ignore
        if sb is None:
            return sa
        layout = sa.layout.then(sb.layout) if sa.flow.falls_through else sa.layout
        blockers = None
        if layout.encoded_bytes is None:
            blockers = layout_trace.collect(sa, sb) if sa.flow.falls_through else sa.blockers
        return StmtNode(
            returns=sb.returns,
            warns=sb.warns or sa.returns or sa.warns,
            child_warns=sb.warns,
            constant_recovery=sa.constant_recovery or sb.constant_recovery,
            terminates=sa.terminates or sb.terminates,
            has_unreachable=sa.has_unreachable or sb.has_unreachable or sa.terminates,
            layout=layout, blockers=blockers,
            inline_reads=LinkRecords.sequence_reads(sa.inline_reads, sb.inline_reads),
            inline_suffix=(LinkRecords.sequence_suffix(sa, sb)
                           if sa.has_unreachable or sb.has_unreachable or not sa.flow.falls_through else ()),
            # Inline eligibility is scanned before unreachable instructions are deleted.
            inline_barrier=sa.inline_barrier or sb.inline_barrier or LinkRecords.repeated_load(sa, sb),
            flow=sa.flow.then(sb.flow),
        )
