"""Streaming stack-based lexical analyzer for StarCraft II Galaxy scripts.

Modified by StarCraftIIAgent to accelerate ASCII identifier and punctuation scanning.
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Callable, Optional

from .source_text import scanner_text

_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_]*")

# Keyword -> parser token ID mapping for Galaxy
KEYWORDS: dict[str, int] = {
    "else": 279,
    "abilcmd": 280,
    "actor": 281,
    "actorscope": 282,
    "aifilter": 283,
    "arrayref": 284,
    "bank": 285,
    "bitmask": 286,
    "bool": 287,
    "byte": 288,
    "camerainfo": 289,
    "char": 290,
    "color": 291,
    "const": 292,
    "datetime": 293,
    "doodad": 294,
    "effecthistory": 295,
    "fixed": 296,
    "funcref": 297,
    "generichandle": 298,
    "handle": 299,
    "int": 300,
    "marker": 301,
    "order": 302,
    "playergroup": 303,
    "point": 304,
    "region": 305,
    "revealer": 306,
    "sound": 307,
    "soundlink": 308,
    "string": 309,
    "structref": 310,
    "text": 311,
    "timer": 312,
    "transmissionsource": 313,
    "trigger": 314,
    "unit": 315,
    "unitfilter": 316,
    "unitgroup": 317,
    "unitref": 318,
    "wave": 319,
    "waveinfo": 320,
    "wavetarget": 321,
    "void": 322,
    "true": 323,
    "false": 324,
    "null": 325,
    "nullref": 326,
    "struct": 327,
    "typedef": 328,
    "break": 329,
    "continue": 330,
    "default": 331,
    "do": 332,
    "for": 333,
    "if": 334,
    "include": 335,
    "native": 336,
    "return": 337,
    "static": 338,
    "while": 339,
    "breakpoint": 340,
}

# Reserved C/C++ keywords explicitly rejected by Galaxy with dedicated error codes
FORBIDDEN_KEYWORDS: dict[str, str] = {
    "signed": "e_unexpectedSign",
    "unsigned": "e_unexpectedSign",
    "goto": "e_unexpectedGoto",
    "new": "e_unexpectedNew",
    "switch": "e_unexpectedSwitch",
}

# Multi-character operators and their parser token IDs
OPS_3: dict[str, int] = {
    ">>=": 341,
    "<<=": 342,
}

OPS_2: dict[str, int] = {
    "+=": 343,
    "-=": 344,
    "*=": 345,
    "/=": 346,
    "%=": 347,
    "&=": 348,
    "^=": 349,
    "|=": 350,
    ">>": 277,
    "<<": 276,
    "&&": 271,
    "||": 270,
    "<=": 275,
    ">=": 274,
    "==": 273,
    "!=": 272,
}

# Escape sequence table for string and character literals
ESCAPE_CHARS: dict[str, int] = {
    '"': 34,
    "'": 39,
    "?": 63,
    "\\": 92,
    "a": 7,
    "b": 8,
    "f": 12,
    "n": 10,
    "r": 13,
    "t": 9,
    "v": 11,
}

# ASCII character classification helpers matching Galaxy lexer rules
def _is_ascii_alpha(ch: str) -> bool:
    o = ord(ch)
    return (65 <= o <= 90) or (97 <= o <= 122)


def _is_ascii_digit(ch: str) -> bool:
    o = ord(ch)
    return 48 <= o <= 57


def _is_ascii_alnum(ch: str) -> bool:
    o = ord(ch)
    return (48 <= o <= 57) or (65 <= o <= 90) or (97 <= o <= 122)


def _signed_byte(b: int) -> int:
    return b - 256 if b >= 128 else b


# Token IDs for literals & symbols
TOK_EOF = 0
TOK_INT_LIT = 259
TOK_CHAR_LIT = 260
TOK_FIXED_LIT = 261
TOK_NEW_IDENT = 262
TOK_TYPEDEF_SYM = 263
TOK_GLOBAL_VAR = 264
TOK_LOCAL_VAR = 265
TOK_NATIVE_FUNC = 266
TOK_USER_FUNC = 267
TOK_STRING_LIT = 268
TOK_STRUCT_FIELD = 269

# 0xAC8219 reserves 2048 scanner states. A delimiter may consume the last
# slot only if it transitions to stop state 400 (0xAC8D36).
SCANNER_CAPACITY = 2048


def _scan_exhausted(text: str, start: int, end: int) -> bool:
    """The DFA advances one state per byte, before escape decoding."""
    length = end - start
    return length >= SCANNER_CAPACITY or (
        length >= SCANNER_CAPACITY // 4 and len(text[start:end].encode("utf-8")) >= SCANNER_CAPACITY
    )


@dataclass(slots=True)
class Token:
    kind: int
    value: object
    text: str
    file: str
    line: int
    col: int
    string_bytes: int = 0  # decoded payload, excluding its trailing zero


class SourceBuffer:
    def __init__(self, filename: str, text: str) -> None:
        self.filename = filename
        self.text = scanner_text(text)
        self.length = len(self.text)
        self.physical_end = self.length
        self.prefix_location: tuple[str, int, int] | None = None
        self.pos = 0
        self.line = 1
        self.col = 1
        self.package_lf_prefix = 0
        # Only normalized LF advances the scanner. splitlines() also breaks
        # on form feeds and Unicode separators inside strings and comments.
        self.lines = text.split("\n")
        if not self.lines[-1]:
            self.lines.pop()

    def get_line(self, lineno: int) -> Optional[str]:
        if 1 <= lineno <= len(self.lines):
            return self.lines[lineno - 1]
        return None


class GalaxyLexer:
    """
    Stack-based streaming lexer for Galaxy (supports `include` push/pop
    and dynamic symbol-table classification of identifiers on every token!).
    """

    def __init__(
        self,
        classify_ident: Callable[[str, str, int, int], tuple[int, object]],
        report_error: Callable[[str, str, int, int, Optional[str], str], None],
    ) -> None:
        self._stack: list[SourceBuffer] = []
        self._source_lines: dict[str, list[str]] = {}
        self._classify_ident = classify_ident
        self._report = report_error
        self.last_token: Optional[Token] = None
        self.token_count: int = 0

    def push_source(self, filename: str, text: str) -> None:
        """Push the exact, already fingerprinted text from prepare_source()."""
        buf = SourceBuffer(filename, text)
        # The quote's overread can already have popped one or more
        # exhausted frames. Refill from the first physical continuation.
        while len(self._stack) > 1 and self._stack[-1].pos >= self._stack[-1].physical_end:
            self._pop_source()
        parent = self.current
        if parent and text and parent.pos < parent.length:
            # AC8BF0 buffers one byte after the quote before action 2.
            # Consume whitespace now so a trailing child comment resumes
            # *after* that byte. A nonspace ASCII byte starts the next token.
            ch = parent.text[parent.pos]
            if ch.isascii():
                parent.pos += 1
                if ch == "\n":
                    parent.line += 1
                    parent.col = 1
                else:
                    if ch not in " \t\r\f\v":
                        buf.prefix_location = (parent.filename, parent.line, parent.col)
                        buf.text = ch + buf.text
                        buf.length += 1
                        buf.col = 0
                    parent.col += 1
        # AC8AB0 returns to the parent *inside* a token scan. Expose a
        # bounded preview, leaving physical cursors unchanged until commit.
        buf.physical_end = buf.length
        if parent and parent.pos < parent.length:
            buf.text += parent.text[parent.pos:parent.pos + SCANNER_CAPACITY]
            buf.length = len(buf.text)
        self._stack.append(buf)
        self._source_lines[filename] = buf.lines

    @property
    def current(self) -> Optional[SourceBuffer]:
        return self._stack[-1] if self._stack else None

    def current_loc(self) -> tuple[str, int, int]:
        if self.last_token is not None:
            return self.last_token.file, self.last_token.line, self.last_token.col
        if self._stack:
            b = self._stack[-1]
            return b.filename, b.line, b.col
        return "<input>", 1, 1

    def editor_line_at_terminator(self) -> int | None:
        """98370 restores the entry frame's saved line during EOF lookahead.

        Only expose a different panel line for an immediately terminal ';'.
        An include frame restores its parent instead (0xAC8AE3–0xAC8B09).
        """
        if len(self._stack) != 1 or self.last_token is None:
            return None
        buf = self._stack[0]
        if (self.last_token.kind in (ord(";"), TOK_EOF) and buf.line > 1
                and buf.pos == buf.length and buf.text.endswith(";")):
            return 1
        return None

    def editor_line_after_include(self, include: dict) -> int | None:
        """One LF immediately after the include is consumed on the child frame.

        AC8AE3 restores the parent's saved line. Limit this prediction to
        the simple direct include case where the original text is known.
        """
        token = self.last_token
        if (len(self._stack) != 1 or token is None or token.kind == TOK_EOF
                or self._stack[0].pos == self._stack[0].length
                or token.file != include["from_file"] or token.line <= include["line"]):
            return None
        source_line = self._stack[0].get_line(include["line"])
        literal = '"' + include["include"] + '"'
        if source_line and source_line[include["column"] - 1:] == literal:
            return token.line - 1
        return None

    def editor_line_in_package(self, loaded) -> int | None:
        """Adjust a physical package member for prior child-frame lookaheads.

        Only literal includes followed immediately by a raw LF before the
        first CR are proven here. A duplicate, missing or empty member never
        pushes a child frame. Preserve the physical line for editing.
        """
        buf, token = self.current, self.last_token
        if (not buf or not buf.package_lf_prefix or not token or token.file != buf.filename
                or token.kind == TOK_EOF or buf.pos == buf.physical_end):
            return None
        skipped = 0
        for text, row in loaded:
            line = row["line"]
            if not text or row["from_file"] != token.file or line >= token.line:
                continue
            if line > buf.package_lf_prefix:
                return None
            source = buf.get_line(line)
            if source and source[row["column"] - 1:] == '"' + row["include"] + '"':
                skipped += 1
        return token.line - skipped if 0 < skipped < token.line else None

    def get_source_line(self, filename: str, lineno: int) -> Optional[str]:
        for buf in reversed(self._stack):
            if buf.filename == filename:
                return buf.get_line(lineno)
        lines = self._source_lines.get(filename)
        if lines is not None and 1 <= lineno <= len(lines):
            return lines[lineno - 1]
        return None

    def peek_next_non_ws(self) -> str:
        if not self._stack:
            return ""
        buf = self._stack[-1]
        pos = buf.pos
        n = buf.length
        text = buf.text
        while pos < n:
            if text[pos] in " \t\r\n\f\v":
                pos += 1
            elif text.startswith("//", pos):
                newline = text.find("\n", pos + 2)
                pos = n if newline < 0 else newline + 1
            else:
                break
        return text[pos] if pos < n else ""

    def _emit(self, kind: int, value: object, text: str, buf: SourceBuffer, line: int, col: int) -> Token:
        file = buf.filename
        if buf.prefix_location and buf.pos == len(text):
            file, line, col = buf.prefix_location
        tok = Token(kind, value, text, file, line, col)
        self.last_token = tok
        self.token_count += 1
        return tok

    def _scanner_error(self, buf: SourceBuffer, category: str) -> Token:
        # 0xAC9410 emits a hard error. 0xACAC11 maps -2 to EOF.
        self._report("e_internalGalaxyError", buf.filename, buf.line, max(1, buf.col),
                     f"{category} reaches {SCANNER_CAPACITY}-byte scanner limit", "error")
        buf.pos = buf.length
        return self._emit(TOK_EOF, None, "", buf, buf.line, buf.col)

    def _pop_source(self) -> None:
        child = self._stack.pop()
        count = child.pos - child.physical_end
        if count > 0:
            parent = self._stack[-1]
            consumed = parent.text[parent.pos:parent.pos + count]
            parent.pos += count
            parent.line += consumed.count("\n")
            last_lf = consumed.rfind("\n")
            parent.col = parent.col + count if last_lf < 0 else count - last_lf

    def visibility_file(self, scanned_end: int | None = None) -> str:
        """The stop byte is read before AC73E0 / AC7BF0 use the file ID."""
        current = self._stack[-1]
        count = (current.pos if scanned_end is None else scanned_end) - current.physical_end
        if count < 0:
            return current.filename
        for parent in reversed(self._stack[:-1]):
            available = parent.physical_end - parent.pos
            if count < available:
                return parent.filename
            count -= available
        return self._stack[0].filename

    def next_token(self) -> Token:
        while self._stack:
            buf = self._stack[-1]
            text = buf.text
            n = buf.length
            pos = buf.pos

            # Skip whitespace and // comments
            while pos < buf.physical_end:
                ch = text[pos]
                if ch in " \t\r\f\v":
                    pos += 1
                    buf.col += 1
                elif ch == "\n":
                    pos += 1
                    buf.line += 1
                    buf.col = 1
                elif ch == "/" and text.startswith("//", pos):
                    end = text.find("\n", pos + 2)
                    if end < 0:
                        end = n
                    if _scan_exhausted(text, pos, end):
                        return self._scanner_error(buf, "line comment")
                    buf.col += end - pos
                    pos = end
                else:
                    break

            buf.pos = pos
            if pos >= buf.physical_end:
                # Reached EOF of current buffer; pop if included file
                if len(self._stack) > 1:
                    self._pop_source()
                    continue
                return self._emit(TOK_EOF, None, "", buf, buf.line, buf.col)

            start_line, start_col = buf.line, buf.col or 1
            ch = text[pos]

            # Scanner rules 96 and 97 resume at the end of the matched
            # prefix (AC8E5D). The suffix still participates in parsing.
            if ch == "#" or (ch == "/" and text.startswith("/*", pos)):
                prefix, code = ("#", "e_unexpectedDirective") if ch == "#" else ("/*", "e_unexpectedComment")
                self._report(code, buf.filename, start_line, start_col, prefix, "error")
                buf.col += len(prefix)
                buf.pos = pos + len(prefix)
                continue

            # ++ and -- -> e_unexpectedOperator (Flex cases 0x5E, 0x5F)
            if (ch == "+" and pos + 1 < n and text[pos + 1] == "+") or (
                ch == "-" and pos + 1 < n and text[pos + 1] == "-"
            ):
                op = text[pos : pos + 2]
                self._report("e_unexpectedOperator", buf.filename, start_line, start_col, op, "error")
                buf.pos = pos + 2
                buf.col += 2
                continue

            # Identifiers & Keywords: Galaxy identifier rule [A-Za-z](?:[A-Za-z0-9_]*[A-Za-z0-9])?
            # Leading '_' enters Flex state 41 -> rule 98 (single-char ASCII 95 -> yytranslate[95]=2 syntax error).
            # Trailing '_' enters non-accepting state 77 -> Flex rolls back before trailing '_' so '_' is emitted separately.
            if ch in "(),;{}[]":
                buf.pos = pos + 1
                buf.col += 1
                return self._emit(ord(ch), ch, ch, buf, start_line, start_col)

            if "A" <= ch <= "Z" or "a" <= ch <= "z":
                end = _IDENTIFIER.match(text, pos, n).end()
                if end - pos >= SCANNER_CAPACITY:
                    return self._scanner_error(buf, "identifier")
                scanned_end = end
                while end > pos + 1 and text[end - 1] == "_":
                    end -= 1
                word = text[pos:end]
                buf.pos = end
                buf.col += end - pos

                if word in FORBIDDEN_KEYWORDS:
                    self._report(FORBIDDEN_KEYWORDS[word], buf.filename, start_line, start_col, word, "error")
                    continue

                if word in KEYWORDS:
                    return self._emit(KEYWORDS[word], word, word, buf, start_line, start_col)

                # 0xAC7800 interns the full byte length; 0xAC7260 checks it.
                scope = self.visibility_file(scanned_end) if scanned_end >= buf.physical_end else buf.filename
                tok_kind, sym_val = self._classify_ident(word, scope, start_line, start_col)
                return self._emit(tok_kind, sym_val, word, buf, start_line, start_col)

            # Numbers: hex (0x...), fixed (digits.digits or .digits), octal (0...), decimal
            if "0" <= ch <= "9" or (ch == "." and pos + 1 < n and _is_ascii_digit(text[pos + 1])):
                return self._lex_number(buf, start_line, start_col)

            if ch == '"' or ch == "'":
                return self._quoted_token(buf, start_line, start_col)

            # 3-char operators (>>=, <<=)
            if ch in "<>" and pos + 3 <= n and text[pos : pos + 3] in OPS_3:
                op = text[pos : pos + 3]
                buf.pos = pos + 3
                buf.col += 3
                return self._emit(OPS_3[op], op, op, buf, start_line, start_col)

            # 2-char operators
            if pos + 2 <= n and text[pos : pos + 2] in OPS_2:
                op = text[pos : pos + 2]
                buf.pos = pos + 2
                buf.col += 2
                return self._emit(OPS_2[op], op, op, buf, start_line, start_col)

            # Single-character punctuation/operator (Flex case 0x62)
            buf.pos = pos + 1
            buf.col += 1
            oc = ord(ch)
            if oc < 128:
                return self._emit(oc, ch, ch, buf, start_line, start_col)
            self._report("e_illegalCharacter", buf.filename, start_line, start_col, repr(ch), "error")
            continue

        return Token(TOK_EOF, None, "", "<input>", 1, 1)

    def _lex_number(self, buf: SourceBuffer, start_line: int, start_col: int) -> Token:
        text = buf.text
        n = buf.length
        pos = buf.pos

        # State 73 (0x or 0X) only accepts after a hex digit. Otherwise
        # the scanner returns the preceding zero and reads the identifier next.
        hex_digits = "0123456789abcdefABCDEF"
        if text.startswith(("0x", "0X"), pos) and pos + 2 < n and text[pos + 2] in hex_digits:
            end = pos + 3
            while end < n and text[end] in hex_digits:
                end += 1
            base = 16
        else:
            end = pos
            while end < n and _is_ascii_digit(text[end]):
                end += 1
            base = 8 if text[pos] == "0" else 10
            if end < n and text[end] == ".":
                end += 1
                while end < n and _is_ascii_digit(text[end]):
                    end += 1

        if end - pos >= SCANNER_CAPACITY:
            return self._scanner_error(buf, "number")
        raw = text[pos:end]
        buf.pos = end
        buf.col += end - pos

        if "." in raw:
            # The editor rounds the first 12 decimal places to 20.12 fixed-point.
            whole, fraction = raw.split(".")
            decimal_scale = 10**12
            fraction_value = int(fraction[:12].ljust(12, "0"))
            fraction_bits = (fraction_value * 4096 + decimal_scale // 2) // decimal_scale

            # Only 20 integer bits survive the shift into the final 32-bit word.
            whole_value = 0
            for digit in whole:
                whole_value = (whole_value * 10 + int(digit)) & 0xFFFFF
            fixed_bits = ((whole_value << 12) + fraction_bits) & 0xFFFFFFFF
            if fixed_bits >= 0x80000000:
                fixed_bits -= 0x100000000
            return self._emit(TOK_FIXED_LIT, fixed_bits, raw, buf, start_line, start_col)

        # Cases 0x45-0x47 keep the low 32 bits at the first failing digit.
        # The octal action also reports overflow at exactly INT_MAX.
        limit = 0x7FFFFFFE if base == 8 else 0x7FFFFFFF
        digits = raw[2:] if base == 16 else raw
        val = 0
        for c in digits:
            digit = int(c, 16)
            if digit >= base:
                self._report("e_illegalOctal", buf.filename, start_line, start_col, raw, "error")
                break
            val = val * base + digit
            if val > limit:
                self._report("e_numericOverflow", buf.filename, start_line, start_col, raw, "error")
                val = ((val + 0x80000000) & 0xFFFFFFFF) - 0x80000000
                break
        return self._emit(TOK_INT_LIT, val, raw, buf, start_line, start_col)

    def _quoted_token(self, buf: SourceBuffer, start_line: int, start_col: int) -> Token:
        """The DFA selects a whole token before the character or string action."""
        text = buf.text
        start = buf.pos
        quote = text[start]
        pos = start + 1
        closed = False
        while pos < buf.length and pos - start < SCANNER_CAPACITY:
            ch = text[pos]
            if ch == quote:
                # State 25 cannot close immediately. State 26 accepts "".
                if quote == '"' or pos > start + 1:
                    pos += 1
                    closed = True
                break
            pos += 1
            if ch == "\\" and pos < buf.length:
                if text[pos] == "\n":
                    break  # Escape states 61/65 stop on LF.
                pos += 1
        if _scan_exhausted(text, start, pos):
            return self._scanner_error(buf, "quoted literal")
        if not closed:
            # Fall back to the opening quote's one-byte action (rule 98).
            buf.pos += 1
            buf.col += 1
            return self._emit(ord(quote), quote, quote, buf, start_line, start_col)

        raw = text[start:pos]
        buf.pos = pos
        newlines = raw.count("\n")
        if newlines:
            buf.line += newlines
            buf.col = len(raw) - raw.rfind("\n")
            # 0xAC83E0 recognizes FourCC before the newline check. Both
            # newline-error paths return token 260, even for double quotes.
            if quote == '"' or len(raw.encode("utf-8")) != 6:
                self._report("e_newlineConst", buf.filename, start_line, start_col, None, "error")
                return self._emit(TOK_CHAR_LIT, 0, raw, buf, start_line, start_col)
        else:
            buf.col += len(raw)
        if quote == "'":
            return self._decode_char(buf, raw, start_line, start_col)
        if "\\" not in raw:
            token = self._emit(TOK_STRING_LIT, raw[1:-1], raw, buf, start_line, start_col)
            token.string_bytes = len(raw.encode("utf-8")) - 2
            return token
        return self._decode_string(buf, raw, start_line, start_col)

    def _decode_string(self, buf: SourceBuffer, raw: str, start_line: int, start_col: int) -> Token:
        text = raw
        pos = 1
        n = len(text) - 1
        out_chars: list[str] = []
        extra_utf8_bytes = 0
        invalid_escape = ""
        # 0xAC8815 stops decoding at the first invalid escape.
        while pos < n and not invalid_escape:
            ch = text[pos]
            if ch == "\\":
                pos += 1
                esc = text[pos]
                if esc == "x":
                    pos += 1
                    # With no hex digits the editor emits a single zero byte.
                    hval = 0
                    while pos < n and text[pos] in "0123456789abcdefABCDEF":
                        hval = hval * 16 + int(text[pos], 16)
                        pos += 1
                        if hval > 0xFF:
                            invalid_escape = "\\x..."
                            break
                    if not invalid_escape:
                        out_chars.append(chr(hval))
                elif "0" <= esc <= "9":
                    oval = 0
                    while pos < n and "0" <= text[pos] <= "9":
                        if text[pos] in ("8", "9"):
                            invalid_escape = "\\" + text[pos]
                            pos += 1
                            break
                        oval = oval * 8 + (ord(text[pos]) - 48)
                        pos += 1
                        if oval > 0xFF:
                            invalid_escape = "octal escape exceeds 255"
                            break
                    if not invalid_escape:
                        out_chars.append(chr(oval))
                elif esc in ESCAPE_CHARS:
                    out_chars.append(chr(ESCAPE_CHARS[esc]))
                    pos += 1
                else:
                    invalid_escape = "\\" + esc
                    out_chars.append("\0")  # 0xAC886C stores the lookup result before checking it.
                    pos += 1
            else:
                out_chars.append(ch)
                # A numeric escape always produces one byte, even when its
                # decoded value would need two bytes if re-encoded as UTF-8.
                if not ch.isascii():
                    extra_utf8_bytes += len(ch.encode("utf-8")) - 1
                pos += 1

        if invalid_escape:
            self._report("e_illegalEscapeSeq", buf.filename, start_line, start_col, invalid_escape, "error")
        token = self._emit(TOK_STRING_LIT, "".join(out_chars), raw, buf, start_line, start_col)
        token.string_bytes = len(out_chars) + extra_utf8_bytes
        return token

    def _decode_char(self, buf: SourceBuffer, raw: str, start_line: int, start_col: int) -> Token:
        # FourCC rule: 6 raw bytes (quotes + 4 bytes) yield TOK_INT_LIT before escape decoding:
        # Checked by raw UTF-8 byte length BEFORE backslash escape handling!
        # Any 6-byte single-quoted literal (e.g. 'Terr' AND '\x41') becomes a 32-bit int token (259).
        raw_bytes = raw.encode("utf-8")
        if len(raw_bytes) == 6:
            b1 = _signed_byte(raw_bytes[1])
            b2 = _signed_byte(raw_bytes[2])
            b3 = _signed_byte(raw_bytes[3])
            b4 = _signed_byte(raw_bytes[4])
            val = (((((b1 << 8) + b2) << 8) + b3) << 8) + b4
            val = ((val + 0x80000000) & 0xFFFFFFFF) - 0x80000000
            return self._emit(TOK_INT_LIT, val, raw, buf, start_line, start_col)

        inner_bytes = raw_bytes[1:-1]
        inner = raw[1:-1]
        if not inner_bytes:
            self._report("e_illegalCharacter", buf.filename, start_line, start_col, raw, "error")
            return self._emit(TOK_CHAR_LIT, 0, raw, buf, start_line, start_col)

        if inner_bytes[0] == 92:  # '\\'
            if inner.startswith("\\x") or (len(inner) > 1 and _is_ascii_digit(inner[1])):
                base = 16 if inner[1] == "x" else 8
                digits = inner_bytes[2:] if base == 16 else inner_bytes[1:]
                # 0xAC84A1 / 0xAC8525 use the same hex digit conversion,
                # even for the base-8 accumulator. Strings use stricter rules.
                val = 0
                for digit in digits:
                    if digit == 39:
                        break
                    if digit in b"0123456789abcdefABCDEF":
                        value = int(chr(digit), 16)
                    else:
                        self._report("e_illegalCharacter", buf.filename, start_line, start_col, raw, "error")
                        value = _signed_byte(digit) - 48
                    val = base * val + value
                    if not 0 <= val <= 0xFF:
                        break
                if not digits or not 0 <= val <= 0xFF:
                    self._report("e_illegalEscapeSeq", buf.filename, start_line, start_col, raw, "error")
            else:
                val = ESCAPE_CHARS.get(inner[1:2], 0)
                if not val or len(inner_bytes) != 2:
                    self._report("e_illegalEscapeSeq", buf.filename, start_line, start_col, raw, "error")
            return self._emit(TOK_CHAR_LIT, val, raw, buf, start_line, start_col)

        if len(inner_bytes) != 1:
            self._report("e_illegalCharacter", buf.filename, start_line, start_col, raw, "error")
            return self._emit(TOK_CHAR_LIT, inner_bytes[0], raw, buf, start_line, start_col)

        return self._emit(TOK_CHAR_LIT, inner_bytes[0], raw, buf, start_line, start_col)
