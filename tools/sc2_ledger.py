"""Read-only issue ledger shared by the router and lifecycle audit."""
from dataclasses import dataclass
import re

HEADING = re.compile(r"^###\s+(ISSUE-[A-Za-z0-9_-]+)\s*[:：]\s*(.*)$")
FIELD = re.compile(r"^- \*\*(.+?)[:：]\*\*[ \t]*(.*)$")


@dataclass
class Issue:
    key: str
    title: str
    line: int
    fields: dict[str, str]
    body: str

    def summary(self):
        return dict(id=self.key, title=self.title, line=self.line,
                    status=self.fields.get("Status"),
                    route=self.fields.get("Validation Route", "editor"),
                    scope=self.fields.get("Acceptance Scope", "")[:240])


def parse_issues(text):
    """Only headings outside code fences start records. Keep source line numbers."""
    issues = []
    current = None
    body = []
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                fence = None
            continue
        marker = re.match(r"^ {0,3}(\x60{3,}|~{3,})", line)
        if marker:
            fence = marker[1]
            continue
        if line.startswith("## Issue Template"):
            break
        if line.startswith(("## ", "### ")):
            if current:
                current.body = "\n".join(body)
            current, body = None, []
            match = HEADING.fullmatch(line)
            if match:
                current = Issue(match[1], match[2], number, {}, "")
                issues.append(current)
        if current:
            body.append(line)
            field = FIELD.match(line)
            if field:
                current.fields[field[1]] = field[2].strip()
    if current:
        current.body = "\n".join(body)
    return issues


def records(path, query=None, status=None, *, hints=False):
    issues = parse_issues(path.read_text(encoding="utf-8-sig"))
    return [dict(issue.summary(), **({
                "cause": issue.fields.get("Root Cause", "")[:160],
                "pending": issue.fields.get("Pending", "")[:140],
                "evidence": issue.fields.get("Runtime Validation",
                    issue.fields.get("Offline Validation", issue.fields.get("Validation", "")))[:160],
            } if hints else {})) for issue in reversed(issues)
            if (not query or query.casefold() in issue.body.casefold())
            and (not status or status == issue.fields.get("Status"))]
