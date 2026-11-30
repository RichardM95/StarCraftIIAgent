from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from sc2_mcp.trigger_codegen import Generator


@pytest.mark.parametrize(('identifier', 'func_id', 'param_id', 'return_type'), [
    ('ConvertStringToCatalogEntry', '2FCF6091', 'A19FD4B8', 'catalogentry'),
    ('ConvertStringToCatalogFieldName', '3CB80413', '23B136D0', 'catalogfieldname'),
    ('ConvertStringToCatalogFieldPath', 'AEA77E17', 'DA18B13D', 'catalogfieldpath'),
])
def test_native_catalog_string_operator_has_no_runtime_wrapper(identifier, func_id, param_id, return_type):
    function = ET.fromstring(f'''<Element>
        <Identifier>{identifier}</Identifier><FlagCall/><FlagOperator/>
        <ReturnType><Type Value="{return_type}"/>
            <TypeElement Type="ParamDef" Library="Ntve" Id="{param_id}"/>
        </ReturnType>
        <Parameter Type="ParamDef" Library="Ntve" Id="{param_id}"/>
    </Element>''')
    definition = ET.fromstring('<Element><Identifier>val</Identifier><ParameterType><Type Value="string"/></ParameterType></Element>')
    value = ET.fromstring(f'<Element><ParameterDef Type="ParamDef" Library="Ntve" Id="{param_id}"/></Element>')
    call = ET.fromstring(f'''<Element>
        <FunctionDef Type="FunctionDef" Library="Ntve" Id="{func_id}"/>
        <Parameter Type="Param" Id="A0000002"/>
    </Element>''')
    records = {
        ('Ntve', 'FunctionDef', func_id): function,
        ('Ntve', 'ParamDef', param_id): definition,
        ('', 'Param', 'A0000002'): value,
    }
    document = SimpleNamespace(path='NativeLib.TriggerLib', sha256='fixture', elements=records)

    def resolve(ref, _document, scope):
        key = (ref.get('Library', scope[0]), ref.get('Type'), ref.get('Id'))
        return document, key, records[key]

    generator = Generator.__new__(Generator)
    generator.resolve = resolve
    generator.expr = lambda *_: 'CatalogFieldValueGet(1, "Roach", "Name", 1)'
    generator.external_libraries = {'Ntve'}
    generator.target = SimpleNamespace()

    assert generator._call(document, ('', 'FunctionCall', 'A0000001'), call, False) == (
        'CatalogFieldValueGet(1, "Roach", "Name", 1)'
    )
