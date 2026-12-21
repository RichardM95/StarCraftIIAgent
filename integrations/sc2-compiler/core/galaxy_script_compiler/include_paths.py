"""Build 98370 Galaxy include names and enabled SC2 archive views."""
from __future__ import annotations

import re

from .source_text import decode_source


def decode_include(raw: bytes, evidence: dict | None = None) -> str:
    """Optionally record the exact byte buffer decoded for this include."""
    text = decode_source(raw)
    if evidence is not None:
        evidence["sha256"] = text.raw_sha256
        evidence["utf8_valid"] = text.utf8_valid
    return text


def galaxy_path(request: str) -> str:
    """0x140A94EC0 uses SetExtension on the final segment before lookup and deduplication."""
    directory, sep, name = request.replace("\\", "/").rpartition("/")
    stem, dot, _ = name.rpartition(".")
    return directory + sep + (stem if dot else name) + ".galaxy"


def script_prefixes(locale: str | None = None) -> tuple[str, ...]:
    """High to low within one package. Special asset views require separate activation."""
    neutral = ("Base.SC2Data/", "Base.SC2Assets/", "")
    if not locale:
        return neutral
    if not re.fullmatch("[A-Za-z]{4}", locale) or locale.lower() in ("base", "team", "teen"):
        raise ValueError("Expected an SC2 include locale such as zhCN or enUS")
    code = locale[:2].lower() + locale[2:].upper()
    return (code + ".SC2Data/", code + ".SC2Assets/", *neutral)


def script_layers(names, prefixes: tuple[str, ...]) -> dict[str, list[str]]:
    """Index only active Galaxy views. Neither filesystem nor MPQ enumeration order breaks ties."""
    layers = {prefix.casefold(): {} for prefix in prefixes}
    for name in names:
        key = name.casefold()
        if not key.endswith(".galaxy"):
            continue
        first, sep, rest = key.partition("/")
        if sep and first.endswith((".sc2data", ".sc2assets")):
            prefix, key = first + "/", rest
        else:
            prefix = ""
        if prefix in layers:
            layers[prefix][key] = name
    index = {}
    for layer in layers.values():
        for key, name in layer.items():
            index.setdefault(key, []).append(name)
    return index
