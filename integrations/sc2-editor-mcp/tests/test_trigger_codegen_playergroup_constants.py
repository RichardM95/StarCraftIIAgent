from xml.etree import ElementTree as E

import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.trigger_codegen import Generator
from sc2_mcp.trigger_pipeline import target_for
from test_trigger_pipeline import gui_target


@pytest.mark.parametrize("factory", ["00000056", "00000192"])
def test_constant_group_uses_empty_group_factory_only(tmp_path, factory):
    root, mods = gui_target(tmp_path)
    libs = mods / "Core.SC2Mod/Base.SC2Data/TriggerLibs"
    native = E.parse(libs / "NativeLib.TriggerLib")
    native.getroot().append(E.fromstring("""
        <Element Type="FunctionDef" Id="00000056">
            <Identifier>PlayerGroupEmpty</Identifier><FlagNative/>
            <ReturnType><Type Value="playergroup"/></ReturnType>
        </Element>"""))
    if native.find('.//Element[@Type="FunctionDef"][@Id="00000192"]') is None:
        native.getroot().append(E.fromstring("""
            <Element Type="FunctionDef" Id="00000192">
                <Identifier>PlayerGroupAll</Identifier><FlagNative/>
                <ReturnType><Type Value="playergroup"/></ReturnType>
            </Element>"""))
    native.write(libs / "NativeLib.TriggerLib")
    with (libs / "natives.galaxy").open("a") as stream:
        stream.write("\nnative playergroup PlayerGroupEmpty();\n")
    tree = E.parse(root / "Triggers")
    group = tree.getroot()
    E.SubElement(group.find("Root"), "Item", Type="Variable", Id="11223344")
    group.extend(E.fromstring(f"""
        <Nodes>
          <Element Type="Variable" Id="11223344">
            <Identifier>fleet</Identifier>
            <VariableType><Type Value="playergroup"/><Constant/></VariableType>
            <Value Type="Param" Id="11223345"/>
          </Element>
          <Element Type="Param" Id="11223345">
            <FunctionCall Type="FunctionCall" Id="11223346"/>
          </Element>
          <Element Type="FunctionCall" Id="11223346">
            <FunctionDef Type="FunctionDef" Library="Ntve" Id="{factory}"/>
          </Element>
        </Nodes>"""))
    tree.write(root / "Triggers")
    generator = Generator(target_for(root, str(mods)))
    if factory != "00000056":
        with pytest.raises(SC2Error, match="unsupported constant value"):
            generator.generate()
        return
    source = generator.generate()["source"]
    assert "playergroup gv_fleet;" in source
    assert source.count("gv_fleet = PlayerGroupEmpty();") == 1
    assert not generator.global_constants
