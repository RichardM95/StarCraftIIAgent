"""B98370 initializes trigger locals before conditions and the runActions gate."""
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

from sc2_mcp.trigger_codegen import Generator
from sc2_mcp.trigger_pipeline import target_for
from test_trigger_pipeline import gui_target, check_files


def test_event_local_initializers_precede_condition_and_action_guards(tmp_path):
    root,mods=gui_target(tmp_path)
    lib=mods/'Core.SC2Mod/Base.SC2Data/TriggerLibs'
    custom_script=ET.parse(lib/'NativeLib.TriggerLib').find("Element[@Type='FunctionDef'][@Id='00000123']")
    shutil.copyfile(Path(__file__).parent/'fixtures/trigger-pipeline/matrix-native.TriggerLib',lib/'NativeLib.TriggerLib')
    native=ET.parse(lib/'NativeLib.TriggerLib')
    native.getroot().append(custom_script)
    native.getroot().append(ET.fromstring('<Element Type="FunctionDef" Id="FA100001"><Identifier>NextValue</Identifier><FlagNative/><FlagCall/><ReturnType><Type Value="int"/></ReturnType></Element>'))
    native.write(lib/'NativeLib.TriggerLib',encoding='utf-8')
    with (lib/'natives.galaxy').open('a') as f:f.write('\nnative int NextValue();\n')
    tree=ET.parse(root/'Triggers');trigger=tree.find("Element[@Type='Trigger']")
    trigger.extend(ET.fromstring('<X><Variable Type="Variable" Id="FA100010"/><Variable Type="Variable" Id="FA100011"/><Condition Type="FunctionCall" Id="FA100020"/></X>'))
    tree.getroot().extend(ET.fromstring('''<X>
      <Element Type="Variable" Id="FA100010"><Identifier>first</Identifier><VariableType><Type Value="int"/></VariableType><Value Type="Param" Id="FA100012"/></Element>
      <Element Type="Variable" Id="FA100011"><Identifier>second</Identifier><VariableType><Type Value="int"/></VariableType><Value Type="Param" Id="FA100013"/></Element>
      <Element Type="Param" Id="FA100012"><FunctionCall Type="FunctionCall" Id="FA100014"/></Element>
      <Element Type="Param" Id="FA100013"><Variable Type="Variable" Id="FA100010"/></Element>
      <Element Type="FunctionCall" Id="FA100014"><FunctionDef Type="FunctionDef" Library="Ntve" Id="FA100001"/></Element>
      <Element Type="FunctionCall" Id="FA100020"><FunctionDef Type="FunctionDef" Library="Ntve" Id="C439C375"/><Parameter Type="Param" Id="FA100021"/><Parameter Type="Param" Id="FA100022"/><Parameter Type="Param" Id="FA100023"/></Element>
      <Element Type="Param" Id="FA100021"><ParameterDef Type="ParamDef" Library="Ntve" Id="ABB380C4"/><Variable Type="Variable" Id="FA100011"/></Element>
      <Element Type="Param" Id="FA100022"><ParameterDef Type="ParamDef" Library="Ntve" Id="51567265"/><Preset Type="PresetValue" Library="Ntve" Id="1E7A4625"/></Element>
      <Element Type="Param" Id="FA100023"><ParameterDef Type="ParamDef" Library="Ntve" Id="4A15EC5F"/><Value>7</Value><ValueType Type="int"/></Element>
    </X>'''))
    tree.find("Element[@Id='10000003']/ScriptCode").text='lv_second = 9;'
    tree.write(root/'Triggers',encoding='utf-8')
    target=target_for(root,str(mods))
    from sc2_triggers import check
    assert not check(target)['errors'],check(target)['errors']
    generated=Generator(target).generate()['source']
    start=generated.index('bool gt_Start_Func(bool testConds, bool runActions) {')
    body=generated[start:generated.index('return true;\n}',start)+len('return true;\n}')]
    order=['int lv_first;','int lv_second;','lv_first = NextValue();','lv_second = lv_first;',
           'if (testConds','if (!runActions)','lv_second = 9;']
    positions=[body.index(s) for s in order]
    assert positions==sorted(positions),body
    assert body.count('NextValue()')==1
    source='native trigger TriggerCreate(string name);\nnative void TriggerAddEventMapInit(trigger t);\nnative int NextValue();\n'+generated
    assert check_files({'test.galaxy':source},'test.galaxy')['status']=='static validation passed'
