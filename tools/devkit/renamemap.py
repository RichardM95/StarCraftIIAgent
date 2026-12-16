"""The rename map: **a TSV in the working directory**, not in-memory state.

Why a file: a rename spans many sessions and many dependencies. What was renamed,
to dodge whom, and how far it got must all be inspectable, auditable and re-runnable.
Losing it when a process exits means re-deriving the whole chain every time.

Why TSV and not SQLite: the table has to be `git diff`-able, human readable and
greppable, and `sc2cat` has no extra dependencies at all. SQLite can wait until the
scale actually needs indexes and joins (say the whole reference graph).

Columns: `old_id  new_id  table  dependency  status`
  dependency - which mod this rename dodges (an audit trail)
  status     - `done` / `todo`; `apply` only touches `todo`, `check` only checks `done`
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from devkit import DevkitError, rust_lines, write_utf8
from devkit.rename import walk
from sc2_i18n import tr

#: Default file name in the working directory.
MAP_FILE = 'sc2cat-rename-map.tsv'

_HEADER = ('# sc2cat 改名映射表 —— 一行一个 id。加新依赖 = 加行 + apply + check，不用重推链路。\n'
           '# dependency 列是审计线索（这处改名是为了躲谁）；status 列 done/todo 可批量重跑。\n'
           'old_id\tnew_id\ttable\tdependency\tstatus\n')


def _ident_char(ch):
    return (ch.isascii() and ch.isalnum()) or ch == '_'


def count_id(roots, ident):
    """How often an id appears across the trees (**on identifier boundaries**).

    Same boundary rule as `rename.rename`: a neighbouring `[A-Za-z0-9_]` means it is
    part of a longer id. That keeps `ResearchZeratulZealotBlinkHeal` from being
    counted as `ZeratulZealotBlinkHeal`.
    """
    size = len(ident)
    count = 0
    if size == 0:
        return 0
    for root in roots:
        for path in walk(root):
            try:
                raw = path.read_bytes()
            except OSError:
                continue
            try:
                text = raw.decode('utf-8')
            except UnicodeDecodeError:
                continue
            at = 0
            length = len(text)
            while at + size <= length:
                if text[at:at + size] == ident:
                    previous_ok = at == 0 or not _ident_char(text[at - 1])
                    next_ok = at + size >= length or not _ident_char(text[at + size])
                    if previous_ok and next_ok:
                        count += 1
                        at += size
                        continue
                at += 1
    return count


@dataclass
class Verdict:
    """The result of one conservation check."""

    old_id: str
    before: int
    after_old: int
    after_new: int

    def ok(self):
        """The rule: **not a single** old id left, and no fewer new ids than before.

        Conservation instead of "dangling reference": after a rename the old id is
        often **still defined by somebody else** (measured: `ZeratulZealotWhirlwind`
        is defined by StarCoop), so a dangling check reports nothing. The
        conservation rule **does not depend on a complete dependency closure**.
        """
        return self.after_old == 0 and self.after_new >= self.before


@dataclass
class Row:
    old_id: str
    new_id: str
    table: str = ''
    dependency: str = ''
    status: str = 'todo'


@dataclass
class Map:
    path: Path
    rows: list = field(default_factory=list)

    @classmethod
    def load(cls, path):
        """Read the map. A missing file yields an empty map (first use creates it)."""
        path = Path(path)
        rows = []
        if path.is_file():
            try:
                text = path.read_bytes().decode('utf-8')
            except (OSError, UnicodeDecodeError) as exc:
                raise DevkitError(tr('Cannot read {p0}', p0=path)) from exc
            for line in rust_lines(text):
                line = line.rstrip()
                if not line or line.startswith('#'):
                    continue
                fields = line.split('\t')
                if len(fields) < 2 or fields[0] == 'old_id':
                    continue
                rows.append(Row(old_id=fields[0], new_id=fields[1],
                                table=fields[2] if len(fields) > 2 else '',
                                dependency=fields[3] if len(fields) > 3 else '',
                                status=fields[4] if len(fields) > 4 else 'todo'))
        return cls(path=path, rows=rows)

    def save(self):
        out = [_HEADER]
        for row in self.rows:
            out.append('\t'.join((row.old_id, row.new_id, row.table, row.dependency,
                                  row.status)) + '\n')
        try:
            write_utf8(self.path, ''.join(out))
        except OSError as exc:
            raise DevkitError(tr('Cannot write {p0}', p0=self.path)) from exc

    def upsert(self, row):
        """Add a row (an existing `old_id` is updated); returns whether it was new."""
        for index, existing in enumerate(self.rows):
            if existing.old_id == row.old_id:
                self.rows[index] = row
                return False
        self.rows.append(row)
        return True

    def todo(self):
        """Rows still to rename (`apply`)."""
        return [row for row in self.rows if row.status != 'done']

    def done(self):
        """Rows already renamed (`check`)."""
        return [row for row in self.rows if row.status == 'done']


def check(mapping, baseline, current):
    """Run the conservation check for every `done` row. `baseline` is the tree before."""
    return [Verdict(old_id=row.old_id,
                    before=count_id(baseline, row.old_id),
                    after_old=count_id(current, row.old_id),
                    after_new=count_id(current, row.new_id))
            for row in mapping.done()]
