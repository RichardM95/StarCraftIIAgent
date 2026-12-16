"""Locate unit references in `Triggers` (XML) and work out which trigger owns them.

Observed shape (one Param element):

    <Element Type="Param" Id="4A9B7C33">
        <ParameterDef Type="ParamDef" Library="Ntve" Id="00000691"/>
        <Value>Zergling</Value>
        <ValueType Type="gamelink"/>
        <ValueGameType Type="Unit"/>
    </Element>

Only the `<Value>` of a Param carrying `ValueGameType Type="Unit"` is a unit reference.

**The elements are a flat table**: a Param is not nested inside its FunctionCall,
the two reference each other by `Id`. So "which trigger owns this reference" needs a
graph walk: Trigger -> Action/FunctionCall -> Parameter(Param) -> Value.

The scan is hand written instead of using an XML tree because the **range** of the
value is what we need, and parsers only give line/column numbers.
"""
from __future__ import annotations

from dataclasses import dataclass

from devkit import rust_lines

OPEN = '<Element '
CLOSE = '</Element>'


@dataclass
class UnitValue:
    """One unit reference plus the range of the `<Value>` **content** in the source."""

    value: str
    #: First character after the `<Value>` open tag.
    start: int
    #: Last character before the `</Value>` tag, plus one.
    end: int
    line: int
    #: Element Id of the owning trigger.
    trigger_id: str | None = None
    #: Display name of the owning trigger (from TriggerStrings); None when unknown.
    trigger_name: str | None = None


@dataclass
class _Element:
    kind: str
    id: str
    start: int
    end: int


def trigger_names(strings):
    """Parse `Trigger/Name/<hex>=name` out of TriggerStrings.txt."""
    out = {}
    for line in rust_lines(strings):
        key, sep, value = line.partition('=')
        if not sep:
            continue
        if key.startswith('Trigger/Name/'):
            out[key[len('Trigger/Name/'):].strip().upper()] = value.strip()
    return out


def attr(tag, key):
    """Pull `key="..."` out of a tag's text."""
    pattern = f'{key}="'
    at = tag.find(pattern)
    if at < 0:
        return None
    at += len(pattern)
    end = tag.find('"', at)
    if end < 0:
        return None
    return tag[at:end]


def elements(xml):
    """Scan every Element. The table is flat: the first `</Element>` ends it."""
    out = []
    at = 0
    while True:
        start = xml.find(OPEN, at)
        if start < 0:
            break
        gt = xml.find('>', start)
        if gt < 0:
            break
        head = xml[start:gt]
        end = xml.find(CLOSE, gt)
        if end < 0:
            break
        out.append(_Element(kind=attr(head, 'Type') or '', id=attr(head, 'Id') or '',
                            start=start, end=end))
        at = end + len(CLOSE)
    return out


def refs_of(block, kind):
    """Every `Type="<kind>" Id="X"` reference inside one block."""
    pattern = f'Type="{kind}" Id="'
    out = []
    at = 0
    while True:
        found = block.find(pattern, at)
        if found < 0:
            break
        start = found + len(pattern)
        end = block.find('"', start)
        if end < 0:
            break
        out.append(block[start:end])
        at = end
    return out


def unit_values(xml):
    """Every `<Value>` of a `Unit` typed Param, without trigger display names."""
    return unit_values_named(xml, {})


def unit_values_named(xml, names):
    """Every `<Value>` of a `Unit` typed Param, tagged with its owning trigger."""
    found = elements(xml)

    # Param id -> the FunctionCall holding it (from the Parameter refs in that block)
    param_owner = {}
    # FunctionCall id -> its direct child FunctionCalls (used for transitive reachability)
    call_children = {}
    # Trigger id -> its direct FunctionCalls
    trigger_roots = []

    for element in found:
        block = xml[element.start:element.end]
        if element.kind == 'FunctionCall':
            for param in refs_of(block, 'Param'):
                param_owner[param] = element.id
            call_children[element.id] = refs_of(block, 'FunctionCall')
        elif element.kind == 'Trigger':
            for call in refs_of(block, 'FunctionCall'):
                trigger_roots.append((element.id, call))

    # FunctionCall id -> owning trigger (reachability from every trigger root)
    call_trigger = {}
    for trigger_id, root in trigger_roots:
        stack = [root]
        while stack:
            call = stack.pop()
            known = call in call_trigger
            call_trigger[call] = trigger_id
            if known:
                continue  # already owned: stop, this breaks cycles
            kids = call_children.get(call)
            if kids:
                stack.extend(kids)

    out = []
    for element in found:
        if element.kind != 'Param':
            continue
        block = xml[element.start:element.end]
        if 'ValueGameType' not in block:
            continue
        game_type_at = block.find('<ValueGameType')
        if game_type_at < 0:
            continue
        gt = block.find('>', game_type_at)
        if gt < 0:
            continue
        if attr(block[game_type_at:gt], 'Type') != 'Unit':
            continue
        value_at = block.find('<Value>')
        if value_at < 0:
            continue
        content = value_at + len('<Value>')
        value_end = block.find('</Value>', content)
        if value_end < 0:
            continue
        start = element.start + content
        owner = param_owner.get(element.id)
        trigger_id = call_trigger.get(owner) if owner is not None else None
        trigger_name = names.get(trigger_id) if trigger_id is not None else None
        out.append(UnitValue(value=block[content:value_end], start=start,
                             end=element.start + value_end,
                             line=xml.count('\n', 0, start) + 1,
                             trigger_id=trigger_id, trigger_name=trigger_name))
    return out
