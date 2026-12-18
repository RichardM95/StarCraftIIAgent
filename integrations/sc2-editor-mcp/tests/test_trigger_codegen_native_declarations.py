"""GUI native declarations must resolve to a matching engine signature."""
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.trigger_bindings import Bindings
from sc2_mcp.trigger_codegen import Generator


def validate(extra="", name="UnitFromId", parameter="int", result="unit"):
    doc = SimpleNamespace(path="mod/Triggers")
    key = ("Local", "FunctionDef", "00000001")
    fn = ET.fromstring(
        f"<Element><Identifier>{name}</Identifier><FlagNative/><FlagCall/>"
        f'<ReturnType><Type Value="{result}"/></ReturnType>'
        f'<Parameter Type="ParamDef" Id="00000002"/>{extra}</Element>'
    )
    param = ET.fromstring(
        f'<Element><ParameterType><Type Value="{parameter}"/></ParameterType></Element>'
    )
    bindings = object.__new__(Bindings)
    bindings.candidates = lambda k: (
        [{"return": "unit", "parameters": ["int"]}] if k == "UnitFromId" else []
    )
    gen = object.__new__(Generator)
    gen.bindings = bindings
    gen.resolve = lambda *_: (doc, ("Local", "ParamDef", "00000002"), param)
    gen.validate_native_declaration(doc, key, fn)


def test_local_native_signature():
    validate()


@pytest.mark.parametrize("changes", [
    {"name": "MissingNative"}, {"parameter": "string"}, {"result": "bool"},
    {"extra": "<FunctionCall/>"}, {"extra": "<ScriptCode>return null;</ScriptCode>"},
])
def test_invalid_native_declarations_fail_closed(changes):
    with pytest.raises(SC2Error):
        validate(**changes)
