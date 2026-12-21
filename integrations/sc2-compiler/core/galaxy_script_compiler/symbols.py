"""Declaration identity and visibility for one translation unit (98370)."""
from __future__ import annotations

from dataclasses import dataclass

from .lexer import TOK_LOCAL_VAR
from .typesys import GType


@dataclass(eq=False)
class Symbol:
    name: str
    kind: int
    gtype: GType | None = None
    const_val: int | None = None
    has_body: bool = False
    is_static: bool = False
    is_external: bool = False
    defined_file: str = ""
    defined_line: int = 0
    offset: int | None = None
    native_index: int | None = None
    unresolved_constant: bool = False
    recovery_value: int | None = None

    def local_copy(self, type_: GType, filename: str, offset: int | None = None) -> Symbol:
        # AC65E0/AC7800 copy name and line, never the old visibility key,
        # storage, binding or type. +48 identifies the current source.
        return Symbol(self.name, TOK_LOCAL_VAR, type_, defined_file=filename,
                      defined_line=self.defined_line, offset=offset)

    def semantic_value(self) -> int | None:
        # ACC0F4 writes even after reporting an invalid constant assignment.
        # Keep that recovery separate from the initializer's original value.
        return self.const_val if self.recovery_value is None else self.recovery_value

    def has_const_object_slot(self) -> bool:
        """AC9E80 accepts # for +72. AA8940 only writes numeric constants.

        A stored const handle still loads from its address at run time.
        Its AC99F0 slot starts at zero and is looked up again at emission.
        """
        t = self.gtype
        return bool(t and t.is_const() and t.strip_const().kind == "prim"
                    and not t.is_const_compile_time_primitive()
                    and not self.is_external and not self.unresolved_constant)


class GlobalSymbols:
    """The private and shared namespaces. A prototype may change visibility."""

    def __init__(self) -> None:
        self.private: dict[tuple[str, str], Symbol] = {}
        self.public: dict[str, Symbol] = {}
        self._emitted_constants: dict[str, int] = {}
        self._early_reads: dict[str, set[int | None]] = {}
        self.forward_slots: dict[str, int] = {}

    def emit_local_constant(self, name: str, value: int) -> None:
        # A9E35C replays numeric initializers in a fresh function scope.
        # AC9930 looks up visibility -1 *before* installing a local. A
        # matching public slot therefore remains changed for later bodies.
        # Global initializers are emitted first, including later declarations.
        self._emitted_constants[name] = value

    def emission_slot(self, sym: Symbol) -> int | None:
        if sym.is_static:
            return sym.semantic_value()
        prior = self.public.get(sym.name)
        if sym.kind == TOK_LOCAL_VAR and sym.has_const_object_slot():
            # Stored const objects are never re-registered by A9E35C.
            if prior is None:
                if sym.name in self.forward_slots:
                    return self._emitted_constants.get(sym.name, self.forward_slots[sym.name])
                self._early_reads.setdefault(sym.name, set()).add(self._emitted_constants.get(sym.name))
                return 0
            return self._emitted_constants.get(sym.name, prior.semantic_value() or 0)
        return self._emitted_constants.get(sym.name, sym.semantic_value())

    def late_bindings(self) -> dict[str, int]:
        """Only a later public definition changing an observed zero needs replay."""
        affected = {}
        for name, reads in self._early_reads.items():
            global_ = self.public.get(name)
            if global_ is not None:
                initial = global_.semantic_value() or 0
                if any(initial if value is None else value for value in reads):
                    affected[name] = initial
        return affected

    def declare(self, sym: Symbol, *, private_file: str | None = None) -> None:
        sym.is_static = private_file is not None
        if private_file is None:
            self.public[sym.name] = sym
        else:
            if self.public.get(sym.name) is sym:
                del self.public[sym.name]
            self.private[private_file, sym.name] = sym

    def lookup(self, name: str, filename: str, local: dict[str, Symbol] | None) -> Symbol | None:
        # AC73E0 searches visibility domains before scopes. Parameters and
        # locals have the shared key (-1), even when cloned from a static.
        if self.private:
            private = self.private.get((filename, name))
            if private is not None:
                return private
        if local and name in local:
            return local[name]
        return self.public.get(name)
