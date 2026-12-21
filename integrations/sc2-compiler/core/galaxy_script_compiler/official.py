"""SC2Compiler host contract. Build identifiers from NstzJC, revision b8aa8008.

The host supplies only resolved dependencies. This module replaces upstream
library discovery and provides no filesystem or depot lookup.
"""
from typing import Protocol

CATALOG_BUILD = "B98370-WIN"
EDITOR_SHA256 = "ed6e2636af6dc4cd2dd67c1ed6f6f3d14188628749e1498693cb9f09098eee17"


class OfficialLibraries(Protocol):
    script_prefixes: tuple
    unavailable_mods: frozenset
    unresolved_mods: dict
    report: dict

    def check_script_origin(self, origin, path, sha256): ...
    def find(self, include): ...
