"""Startup identity of the checker modules and grammar, independent of paths."""
from hashlib import sha256
from pathlib import Path


def _source_id() -> str | None:
    directory = Path(__file__).parent
    digest = sha256()
    try:
        for path in [*sorted(directory.glob("*.py"), key=lambda p: p.name), directory / "tables.json"]:
            digest.update(path.name.encode("utf-8") + b"\0")
            digest.update(sha256(path.read_bytes()).digest())
    except OSError:
        return None
    return digest.hexdigest()


CHECKER_SHA256 = _source_id()
