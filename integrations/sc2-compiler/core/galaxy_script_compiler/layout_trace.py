"""Attach causes to *unmeasured* reductions only. No layout decisions here.

The LALR stack consumes each child once. Reuse its cause map when combining
siblings so long statement lists cost bounded space per distinct mechanism.
"""
from __future__ import annotations

from .lexer import TOK_NATIVE_FUNC, TOK_USER_FUNC

_OPS = ("*", "/", "%", "+", "-", "<", ">", "&", "^", "|", ">>", "<<",
        "<=", ">=", "==", "!=", "&&", "||")
_STORES = ("=", ">>=", "<<=", "+=", "-=", "*=", "/=", "%=", "&=", "^=", "|=")
_BRANCHES = {190: (-5, -3), 191: (-7, -5), 192: (-7, -5), 194: (-6, -4),
             197: (-9, -4), 199: (-10, -6)}


def cause(reason, operation, token, target=None):
    if token is None:
        return None
    row = dict(reason=reason, operation=operation, file=token.file,
               line=token.line, column=token.col, count=1)
    if target:
        row["target"] = target
    return {(reason, operation): row}


def collect(*nodes):
    merged = None
    for node in nodes:
        items = getattr(node, "blockers", None)
        if not items or items is merged:
            continue
        if not merged:
            merged = items
            continue
        for key, item in items.items():
            if key in merged:
                merged[key]["count"] += item["count"]
            else:
                merged[key] = item
    return merged


def expression(node, action, stack):
    if node.value_layout.encoded_bytes is not None:
        return
    detail = node.value_layout.reason
    if detail == "unknown_statement":
        detail = ""
    if action == 185:
        target = stack[-4]
        symbol = getattr(target, "sym", None)
        kind = getattr(symbol, "kind", None)
        reason = {TOK_USER_FUNC: "user_call", TOK_NATIVE_FUNC: "native_call"}.get(kind, "indirect_call")
        args = stack[-2] if isinstance(stack[-2], list) else ()
        node.blockers = collect(*args) or cause(
            detail or node.statement_layout.reason.removeprefix("unknown_statement") or reason, "call", node.first_token, getattr(symbol, "name", None))
    elif action in (216, 250):
        node.blockers = collect(stack[-4], stack[-2]) or cause(
            "address", "index" if action == 216 else "field", node.first_token)
    elif action in (218, 219, 220):
        node.blockers = collect(stack[-1]) or cause(
            detail or "unary", ("-", "!", "~")[action - 218], node.first_token)
    else:
        node.blockers = collect(stack[-3], stack[-1]) or cause(
            detail or "binary", _OPS[action - 231], node.first_token)


def statement(node, action, stack, shifted):
    layout = node.layout
    if layout.join and layout.join.prefix is not None:
        return  # The following reduction can still resolve this edge.
    reason = layout.reason if layout.reason != "unknown_statement" else ""
    if action in (139, 142, 157, 158, 159) and not node.blockers:
        node.blockers = cause(reason or "statement_boundary", "sequence", shifted)
    elif action == 162:
        node.blockers = collect(stack[-2]) or cause(
            reason or "call_statement", "discard", getattr(stack[-2], "first_token", None) or shifted)
    elif action in _BRANCHES:
        keyword, test = _BRANCHES[action]
        token, cond = stack[keyword], stack[test]
        if action in (191, 192) and cond.constant_condition() is not None:
            node.blockers = collect(stack[-3] if cond.constant_condition() else stack[-1])
            return
        if action == 199:
            body = stack[-1]
            live = cond is None or cond.loop_test() is not False
            step = stack[-4] if live and (body is None or body.flow.reaches_iteration_end) else None
            children = (stack[-8], body if live else None, step)
        elif action == 197:
            children = (stack[-7],)
        elif action in (191, 192):
            children = (stack[-3], stack[-1])
        else:
            children = (stack[-1],)
        test_issue = cond if reason in ("condition_encoding", "compound_condition") else None
        node.blockers = collect(test_issue, *children)
        if not node.blockers:
            node.blockers = cause(reason or "control_flow", token.text, token)
    elif action == 143:
        expr = stack[-2]
        node.blockers = collect(expr) or cause(
            reason or "local_store", "initialize", getattr(expr, "first_token", None) or shifted)
    elif 170 <= action <= 180:
        node.blockers = collect(stack[-3], stack[-1]) or cause(
            reason or "store", _STORES[action - 170], getattr(stack[-3], "first_token", None) or shifted)
    elif action == 181:
        node.blockers = collect(stack[-1]) or cause(
            reason or "return_value", "return", getattr(stack[-1], "first_token", None) or shifted)
    elif action in (167, 168):
        node.blockers = cause("loop_transfer", stack[-2].text, stack[-2])


def report(node, location, reason):
    items = getattr(node, "blockers", None)
    if items:
        return list(items.values())
    file, line, column = location
    return [dict(reason=reason or "unresolved_layout", operation="layout", file=file,
                 line=line, column=column, count=1)]
