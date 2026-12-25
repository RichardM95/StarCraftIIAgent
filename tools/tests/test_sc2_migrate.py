"""Isolated migration fixtures; never reads or writes a real SC2 project.

Cases adapted from SC2EditorTool (c) 2026 RichardM, MIT; see
tools/vendor/sc2editortool/LICENSE.
"""
import copy
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sc2_test_process import run as run_test_process
from sc2_migrate import Context, analyze, model_asset_paths, closure, mapped_id, official_english_voice_reference
from sc2_migrate import shared_ui_templates
from sc2_migrate_catalog import Catalog, encode_node, flatten, digest
from sc2_migrate_links import links
from sc2_migrate_package import (export_package, preview_import, apply_import,
                                read_package, rewrite_node, rewrite_text, runtime_catalog_shape,
                                validate_target_semantics)
from sc2_archive import scan


def component(root,name,xml=''):
    path=root/(name+'.SC2Mod')
    data=path/'Base.SC2Data/GameData';data.mkdir(parents=True)
    (data/'UnitData.xml').write_text('<Catalog>'+xml+'</Catalog>',encoding='utf-8')
    (path/'DocumentInfo').write_text('<DocInfo><Dependencies/></DocInfo>',encoding='utf-8')
    (path/'ComponentList.SC2Components').write_text('<Components><DataComponent Type="info">DocumentInfo</DataComponent><DataComponent Type="gada">GameData</DataComponent></Components>',encoding='utf-8')
    return path


def context(path,official=None,partial=False):
    paths=[*( [official] if official else []),path]
    nodes={str(p).casefold():{'path':str(p),'name':p.name,'origin':'local','official':p==official} for p in paths}
    graph={'nodes':nodes,'traversal_order':list(nodes),'edges':[], 'errors':[], 'missing':[]}
    if partial:
        graph['edges']=[{'kind':'external','raw':'file:Campaigns/Missing.SC2Campaign'}]
    return Context(path,graph=graph)


def catalog(xml):
    return Catalog([{'id':'fixture','name':'Fixture','fingerprint':'fixture'}],
                   [{'source_id':'fixture','path':'UnitData.xml','nodes':[encode_node(ET.fromstring('<Catalog>'+xml+'</Catalog>'))]}])


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='sc2-migrate-test-')
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.official=component(self.root,'Official','<CUnit id="Marine"><LifeMax value="45"/></CUnit>')
        self.source=component(self.root,'Source','''
          <CUnit id="Marine"><LifeMax value="100"/></CUnit>
          <CUnit id="Demo" parent="Marine"><Name value="Unit/Name/Demo"/>
            <AbilArray Link="Cast"/><WeaponArray Link="Gun"/></CUnit>
          <CAbilEffectTarget id="Cast"><Effect value="Hit"/><CmdButtonArray index="Execute" DefaultButtonFace="Cast"/></CAbilEffectTarget>
          <CButton id="Cast"><Tooltip value="Button/Tooltip/Cast"/></CButton>
          <CWeaponLegacy id="Gun"><Effect value="Hit"/></CWeaponLegacy>
          <CEffectDamage id="Hit"><Amount value="10"/></CEffectDamage>
          <CActorUnit id="DemoActor" unitName="Demo"><Model value="Body"/></CActorUnit>
          <CActorAction id="AttackActor" effectAttack="Hit"/>
          <CModel id="Body"><Model value="Assets/Models/Demo.m3"/></CModel>
          <CUnit id="Projectile"><FlagArray index="Missile" value="1"/></CUnit>
          <CUnit id="Uncertain"/>
        ''')
        for locale in ('zhCN','enUS'):
            text=self.source/(locale+'.SC2Data/LocalizedData');text.mkdir(parents=True)
            (text/'GameStrings.txt').write_text('Unit/Name/Demo=Demo '+locale+'\nButton/Tooltip/Cast=<s ref="Button/Hint/Cast"/>\nButton/Hint/Cast=Hint\n',encoding='utf-8-sig')
            (text/'ObjectStrings.txt').write_text('Unit/Name/Demo=Editor\n',encoding='utf-8')
        model=self.source/'Base.SC2Assets/Assets/Models/Demo.m3';model.parent.mkdir(parents=True)
        string=b'Assets/Textures/Demo.dds\0'
        model.write_bytes(b'43DM'+struct.pack('<II',12+len(string),1)+string+struct.pack('<4sIII',b'RAHC',12,len(string),0))
        texture=self.source/'Base.SC2Assets/Assets/Textures/Demo.dds';texture.parent.mkdir(parents=True)
        texture.write_bytes(b'DDS fixture')
        self.target=component(self.root,'Target')

    def plan(self,selection=None,partial=False,source=None,**options):
        source=source or self.source
        contexts=[context(source,self.official,partial),context(self.target,self.official)]
        return analyze([source],self.target,prefix='Target_',selection=selection,contexts=contexts,**options)

    def test_preserve_ids_renames_only_collisions_and_rewrites_shared_references(self):
        source_xml=self.source/'Base.SC2Data/GameData/UnitData.xml'
        source_xml.write_text(source_xml.read_text(encoding='utf-8').replace(
            '</Catalog>','<CUnit id="Second"><AbilArray Link="Cast"/></CUnit></Catalog>'),encoding='utf-8')
        (self.target/'Base.SC2Data/GameData/UnitData.xml').write_text('''<Catalog>
          <CEffectDamage id="Hit"><Amount value="20"/></CEffectDamage>
          <CEffectDamage id="Dread_Hit"><Amount value="30"/></CEffectDamage>
          <CWeaponLegacy id="Gun"><Effect value="Hit"/></CWeaponLegacy>
        </Catalog>''',encoding='utf-8')
        for locale in ('enUS','zhCN'):
            relative=Path(locale+'.SC2Data/LocalizedData/GameStrings.txt')
            source_text=self.source/relative
            source_text.write_text(source_text.read_text(encoding='utf-8-sig').replace(
                'Button/Hint/Cast=Hint','Button/Hint/Cast=<d ref="Effect,Hit,Amount"/>'),encoding='utf-8')
            target_text=self.target/relative
            target_text.parent.mkdir(parents=True)
            target_text.write_text('Button/Hint/Cast=Target hint\n',encoding='utf-8')
        selection={'only':True,'units':{'Demo':self.source.name,'Second':self.source.name}}
        plan=self.plan(selection,id_policy='preserve-unless-conflict')
        self.assertEqual({r['id'] for r in plan['candidates']},{'Demo','Second'})
        self.assertTrue(all(r['chain']['executable'] for r in plan['candidates']))
        package=self.root/'preserved-package'
        manifest=export_package(plan,package)
        mapping=manifest['id_mapping'][str(self.source.resolve())]
        for key in ('Unit:Demo','Unit:Second','Abil:Cast','Button:Cast','Actor:AttackActor'):
            self.assertEqual(mapping[key],key.split(':',1)[1])
        self.assertEqual(mapping['Effect:Hit'],'Dread_Hit_2')
        self.assertEqual(mapping['Weapon:Gun'],'Dread_Gun')
        actor=ET.parse(package/'Base.SC2Data/GameData/ActorData.xml')
        self.assertEqual(actor.find(".//*[@id='AttackActor']").get('effectAttack'),'Dread_Hit_2')
        preview=preview_import(package)
        self.assertEqual(preview['conflicts'],[])
        apply_import(preview,apply=True)
        result=ET.parse(self.target/'Base.SC2Data/GameData/EffectData.xml')
        self.assertEqual(result.find(".//*[@id='Dread_Hit_2']/Amount").get('value'),'10')
        for locale in ('enUS','zhCN'):
            result=(self.target/(locale+'.SC2Data/LocalizedData/GameStrings.txt')).read_text(encoding='utf-8-sig')
            self.assertIn('Button/Hint/Cast=Target hint',result)
            self.assertIn('Unit/Name/Demo=Demo '+locale,result)
            self.assertIn('<d ref="Effect,Dread_Hit_2,Amount"/>',result)

    def test_preserve_ids_reuses_equivalent_primary_object(self):
        source=component(self.root,'ReuseSource','''
          <CUnit id="Root"><AbilArray Link="Cast"/></CUnit>
          <CAbilEffectTarget id="Cast"><Effect value="Hit"/></CAbilEffectTarget>
          <CEffectDamage id="Hit"><Amount value="10"/></CEffectDamage>''')
        (self.target/'Base.SC2Data/GameData/UnitData.xml').write_text(
            '<Catalog><CEffectDamage id="Hit"><Amount value="10"/></CEffectDamage></Catalog>',encoding='utf-8')
        plan=self.plan({'units':{'Root':source.name}},source=source,id_policy='preserve-unless-conflict')
        chain=plan['candidates'][0]['chain']
        self.assertEqual(chain['objects']['Effect:Hit'],{'action':'reuse','id':'Hit','tag':'CEffectDamage'})

    def test_preserve_ids_uses_explicit_anchor_for_text_only_collision(self):
        strings=self.target/'enUS.SC2Data/LocalizedData'
        strings.mkdir(parents=True)
        (strings/'GameStrings.txt').write_text('Button/Tooltip/Cast=Target text\n',encoding='utf-8')
        plan=self.plan(id_policy='preserve-unless-conflict')
        manifest=export_package(plan,self.root/'text-package')
        sid=str(self.source.resolve())
        self.assertEqual(manifest['id_mapping'][sid]['Button:Cast'],'Cast')
        key=manifest['text_mapping'][sid]['Button/Tooltip/Cast']
        self.assertNotEqual(key,'Button/Tooltip/Cast')
        parsed=ET.parse(self.root/'text-package/Base.SC2Data/GameData/ButtonData.xml')
        self.assertEqual(parsed.find(".//*[@id='Cast']/Tooltip").get('value'),key)

    def test_preserve_ids_checks_catalog_family_and_reverse_actor_binding(self):
        source=component(self.root,'ActorSource','''
          <CUnit id="Root"/>
          <CActorUnit id="RootActor" unitName="Root"/>
          <CUnit id="Other"/>''')
        (self.target/'Base.SC2Data/GameData/UnitData.xml').write_text(
            '<Catalog><CUnit id="Root"/><CModel id="Other"/></Catalog>',encoding='utf-8')
        selection={'only':True,'units':{'Root':source.name,'Other':source.name}}
        plan=self.plan(selection,source=source,id_policy='preserve-unless-conflict')
        manifest=export_package(plan,self.root/'actors-package')
        mapping=manifest['id_mapping'][str(source.resolve())]
        self.assertEqual(mapping['Unit:Other'],'Other')
        self.assertEqual(mapping['Unit:Root'],'Dread_Root')
        self.assertEqual(mapping['Actor:RootActor'],'RootActor')
        actors=ET.parse(self.root/'actors-package/Base.SC2Data/GameData/ActorData.xml')
        self.assertEqual(actors.find(".//*[@id='RootActor']").get('unitName'),'Dread_Root')

    def test_preserve_ids_requires_verified_assets_for_reuse(self):
        model_xml='<CModel id="Body"><Model value="Assets\\Models\\Demo.m3"/></CModel>'
        source_xml=self.source/'Base.SC2Data/GameData/UnitData.xml'
        source_xml.write_text(source_xml.read_text(encoding='utf-8').replace(
            '<CModel id="Body"><Model value="Assets/Models/Demo.m3"/></CModel>',model_xml),encoding='utf-8')
        (self.target/'Base.SC2Data/GameData/UnitData.xml').write_text(
            '<Catalog>'+model_xml+'</Catalog>',encoding='utf-8')
        texture=Path('Base.SC2Assets/Assets/Textures/Demo.dds')
        (self.target/texture).parent.mkdir(parents=True)
        (self.target/texture).write_bytes((self.source/texture).read_bytes())
        plan=self.plan(id_policy='preserve-unless-conflict')
        demo=next(r for r in plan['candidates'] if r['id']=='Demo')['chain']
        self.assertEqual(demo['objects']['Model:Body']['id'],'Dread_Body')
        self.assertEqual(demo['objects']['Model:Body']['action'],'copy')

    def test_official_lowercase_locale_is_read_and_normalized(self):
        strings=self.official/'zhcn.sc2data/localizeddata'
        strings.mkdir(parents=True)
        (strings/'gamestrings.txt').write_text('Unit/Category/TerranUnits=人类\n',encoding='utf-8')
        texts=context(self.source,self.official).texts
        self.assertEqual(texts[('zhCN','GameStrings.txt','Unit/Category/TerranUnits')]['value'],'人类')

    def test_windows_localized_sound_paths_keep_separate_asset_locales(self):
        source=component(self.root,'LocalizedVoice',r'''
          <CUnit id="Root"/><CActorUnit id="View" unitName="Root"><SoundArray index="Birth" value="Voice"/></CActorUnit>
          <CSound id="Voice"><AssetArray File="LocalizedData\Sounds\Voice.wav"/></CSound>''')
        for locale in ('enUS','zhCN'):
            text=source/f'{locale}.SC2Data/LocalizedData/GameStrings.txt'
            text.parent.mkdir(parents=True)
            text.write_text('Unit/Name/Root=Root\n',encoding='utf-8')
            voice=source/f'{locale}.SC2Assets/LocalizedData/Sounds/Voice.wav'
            voice.parent.mkdir(parents=True)
            voice.write_bytes(locale.encode('ascii'))
        select={'only':True,'units':{'Root':source.name}}
        chain=self.plan(select,source=source,id_policy='preserve-unless-conflict')['candidates'][0]['chain']
        voices=[r for r in chain['resources'].values() if r['path'].endswith('Voice.wav')]
        self.assertEqual({r['locale'] for r in voices},{'enUS','zhCN'})
        self.assertEqual({r['action'] for r in voices},{'copy'})
        self.assertEqual(len({r['sha256'] for r in voices}),2)

    def test_retaining_official_english_voice_requires_identical_official_companion(self):
        voice='LocalizedData/Sounds/Voice.wav'
        english='mods/liberty.sc2mod/enUS.SC2Assets/'+voice
        chinese=english.replace('/enUS.','/zhCN.')
        source=Mock()
        target=Mock()
        source.read.return_value={'sha256':'same','evidence':{'casc_path':chinese}}
        target.read.return_value=copy.deepcopy(source.read.return_value)
        row=official_english_voice_reference(voice,english,source,target)
        self.assertEqual(row['action'],'reuse')
        self.assertEqual(row['evidence']['casc_path'],english)
        self.assertNotIn('sha256',row)
        target.read.assert_called_once_with(voice,'zhCN')
        target.read.return_value={'sha256':'same','evidence':{'path':'local-voice.wav'}}
        self.assertIsNone(official_english_voice_reference(voice,english,source,target))
        target.read.return_value={'sha256':'different','evidence':{'casc_path':chinese}}
        self.assertIsNone(official_english_voice_reference(voice,english,source,target))

    def test_sound_template_path_with_concrete_slots_is_not_a_filename(self):
        row=ET.fromstring(r'''<CSound id="Voice">
          <AssetArrayTemplate><File value="LocalizedData\Sounds\^TemplateParam2^.ogg"/></AssetArrayTemplate>
          <AssetArray File="LocalizedData\Sounds\Resolved.ogg"/>
        </CSound>''')
        edges,_=links(encode_node(row),'Sound','Voice')
        self.assertEqual({e['target'] for e in edges},{r'asset:LocalizedData\Sounds\Resolved.ogg'})
        row.remove(row.find('AssetArray'))
        edges,_=links(encode_node(row),'Sound','Voice')
        self.assertTrue(any('^TemplateParam2^' in e['target'] for e in edges))

    def test_model_variation_count_tracks_numbered_files(self):
        model=ET.fromstring(r'''<CModel id="Death"><VariationCount value="3" />
          <Model value="Assets\Death.m3"/>
        </CModel>''')
        edges,_=links(encode_node(model),'Model','Death')
        self.assertEqual({r['target'] for r in edges},{
            r'asset:Assets\Death_00.m3', r'asset:Assets\Death_01.m3', r'asset:Assets\Death_02.m3',
        })

    def test_actor_typed_observations_and_site_operations_keep_exact_arguments(self):
        actor=encode_node(ET.fromstring('''<CActorUnit id="View">
          <On Terms="UnitDeathCustomize; KilledByEffect {Hit OtherHit}" Send="Create DeathModel"/>
          <On Terms="ActorCreation" Send="HostSiteOpsSet ::Host {SOpFollow SOpRotate} 0 1"/>
        </CActorUnit>'''))
        edges,_=links(actor,'Actor','View')
        self.assertEqual({r['target'] for r in edges if r['role']=='actor_identity_condition'},
                         {'Effect:Hit','Effect:OtherHit'})
        self.assertTrue(all(r['optional_condition'] for r in edges if r['role']=='actor_identity_condition'))
        renamed=rewrite_node(actor,('Actor','View'),{
            'Actor:View':'View','Actor:SOpRotate':'Dread_SOpRotate','Effect:Hit':'Dread_Hit',
        },{})
        self.assertEqual(renamed['children'][0]['attributes']['Terms'],
                         'UnitDeathCustomize; KilledByEffect {Dread_Hit OtherHit}')
        self.assertEqual(renamed['children'][1]['attributes']['Send'],
                         'HostSiteOpsSet ::Host {SOpFollow Dread_SOpRotate} 0 1')

    def test_core_actor_scope_reference_tracks_the_imported_actor_id(self):
        actor=encode_node(ET.fromstring('''<CActorModel id="Death">
          <On Terms="ActorCreation" Target="ModelPretargetGround" Send="Destroy"/>
          <On Terms="ActorCreation; !ScopeContains FlyerHelperSplat" Send="Create FlyerHelperSplat"/>
        </CActorModel>'''))
        rows,_=links(actor,'Actor','Death')
        self.assertTrue(any(r['target']=='Actor:ModelPretargetGround' for r in rows))
        renamed=rewrite_node(actor,('Actor','Death'),{
            'Actor:Death':'Death','Actor:ModelPretargetGround':'Dread_ModelPretargetGround',
            'Actor:FlyerHelperSplat':'Dread_FlyerHelperSplat',
        },{})
        self.assertEqual(renamed['children'][0]['attributes']['Target'],'Dread_ModelPretargetGround')
        self.assertEqual(renamed['children'][1]['attributes']['Terms'],
                         'ActorCreation; !ScopeContains Dread_FlyerHelperSplat')

    def test_catalog_renames_preserve_same_spelling_in_other_namespaces(self):
        unit=encode_node(ET.fromstring('''<CUnit id="Root">
          <DeathRevealType value="Snapshot"/>
        </CUnit>'''))
        rewritten=rewrite_node(unit,('Unit','Root'),{'Unit:Root':'Root','Actor:Snapshot':'Dread_Snapshot'}, {})
        self.assertEqual(flatten(rewritten)['DeathRevealType'],'Snapshot')
        actor=encode_node(ET.fromstring('<CActorSound id="Cue"><Sound value="Cue"/></CActorSound>'))
        rewritten=rewrite_node(actor,('Actor','Cue'),{'Actor:Cue':'Dread_Cue'}, {})
        self.assertEqual(flatten(rewritten)['Sound'],'Cue')
        self.assertEqual(rewritten['attributes']['id'],'Dread_Cue')
        unknown=encode_node(ET.fromstring('<CUnit id="Root"><Unknown value="Cue"/></CUnit>'))
        with self.assertRaisesRegex(ValueError,'Unclassified reference'):
            rewrite_node(unknown,('Unit','Root'),{'Unit:Root':'Root','Actor:Cue':'Dread_Cue'}, {})

    def test_native_actor_term_macro_expands_inside_a_clause_list(self):
        c=catalog('''<const id="$AllowShadow" type="CActorTerms"
                      value="CompareField ::Main UnitFlags[ShowBlobShadow] Eq 1"/>
          <CActorModel id="Shadow"><On Terms="ActorCreation; $AllowShadow" Send="Create"/></CActorModel>''')
        actor=c.effective('Actor','Shadow')
        self.assertEqual(actor['children'][0]['attributes']['Terms'],
                         'ActorCreation; CompareField ::Main UnitFlags[ShowBlobShadow] Eq 1')

    def test_catalog_post_export_shape_ignores_field_order_but_keeps_event_order(self):
        def shape(content):
            return runtime_catalog_shape(encode_node(ET.fromstring('<CActorUnit>'+content+'</CActorUnit>')))
        birth='<On Terms="ActorCreation" Send="Create"/>'
        death='<On Terms="ActorDestruction" Send="Destroy"/>'
        model='<Model value="UnitLook"/>'
        self.assertEqual(shape(birth+model+death),shape(model+birth+death))
        self.assertNotEqual(shape(birth+model+death),shape(model+death+birth))
        implicit='<Macros value="DeathMacro"/><Macros index="1" value="AnimMacro"/>'
        explicit=implicit.replace('<Macros value','<Macros index="0" value')
        self.assertEqual(shape(implicit),shape(explicit))
        self.assertNotEqual(shape(implicit),shape(explicit.replace('index="0"','index="3"')))

    def test_shared_empty_core_button_defaults_preserve_explicit_localization_errors(self):
        (self.official/'Base.SC2Data/GameData/UnitData.xml').write_text('''<Catalog>
          <CButton default="1"><Tooltip value="Button/Tooltip/##id##"/></CButton>
        </Catalog>''',encoding='utf-8')
        source=component(self.root,'TextCases','''<CUnit id="Root" Name="Unit/Name/Root">
          <CardLayouts><LayoutButtons Face="Implicit"/><LayoutButtons Face="Explicit"/></CardLayouts>
        </CUnit><CButton id="Implicit"/><CButton id="Explicit"><Tooltip value="Button/Tooltip/Unwritten"/></CButton>''')
        strings=source/'zhCN.SC2Data/LocalizedData/GameStrings.txt'
        strings.parent.mkdir(parents=True)
        strings.write_text('Unit/Name/Root=<s val="@@@SimpleCommandRow">Root</s>\n',encoding='utf-8')
        cfg={'only':True,'units':{'Root':source.name}}
        chain=self.plan(cfg,source=source,id_policy='preserve-unless-conflict')['candidates'][0]['chain']
        self.assertEqual({i['key'] for i in chain['issues'] if i['code']=='missing_text'},
                         {'Button/Tooltip/Unwritten'})

    def test_actor_condition_can_bind_to_the_ability_imported_in_its_own_chain(self):
        source=component(self.root,'ActorOwnCondition','''
          <CUnit id="Root"><AbilArray Link="RootCast"/></CUnit>
          <CAbilEffectInstant id="RootCast"/>
          <CActorUnit id="View" unitName="Root">
            <On Terms="Abil.RootCast.SourceCastStart" Send="AnimPlay Spell Spell"/>
          </CActorUnit>''')
        chain=self.plan({'only':True,'units':{'Root':source.name}},source=source,
                        id_policy='preserve-unless-conflict')['candidates'][0]['chain']
        self.assertIn('Abil:RootCast',chain['objects'])
        self.assertFalse(any(i['code']=='optional_condition_unresolved' for i in chain['issues']))

    def test_transport_event_observes_target_transport_identity(self):
        source=component(self.root,'TransportObserver','''
          <CUnit id="Root"/><CAbilTransport id="CarrierCargo"><CargoSize value="4"/></CAbilTransport>
          <CActorUnit id="View" unitName="Root">
            <On Terms="AbilTransport.CarrierCargo.CargoUnload" Send="AnimPlay Stand Stand"/>
          </CActorUnit>''')
        (self.target/'Base.SC2Data/GameData/UnitData.xml').write_text('''<Catalog>
          <CAbilTransport id="CarrierCargo"><CargoSize value="8"/></CAbilTransport>
        </Catalog>''',encoding='utf-8')
        chain=self.plan({'only':True,'units':{'Root':source.name}},source=source,
                        id_policy='preserve-unless-conflict')['candidates'][0]['chain']
        self.assertNotIn('Abil:CarrierCargo',chain['objects'])
        self.assertTrue(any(r['target']=='Abil:CarrierCargo' and r['role']=='target_predicate_identity'
                            for r in chain['edges']))

    def test_unit_identity_can_bind_to_a_selected_sibling_from_the_same_source(self):
        source=component(self.root,'ActorSibling','''
          <CUnit id="Root"/><CUnit id="Sibling"/>
          <CActorUnit id="View" unitName="Root">
            <On Terms="UnitBirth.Sibling" Send="AnimPlay Stand Stand"/>
          </CActorUnit>''')
        selection={'only':True,'units':{'Root':source.name}}
        chain=self.plan(selection,source=source,id_policy='preserve-unless-conflict')['candidates'][0]['chain']
        self.assertTrue(any(i['code']=='referenced_unit_requires_selection' for i in chain['issues']))
        selection['units']['Sibling']=source.name
        plan=self.plan(selection,source=source,id_policy='preserve-unless-conflict')
        chain=next(c['chain'] for c in plan['candidates'] if c['id']=='Root')
        self.assertFalse(any(i['code']=='referenced_unit_requires_selection' for i in chain['issues']))

    def test_reviewed_ui_frame_requires_registered_layout_in_a_shared_official_component(self):
        index=b'<Desc><Include path="UI/Layout/Custom/UnitStatus.SC2Layout"/></Desc>'
        layout=b'<Desc><Frame name="EnergyTemplate" type="UnitStatusFrame"/></Desc>'
        stem='campaigns/void.sc2campaign/Base.SC2Data/UI/Layout/'
        review={'frame':'UnitStatus/EnergyTemplate','index':stem+'DescIndex.SC2Layout',
                'layout':stem+'Custom/UnitStatus.SC2Layout','index_sha256':digest(index),
                'layout_sha256':digest(layout)}
        src=Mock(official_sources={'void'},sources=[{'id':'void','name':'void.sc2campaign'}])
        tgt=Mock(official_sources={'void'})
        casc=Mock()
        casc.read.side_effect={review['index']:index,review['layout']:layout}.get
        self.assertEqual(shared_ui_templates([review],src,tgt,casc),{review['frame']:review})
        incorrect={**review,'frame':'UnitStatus/Unknown'}
        self.assertEqual(shared_ui_templates([incorrect],src,tgt,casc),{})
        self.assertEqual(shared_ui_templates([review],src,Mock(official_sources=set()),casc),{})

    def test_declared_empty_low_quality_model_token_resolves_as_empty(self):
        parser=ET.XMLParser(target=ET.TreeBuilder(insert_pis=True))
        root=ET.fromstring('''<Catalog><CModel id="LowTemplate" default="1">
            <?token id="low" type="CModelLink" ?>
            <LowQualityModel value="##low##"/>
          </CModel><CModel id="Empty" parent="LowTemplate"/>
          <CModel id="Named" parent="LowTemplate" low="ActualLow"/>
        </Catalog>''',parser=parser)
        c=Catalog([{'id':'fixture','name':'Fixture','fingerprint':'fixture'}],
                  [{'source_id':'fixture','path':'ModelData.xml','nodes':[encode_node(root)]}])
        self.assertEqual(flatten(c.effective('Model','Empty'))['LowQualityModel'],'')
        self.assertEqual(flatten(c.effective('Model','Named'))['LowQualityModel'],'ActualLow')
        self.assertFalse(any(i['code']=='unresolved_token' for i in c.diagnostics))

    def test_localization_conflicts_only_block_chains_using_the_key(self):
        strings=self.official/'zhcn.sc2data/localizeddata'
        strings.mkdir(parents=True)
        file=strings/'objectstrings.txt'
        file.write_text('Actor/Name/Unrelated=One\nActor/Name/Unrelated=Two\n',encoding='utf-8')
        demo=lambda:next(r for r in self.plan()['candidates'] if r['id']=='Demo')['chain']
        self.assertTrue(demo()['executable'])
        file.write_text('Button/Tooltip/Cast=One\nButton/Tooltip/Cast=Two\n',encoding='utf-8')
        chain=demo()
        self.assertFalse(chain['executable'])
        self.assertIn('ambiguous_text_value',{issue['code'] for issue in chain['issues']})

    def test_shared_asset_users_are_not_reverse_actor_dependencies(self):
        source=component(self.root,'SharedModelSource','''
          <CUnit id="Root"/>
          <CActorUnit id="RootActor" unitName="Root"><Model value="SharedModel"/></CActorUnit>
          <CActorAction id="OtherActor"><ImpactMap Model="SharedModel"/></CActorAction>
          <CModel id="SharedModel"/>''')
        plan=self.plan({'only':True,'units':{'Root':source.name}},source=source)
        chain=plan['candidates'][0]['chain']
        self.assertIn('Actor:RootActor',chain['objects'])
        self.assertIn('Model:SharedModel',chain['objects'])
        self.assertNotIn('Actor:OtherActor',chain['objects'])

    def test_named_default_templates_do_not_make_type_default_order_ambiguous(self):
        data=self.source/'Base.SC2Data/GameData'
        (data/'TemplateA.xml').write_text(
            '<Catalog><CUnit id="CasterTemplate" default="1"><LifeMax value="21"/></CUnit></Catalog>',encoding='utf-8')
        (data/'TemplateB.xml').write_text(
            '<Catalog><CUnit id="CritterTemplate" default="1"><LifeMax value="3"/></CUnit>'
            '<CUnit id="CasterChild" parent="CasterTemplate"/></Catalog>',encoding='utf-8')
        ctx=context(self.source,self.official)
        self.assertFalse(any(i['code']=='ambiguous_default_order' for i in ctx.component_issues))
        self.assertEqual(ctx.catalog.explain_field('Unit','CasterChild','LifeMax')['value'],'21')

    def test_unmapped_native_type_retains_identical_target_defaults(self):
        source=component(self.root,'NativeDefaults','''
          <CAbil default="1"><EditorCategories value="Race:Terran"/></CAbil>
          <CUnit id="Root"><AbilArray Link="RootStop"/></CUnit><CAbilStop id="RootStop"/>''')
        data=self.target/'Base.SC2Data/GameData/UnitData.xml'
        data.write_text('<Catalog><CAbil default="1"><EditorCategories value="Race:Terran"/></CAbil></Catalog>',encoding='utf-8')
        select={'only':True,'units':{'Root':source.name}}
        plan=self.plan(select,source=source,id_policy='preserve-unless-conflict')
        chain=plan['candidates'][0]['chain']
        self.assertTrue(chain['executable'],chain['issues'])
        self.assertIn('Abil:RootStop',{row['object'] for row in chain['native_defaults']})
        data.write_text('<Catalog><CAbil default="1"><EditorCategories value="Race:Zerg"/></CAbil></Catalog>',encoding='utf-8')
        chain=self.plan(select,source=source,id_policy='preserve-unless-conflict')['candidates'][0]['chain']
        self.assertIn('unverified_type_defaults',{issue['code'] for issue in chain['issues']})

    def test_existing_race_binding_uses_target_glossary_color(self):
        source=component(self.root,'RaceSource','''
          <CRace id="Terr"><GlossaryTeamColorIndex value="2"/></CRace>
          <CUnit id="Root"><Race value="Terr"/></CUnit>''')
        data=self.target/'Base.SC2Data/GameData/UnitData.xml'
        data.write_text('<Catalog><CRace id="Terr"><GlossaryTeamColorIndex value="1"/></CRace></Catalog>',encoding='utf-8')
        select={'only':True,'units':{'Root':source.name}}
        plan=self.plan(select,source=source,id_policy='preserve-unless-conflict')
        chain=plan['candidates'][0]['chain']
        self.assertEqual(chain['objects']['Race:Terr']['action'],'reuse')
        self.assertTrue(chain['executable'],chain['issues'])

    def test_actor_event_arguments_are_not_catalog_ids(self):
        source=component(self.root,'ActorGrammar','''
          <CUnit id="Root"/><CEffectDamage id="Death"/><CButton id="2"/><CButton id="Stop"/><CButton id="Off"/>
          <CBehaviorBuff id="PhoenixAntiGrav"/><CActorSimple id="BuildingCrushQueryResponse"/>
          <CActorUnit id="Main" unitName="Root">
             <On Terms="PreTargetingUpdate.*.Stop; IsStatus PreTargetingModel 2"
                 Send="AnimPlay ConstructionDeath Stand,Birth,Death FullMatch"/>
             <On Terms="ActorCreation" Send="StatusSet PreTargetingModel 2"/>
             <On Terms="Behavior.PhoenixAntiGrav.Off" Send="DeathCustomsEnablePhysics 0"/>
             <On Terms="AnimDone; AnimName Death; Scope Unit" Send="SetOpacity 2.000000"/>
             <On Terms="ActorCreation" Send="QueryRadius 2.000000 BuildingCrushQueryResponse"/>
             <On Terms="ActorCreation" Send="UnverifiedMessage Death"/>
          </CActorUnit>''')
        ctx=context(source,self.official)
        edges,issues=ctx.object_links(('Actor','Main'))
        self.assertIn('Actor:BuildingCrushQueryResponse',{edge['target'] for edge in edges})
        self.assertEqual([i['value'] for i in issues if i['code']=='unclassified_actor_reference'],
                         ['UnverifiedMessage Death'])

    def test_actor_action_create_keys_bind_actors_and_asset_slots_keep_their_family(self):
        source=component(self.root,'ActorKeys','''
          <CActorAction id="Action"><LaunchModel value="GenericAttackLaunchModel"/>
            <LaunchSound value="GenericAttackLaunchSound"/>
            <LaunchAssets Model="ActualModel" Sound="ActualSound"/>
          </CActorAction>''')
        ctx=context(source,self.official)
        edges,_=ctx.object_links(('Actor','Action'))
        self.assertEqual({edge['target'] for edge in edges},{
            'Actor:GenericAttackLaunchModel','Actor:GenericAttackLaunchSound','Model:ActualModel','Sound:ActualSound',
        })

    def test_shared_native_optional_actor_sound_stays_empty_without_copying_a_missing_asset(self):
        data=self.official/'Base.SC2Data/GameData/UnitData.xml'
        data.write_text('''<Catalog><CActorUnit id="NativeTemplate" default="1">
          <SoundArray index="Birth" value="##id##_Birth"/></CActorUnit></Catalog>''',encoding='utf-8')
        source=component(self.root,'NativeActorSound','''
          <CUnit id="Root"/><CActorUnit id="Look" unitName="Root" parent="NativeTemplate"/>''')
        select={'only':True,'units':{'Root':source.name}}
        plan=self.plan(select,source=source,id_policy='preserve-unless-conflict')
        chain=plan['candidates'][0]['chain']
        self.assertTrue(chain['executable'],chain['issues'])
        self.assertTrue(any(row.get('role')=='shared_native_optional_reference' and row['target']=='Sound:Look_Birth'
                            for row in chain['edges']))
        source_data=source/'Base.SC2Data/GameData/UnitData.xml'
        source_data.write_text(source_data.read_text(encoding='utf-8').replace(
            'parent="NativeTemplate"/>','parent="NativeTemplate"><SoundArray index="Birth" value="Missing"/></CActorUnit>'),
            encoding='utf-8')
        chain=self.plan(select,source=source,id_policy='preserve-unless-conflict')['candidates'][0]['chain']
        self.assertIn('runtime_reference_unresolved',{row['code'] for row in chain['issues']})

    def test_shared_native_attack_launch_slot_can_use_its_generic_fallback(self):
        data=self.official/'Base.SC2Data/GameData/UnitData.xml'
        data.write_text('''<Catalog><CActorAction id="NativeAction" default="1">
          <LaunchAssets Model="##id##Launch"/></CActorAction></Catalog>''',encoding='utf-8')
        source=component(self.root,'NativeAttackLaunch','''
          <CUnit id="Root"/><CActorUnit id="View" unitName="Root">
            <On Terms="UnitBirth.Root" Send="Create RootAttack"/></CActorUnit>
          <CActorAction id="RootAttack" parent="NativeAction"/>''')
        select={'only':True,'units':{'Root':source.name}}
        chain=self.plan(select,source=source,id_policy='preserve-unless-conflict')['candidates'][0]['chain']
        self.assertTrue(any(e['role']=='shared_native_optional_reference'
                            and e['target']=='Model:RootAttackLaunch' for e in chain['edges']))
        self.assertNotIn('Model:RootAttackLaunch',chain['objects'])
        source_data=source/'Base.SC2Data/GameData/UnitData.xml'
        source_data.write_text(source_data.read_text(encoding='utf-8').replace(
            'parent="NativeAction"/>','parent="NativeAction"><LaunchAssets Model="Missing"/></CActorAction>'),
            encoding='utf-8')
        chain=self.plan(select,source=source,id_policy='preserve-unless-conflict')['candidates'][0]['chain']
        self.assertIn('missing_object',{row['code'] for row in chain['issues']})

    def test_explicit_actor_slot_zero_clears_the_implicit_parent_entry(self):
        c=catalog('''<CActorUnit id="Standard">
              <EventDataFootprint Actor="UnitFootprint" Model="##id##Footprint"/>
            </CActorUnit>
            <CActorUnit id="Fenrir" parent="Standard">
              <EventDataFootprint index="0" Actor="" Model=""/>
            </CActorUnit>''')
        node=c.effective('Actor','Fenrir')
        self.assertEqual(len([n for n in node['children'] if n.get('@tag')=='EventDataFootprint']),1)
        fields=flatten(node)
        self.assertEqual({k:v for k,v in fields.items() if k.startswith('EventDataFootprint')},{
            'EventDataFootprint|0|@Actor':'','EventDataFootprint|0|@Model':'',
        })

    def test_actor_rename_preserves_same_spelling_in_local_status(self):
        node=encode_node(ET.fromstring('''<CActorUnit id="Main">
          <On Terms="Effect.Death.Start; IsStatus Death 2" Send="StatusSet Death 0"/>
          <On Terms="Effect.Death.Stop" Send="AnimPlay End Death"/>
        </CActorUnit>'''))
        renamed=rewrite_node(node,('Actor','Main'),{'Actor:Main':'Main','Effect:Death':'Dread_Death'}, {})
        rows=[x['attributes'] for x in renamed['children']]
        self.assertEqual(rows[0]['Terms'],'Effect.Dread_Death.Start; IsStatus Death 2')
        self.assertEqual(rows[0]['Send'],'StatusSet Death 0')
        self.assertEqual(rows[1]['Terms'],'Effect.Dread_Death.Stop')

    def test_selected_training_slots_keep_the_command_and_its_product_only(self):
        source=component(self.root,'FocusedTrain','''
          <CUnit id="Root"><AbilArray Link="Train"/>
            <CardLayouts index="0"><LayoutButtons index="0" Face="TrainButton"
              Type="AbilCmd" AbilCmd="Train,Train6" Row="0" Column="0"/></CardLayouts>
          </CUnit>
          <CAbilTrain id="Train">
            <InfoArray index="Train1" Time="30"><Unit value="OtherUnit"/></InfoArray>
            <InfoArray index="Train6" Time="15"><Unit value="Product"/></InfoArray>
          </CAbilTrain>
          <CButton id="TrainButton"/><CUnit id="Product"/><CUnit id="OtherUnit"/>''')
        selection={'only':True,'units':{'Root':source.name},'train_slots':{'Train':['Train6']}}
        plan=self.plan(selection,source=source,id_policy='preserve-unless-conflict')
        chain=plan['candidates'][0]['chain']
        self.assertIn('Unit:Product',chain['objects'])
        self.assertNotIn('Unit:OtherUnit',chain['objects'])
        package=self.root/'focused-train'
        export_package(plan,package)
        ability=ET.parse(package/'Base.SC2Data/GameData/AbilData.xml').find("./CAbilTrain")
        self.assertEqual([(v.get('index'),v.find('Unit').get('value')) for v in ability.findall('./InfoArray')],
                         [('Train6','Product')])

    def test_scoped_units_omit_shared_talents_from_links_and_cards(self):
        source=component(self.root,'OwnAbilities','''
          <CUnit id="Root">
            <AbilArray Link="NativeSkill"/><AbilArray Link="SharedSkill"/>
            <BehaviorArray Link="SharedPassive"/>
            <CardLayouts index="0">
              <LayoutButtons index="0" Face="NativeButton" Type="AbilCmd" AbilCmd="NativeSkill,Execute"/>
              <LayoutButtons index="1" Face="SharedButton" Type="AbilCmd" AbilCmd="SharedSkill,Execute"/>
              <LayoutButtons index="2" Face="SharedPassiveButton" Type="Passive"/>
            </CardLayouts>
          </CUnit>
          <CAbilEffectInstant id="NativeSkill"/><CAbilEffectInstant id="SharedSkill"/>
          <CBehaviorBuff id="SharedPassive"/>
          <CButton id="NativeButton"/><CButton id="SharedButton"/><CButton id="SharedPassiveButton"/>''')
        (source/'Triggers').write_text('<TriggerData><Script>Register(SharedSkill)</Script></TriggerData>',encoding='utf-8')
        selection={'only':True,'units':{'Root':source.name},'omit_campaign_attachments':{
            'abilities':['SharedSkill'],'behaviors':['SharedPassive'],'buttons':['SharedPassiveButton']
        }}
        plan=self.plan(selection,source=source,id_policy='preserve-unless-conflict')
        chain=plan['candidates'][0]['chain']
        self.assertTrue(chain['executable'],chain['issues'])
        self.assertEqual(set(chain['objects']),{'Unit:Root','Abil:NativeSkill','Button:NativeButton'})
        package=self.root/'scoped-unit'
        export_package(plan,package)
        unit=ET.parse(package/'Base.SC2Data/GameData/UnitData.xml').find('./CUnit')
        self.assertEqual([x.get('Face') for x in unit.iter('LayoutButtons')],['NativeButton'])

    def test_filtered_command_page_preserves_later_submenu_and_compact_button(self):
        source = component(self.root, 'Cards', '''
          <CUnit id="Root">
            <CardLayouts><LayoutButtons Face="Omitted"/></CardLayouts>
            <CardLayouts CardId="Main"><LayoutButtons Type="Submenu" SubmenuCardId="Skills">
              <!--keep menu binding--><Face value="Menu"/>
            </LayoutButtons></CardLayouts>
            <CardLayouts CardId="Skills"><LayoutButtons index="2">
              <Face value="SwarmStimulant"/><Type value="AbilCmd"/>
              <AbilCmd value="SwarmStimulant,Execute"/><Requirements value=""/>
              <Row value="1"/><Column value="0"/>
            </LayoutButtons></CardLayouts>
            <CardLayouts index="5"><LayoutButtons Face="Omitted"/></CardLayouts>
          </CUnit><CButton id="Menu"/><CButton id="Omitted"/>
          <CAbilEffectInstant id="SwarmStimulant"/><CButton id="SwarmStimulant"/>''')
        selection = {'only': True, 'units': {'Root': source.name},
                     'omit_campaign_attachments': {'buttons': ['Omitted']}}
        plan = self.plan(selection, source=source, id_policy='preserve-unless-conflict')
        package = self.root / 'cards-package'
        export_package(plan, package)
        raw = (package / 'Base.SC2Data/GameData/UnitData.xml').read_text(encoding='utf-8')
        pages = ET.fromstring(raw).findall('./CUnit/CardLayouts')
        self.assertEqual([(p.get('index'), p.get('CardId')) for p in pages],
                         [('1', 'Main'), ('2', 'Skills'), ('5', None)])
        self.assertEqual(pages[0].find('LayoutButtons').get('SubmenuCardId'), pages[1].get('CardId'))
        expected = ('<LayoutButtons index="2" Face="SwarmStimulant" Type="AbilCmd" '
                    'AbilCmd="SwarmStimulant,Execute" Requirements="" Row="1" Column="0"/>')
        self.assertIn(expected, raw)
        self.assertEqual(pages[1].find('LayoutButtons').attrib, ET.fromstring(expected).attrib)
        self.assertIn('<!--keep menu binding-->', raw)
        self.assertEqual(pages[0].find('LayoutButtons/Face').get('value'), 'Menu')
        apply_import(preview_import(package), apply=True)
        imported = (self.target / 'Base.SC2Data/GameData/UnitData.xml').read_bytes()
        self.assertIn(b'<!--keep menu binding-->', imported)

    def test_migration_exports_button_hotkey_to_its_own_table(self):
        source = component(self.root, 'HotkeySource', '''
          <CUnit id="Root"><CardLayouts index="0">
            <LayoutButtons index="0" Face="ActivateStasisWard" Type="Passive"/>
          </CardLayouts></CUnit>
          <CButton id="ActivateStasisWard"><Hotkey value="Button/Hotkey/ActivateStasisWard"/></CButton>''')
        text = source / 'enUS.SC2Data/LocalizedData'
        text.mkdir(parents=True)
        (text / 'GameStrings.txt').write_text('Button/Name/ActivateStasisWard=Stasis\n'
                                             'Button/Hotkey/ActivateStasisWard=T /// T\n', encoding='utf-8')
        plan = self.plan({'only': True, 'units': {'Root': source.name}}, source=source,
                         id_policy='preserve-unless-conflict')
        package = self.root / 'hotkey-package'
        export_package(plan, package)
        output = package / 'enUS.SC2Data/LocalizedData'
        self.assertEqual((output / 'GameHotkeys.txt').read_text(encoding='utf-8'),
                         'Button/Hotkey/ActivateStasisWard=T /// T\n')
        self.assertEqual((output / 'GameStrings.txt').read_text(encoding='utf-8'),
                         'Button/Name/ActivateStasisWard=Stasis\n')

    def test_behavior_predicate_binds_target_status_without_importing_its_tech_tree(self):
        source=component(self.root,'PredicateSource','''
          <CUnit id="Root"/><CActorUnit id="View" unitName="Root">
            <On Terms="ActorCreation; ValidateUnit HasStockStatus" Send="Create"/>
            <On Terms="Behavior.StockStatus.On" Send="Create LocalSound"/>
          </CActorUnit>
          <CActorSimple id="LocalSound"/>
          <CValidatorUnitCompareBehaviorCount id="HasStockStatus"><Behavior value="StockStatus"/></CValidatorUnitCompareBehaviorCount>
          <CBehaviorBuff id="StockStatus"><PeriodicEffect value="ForeignSpell"/></CBehaviorBuff>
          <CEffectDamage id="ForeignSpell"/>
        ''')
        (self.target/'Base.SC2Data/GameData/UnitData.xml').write_text(
            '<Catalog><CBehaviorBuff id="StockStatus"/></Catalog>',encoding='utf-8')
        select={'only':True,'units':{'Root':source.name}}
        chain=self.plan(select,source=source,id_policy='preserve-unless-conflict')['candidates'][0]['chain']
        self.assertIn('Validator:HasStockStatus',chain['objects'])
        self.assertNotIn('Behavior:StockStatus',chain['objects'])
        self.assertNotIn('Effect:ForeignSpell',chain['objects'])
        self.assertEqual({r['source'] for r in chain['edges'] if r['role']=='target_predicate_identity'},
                         {'Actor:View','Validator:HasStockStatus'})

    def test_caster_host_subject_binds_existing_unit_actor(self):
        source=component(self.root,'CasterScopeSource','''
          <CUnit id="Root"/><CUnit id="SpineCrawler"/>
          <CActorModel id="RootView"><On Terms="UnitBirth.Root" Send="Create"/>
            <Host Subject="SpineCrawler" Scope="Caster"/>
          </CActorModel>
          <CActorUnit id="SpineCrawler" unitName="SpineCrawler"><Macros value="SourceMacro"/></CActorUnit>
          <CActorEventMacro id="SourceMacro"/>
        ''')
        (self.target/'Base.SC2Data/GameData/UnitData.xml').write_text('''<Catalog>
          <CUnit id="SpineCrawler"/><CActorUnit id="SpineCrawler" unitName="SpineCrawler"/>
        </Catalog>''',encoding='utf-8')
        selection={'only':True,'units':{'Root':source.name}}
        chain=self.plan(selection,source=source,id_policy='preserve-unless-conflict')['candidates'][0]['chain']
        self.assertTrue(chain['executable'],chain['issues'])
        self.assertNotIn('Actor:SpineCrawler',chain['objects'])
        self.assertNotIn('Actor:SourceMacro',chain['objects'])
        self.assertEqual({e['target'] for e in chain['edges'] if e['role']=='target_caster_actor_scope'},
                         {'Actor:SpineCrawler'})

    def test_runtime_catalog_shape_ignores_only_blank_native_training_slots(self):
        def shape(slots):
            return runtime_catalog_shape(encode_node(ET.fromstring('<CAbilTrain>'+slots+'</CAbilTrain>')))
        first = '<InfoArray index="Train1" Time="25"><Unit value="Marine"/></InfoArray>'
        placeholder = '<InfoArray index="Train2"><Button><Flags index="AllowMinimap" value="0"/></Button></InfoArray>'
        self.assertEqual(shape(first),shape(first+placeholder))
        self.assertNotEqual(shape(first),shape(first+placeholder.replace('value="0"','value="1"')))
        staffed = placeholder.replace('</InfoArray>','<Unit value="Marine"/></InfoArray>')
        self.assertNotEqual(shape(first),shape(first+staffed))

    def test_preview_keeps_dependency_slots_and_replaces_local_replay(self):
        dependency = component(self.root, 'Guns', '''
            <CEffectLaunchMissile id="Cannon">
              <ValidatorArray index="0" value="OriginalTarget"/>
              <ValidatorArray index="1" value="OriginalSource"/>
            </CEffectLaunchMissile>''')
        target = component(self.root, 'TestMap', '''
            <CEffectLaunchMissile id="Cannon">
              <ValidatorArray index="2" value="OldLocalSlot"/>
            </CEffectLaunchMissile>''')
        manifest = {'target': {'path': str(target)}}

        def package(slots):
            return {'Base.SC2Data/GameData/EffectData.xml': (
                '<Catalog><CEffectLaunchMissile id="Cannon">'
                '<LaunchLocation Value="TargetPoint"/>' + slots +
                '</CEffectLaunchMissile></Catalog>').encode()}

        clear_first = '<ValidatorArray index="0" removed="1"/>'
        clear_second = '<ValidatorArray index="1" removed="1"/>'
        with patch('sc2_migrate_package.Context', return_value=context(target, dependency)):
            with self.assertRaisesRegex(ValueError, r'Effect:Cannon.*ValidatorArray\[0\].*OriginalTarget'):
                validate_target_semantics(manifest, package(''))
            with self.assertRaisesRegex(ValueError, r'Effect:Cannon.*ValidatorArray\[1\].*OriginalSource'):
                validate_target_semantics(manifest, package(clear_first))
            validate_target_semantics(manifest, package(clear_first + clear_second))

    def test_scoped_training_can_bind_the_existing_target_product(self):
        source=component(self.root,'TargetTrainSource','''
          <CUnit id="Root"><AbilArray Link="Train"/></CUnit>
          <CAbilTrain id="Train"><InfoArray index="Train6"><Unit value="Payload"/></InfoArray></CAbilTrain>
          <CUnit id="Payload"><LifeMax value="100"/><AbilArray Link="OtherProjectAbility"/></CUnit>''')
        target_xml=self.target/'Base.SC2Data/GameData/UnitData.xml'
        target_xml.write_text('<Catalog><CUnit id="Payload"><LifeMax value="100"/></CUnit></Catalog>',encoding='utf-8')
        selection={'only':True,'units':{'Root':source.name},'train_slots':{'Train':['Train6']},
                   'target_training_products':['Payload']}
        plan=self.plan(selection,source=source,id_policy='preserve-unless-conflict')
        chain=plan['candidates'][0]['chain']
        self.assertNotIn('Unit:Payload',chain['objects'])
        self.assertTrue(any(e['role']=='target_training_product' and e['target']=='Unit:Payload' for e in chain['edges']))
        self.assertTrue(chain['executable'])
        target_xml.write_text('<Catalog/>',encoding='utf-8')
        chain=self.plan(selection,source=source,id_policy='preserve-unless-conflict')['candidates'][0]['chain']
        self.assertIn('target_training_product_missing',{i['code'] for i in chain['issues']})

    def test_candidates_baseline_auxiliary_and_reverse_actors(self):
        plan=self.plan()
        rows={r['id']:r for r in plan['candidates']}
        self.assertNotIn('Marine',rows)
        self.assertEqual(rows['Projectile']['kind'],'auxiliary')
        self.assertEqual(rows['Uncertain']['kind'],'needs_selection')
        self.assertTrue(rows['Demo']['selected'])
        chain=rows['Demo']['chain']
        self.assertTrue(chain['executable'],chain['issues'])
        self.assertIn('Actor:DemoActor',chain['objects'])
        self.assertIn('Actor:AttackActor',chain['objects'])
        self.assertNotIn('Unit:Marine',chain['objects'])
        self.assertEqual(plan['object_evidence'][str(self.source.resolve())]['Unit:Demo']['fields']['LifeMax']['value'],'100')
        self.assertTrue(any(r['path'].endswith('.dds') for r in chain['resources'].values()))

    def test_incomplete_baseline_does_not_certify_novel_id(self):
        plan=self.plan(partial=True)
        demo=next(r for r in plan['candidates'] if r['id']=='Demo')
        self.assertEqual(demo['official_status'],'unconfirmed')
        self.assertFalse(demo['chain']['executable'])
        self.assertTrue(any(r['id']=='Marine' for r in plan['excluded_official']))
        with self.assertRaisesRegex(ValueError,'unresolved'):
            export_package(plan,self.root/'package')

    def test_duplicate_source_requires_choice_and_keeps_graphs_separate(self):
        other=component(self.root,'Other',(self.source/'Base.SC2Data/GameData/UnitData.xml').read_text().removeprefix('<Catalog>').removesuffix('</Catalog>').replace('value="10"','value="30"'))
        cs=[context(self.source,self.official),context(other,self.official),context(self.target,self.official)]
        plan=analyze([self.source,other],self.target,contexts=cs)
        demos=[r for r in plan['candidates'] if r['id']=='Demo']
        self.assertEqual(len(demos),2)
        self.assertTrue(all(r['selection_required'] and not r['selected'] for r in demos))
        values=[plan['object_evidence'][r['source']]['Effect:Hit']['fields']['Amount']['value'] for r in demos]
        self.assertEqual(values,['10','30'])
        plan=analyze([self.source,other],self.target,selection={'units':{'Demo':self.source.name}},contexts=cs)
        self.assertEqual(sum(r['selected'] for r in plan['candidates'] if r['id']=='Demo'),1)

    def test_export_import_and_repeat_preserve_official_unit(self):
        plan=self.plan();pkg=self.root/'package'
        manifest=export_package(plan,pkg)
        mapping=manifest['id_mapping'][str(self.source.resolve())]
        self.assertTrue(all(v.startswith('Target_') for v in mapping.values()))
        xml=(pkg/'Base.SC2Data/GameData/UnitData.xml').read_text()
        self.assertNotIn('parent="Marine"',xml)
        self.assertIn('value="100"',xml)
        before=scan(self.target)
        preview=preview_import(pkg)
        self.assertFalse(apply_import(preview)['applied'])
        self.assertEqual(before,scan(self.target))
        result=apply_import(preview,apply=True)
        self.assertTrue(Path(result['backup']).is_dir())
        self.assertEqual(before,scan(Path(result['backup'])))
        validation=run_test_process([sys.executable,'-B',str(Path(__file__).resolve().parents[1]/'validate-mod.py'),
                                   '--mod-dir',str(self.target),'--ui-language','zh-CN'],capture_output=True,encoding='utf-8')
        self.assertEqual(validation.returncode,0,validation.stdout+validation.stderr)
        self.assertFalse(apply_import(preview_import(pkg),apply=True)['applied'])

    def test_text_catalog_dependencies_are_traversed_and_rewritten(self):
        p=self.source/'zhCN.SC2Data/LocalizedData/GameStrings.txt'
        p.write_text(p.read_text(encoding='utf-8-sig')+'Button/Hint/Cast=<d ref="Effect,Extra,Amount"/>\n',encoding='utf-8-sig')
        # Replace an existing key rather than create an ambiguous duplicate.
        p.write_text(p.read_text(encoding='utf-8-sig').replace('Button/Hint/Cast=Hint\n',''),encoding='utf-8-sig')
        data=self.source/'Base.SC2Data/GameData/EffectData.xml'
        data.write_text('<Catalog><CEffectDamage id="Extra"><Amount value="17"/></CEffectDamage></Catalog>')
        plan=self.plan();demo=next(r for r in plan['candidates'] if r['id']=='Demo')
        self.assertIn('Effect:Extra',demo['chain']['objects'])
        pkg=self.root/'package';manifest=export_package(plan,pkg)
        new=manifest['id_mapping'][str(self.source.resolve())]['Effect:Extra']
        self.assertIn('Effect,'+new+',Amount',(pkg/'zhCN.SC2Data/LocalizedData/GameStrings.txt').read_text(encoding='utf-8-sig'))

    def test_tamper_staleness_and_target_conflicts(self):
        plan=self.plan();pkg=self.root/'package';export_package(plan,pkg)
        with self.assertRaisesRegex(ValueError,'changed|stale'):
            preview=preview_import(pkg)
            (self.target/'extra').write_text('concurrent edit')
            apply_import(preview,apply=True)
        payload=pkg/'Base.SC2Data/GameData/UnitData.xml'
        payload.write_bytes(payload.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError,'payload changed'):
            read_package(pkg)

    def test_source_edit_blocks_export(self):
        plan=self.plan()
        (self.source/'DocumentInfo').write_text('<DocInfo/>')
        with self.assertRaisesRegex(ValueError,'input changed'):
            export_package(plan,self.root/'package')

    def test_failed_publication_rolls_back(self):
        plan=self.plan();pkg=self.root/'package';export_package(plan,pkg)
        preview=preview_import(pkg);before=scan(self.target)
        original=Path.rename
        def fail_install(path,to):
            if path.name==self.target.name and '.stage-' in str(path.parent):
                raise OSError('simulated publication failure')
            return original(path,to)
        with patch.object(Path,'rename',fail_install):
            with self.assertRaisesRegex(OSError,'simulated'):
                apply_import(preview,apply=True)
        self.assertEqual(before,scan(self.target))

    def test_model_bounds_and_resource_conflict(self):
        with self.assertRaisesRegex(ValueError,'header'):
            model_asset_paths(b'invalid')
        with self.assertRaisesRegex(ValueError,'table'):
            model_asset_paths(b'43DM'+struct.pack('<II',400,90))
        target=self.target/'Base.SC2Assets/Assets/Textures/Demo.dds';target.parent.mkdir(parents=True)
        target.write_bytes(b'other texture')
        demo=next(r for r in self.plan()['candidates'] if r['id']=='Demo')
        self.assertTrue(any(i['code']=='resource_conflict' for i in demo['chain']['issues']))

    def test_external_scripts_and_dynamic_actors_block_completeness(self):
        (self.source/'Triggers').write_text('<TriggerData><Script>UnitCreate(Demo)</Script></TriggerData>')
        demo=next(r for r in self.plan()['candidates'] if r['id']=='Demo')
        self.assertTrue(any(i['code']=='external_mechanism_reference' for i in demo['chain']['issues']))

    def test_external_mechanism_scan_checks_script_literals_and_typed_gui_values(self):
        triggers=self.source/'Triggers'
        generated=self.source/'Base.SC2Data/LibDEADBEEF.galaxy'
        triggers.write_text('<TriggerData><Element Type="Trigger"><Identifier>Demo</Identifier>'
                            '<Comment>Cast</Comment></Element></TriggerData>',encoding='utf-8')
        generated.write_text('// UnitCreate("Demo")\n/* "Cast" */\nint Demo;\n',encoding='utf-8')
        ctx=context(self.source,self.official)
        self.assertNotIn('Demo',ctx.external_hits)
        self.assertNotIn('Cast',ctx.external_hits)
        triggers.write_text('<TriggerData><Element Type="Param"><Value>Demo</Value>'
                            '<ValueType Type="gamelink"/></Element></TriggerData>',encoding='utf-8')
        generated.write_text('string key = "Cast";',encoding='utf-8')
        ctx=context(self.source,self.official)
        self.assertEqual([Path(hit['file']).name for hit in ctx.external_hits['Demo']],['Triggers'])
        self.assertEqual([Path(hit['file']).name for hit in ctx.external_hits['Cast']],['LibDEADBEEF.galaxy'])

    def test_reviewed_campaign_caller_is_bound_to_exact_typed_object_and_source_hash(self):
        triggers=self.source/'Triggers'
        triggers.write_text('<TriggerData><Element Type="Param"><Value>Demo</Value>'
                            '<ValueType Type="gamelink"/><ValueGameType Type="Unit"/>'
                            '</Element></TriggerData>',encoding='utf-8')
        selection={'only':True,'units':{'Demo':self.source.name},'reviewed_campaign_uses':[
            {'object':'Unit:Demo','file':'Triggers','sha256':digest(triggers.read_bytes()),
             'reason':'The source mission spawns the unit as an encounter.'}
        ]}
        chain=self.plan(selection)['candidates'][0]['chain']
        self.assertTrue(chain['executable'],chain['issues'])
        self.assertTrue(any(row.get('role')=='reviewed_campaign_caller' for row in chain['optional_connections']))
        triggers.write_text(triggers.read_text(encoding='utf-8')+'\n',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'Changed campaign caller evidence'):
            self.plan(selection)

    def test_typed_actor_message_macro_keeps_explicit_arguments(self):
        c=catalog('''<const id="$Birth" type="CActorMsgPayloadPtr" value="AnimPlay Birth Birth"/>
                     <CActorUnit id="Look"><On Terms="ActorCreation" Send="$Birth 0 0.000000"/></CActorUnit>''')
        node=c.effective('Actor','Look')
        self.assertEqual(node['children'][0]['attributes']['Send'],'AnimPlay Birth Birth 0 0.000000')
        result=rewrite_node(node,('Actor','Look'),{'Actor:Look':'Look'}, {})
        self.assertEqual(result['children'][0]['attributes']['Send'],'AnimPlay Birth Birth 0 0.000000')

    def test_missile_death_create_remaps_actor_and_typed_payload_together(self):
        c=catalog('''<CActorModel id="Missile"><On Terms="ActorCreation"
                     Send="Create SS_MissileDeathModel SharedDeath; Create SS_MissileDeathSound SharedDeath"/>
                     </CActorModel>''')
        node=c.effective('Actor','Missile')
        mapping={'Actor:Missile':'Missile', 'Actor:SS_MissileDeathModel':'Dread_DeathModel',
                 'Actor:SS_MissileDeathSound':'Dread_DeathSound', 'Model:SharedDeath':'Dread_Impact',
                 'Sound:SharedDeath':'SharedDeath'}
        result=rewrite_node(node,('Actor','Missile'),mapping,{})
        self.assertEqual(result['children'][0]['attributes']['Send'],
                         'Create Dread_DeathModel Dread_Impact; Create Dread_DeathSound SharedDeath')

    def test_actor_terms_keep_scoped_effect_ids_and_local_physics_keys(self):
        c=catalog('''<CActorModel id="Look">
                     <On Terms="Effect.Kit@NukeFastPersistent.Stop; !ValidateEffect Filter" Send="Destroy"/>
                     <On Terms="BehaviorLevel.Watch.Stop" Send="Destroy"/>
                     <On Terms="PhysicsImpactTerrainValidate.*.PhysicsImpactFleshLight" Send="PhysicsImpactTerrainReject"/>
                     <On Terms="Signal.*.CreateGuide" Send="Create PenetratingShotVisualQuad"/>
                     <On Terms="Signal.*.DestroyGuide" Target="PenetratingShotVisualQuad" Send="Destroy"/>
                     <Host Subject="GhostNukeTargetBillboard" Actor="Create"/>
                     </CActorModel>''')
        node=c.effective('Actor','Look')
        mapping={'Actor:Look':'Look', 'Effect:Kit@NukeFastPersistent':'Dread_Nuke',
                 'Validator:Filter':'Dread_Filter', 'Behavior:Watch':'Dread_Watch',
                 'Model:PhysicsImpactFleshLight':'Dread_Flesh',
                 'Actor:PenetratingShotVisualQuad':'Dread_Quad',
                 'Actor:GhostNukeTargetBillboard':'Dread_Billboard'}
        result=rewrite_node(node,('Actor','Look'),mapping,{})
        attrs={child['attributes'].get('Terms',child['@tag']):child['attributes']
               for child in result['children']}
        self.assertIn('Effect.Dread_Nuke.Stop; !ValidateEffect Dread_Filter',attrs)
        self.assertIn('BehaviorLevel.Dread_Watch.Stop',attrs)
        self.assertIn('PhysicsImpactTerrainValidate.*.PhysicsImpactFleshLight',attrs)
        self.assertEqual(attrs['Signal.*.CreateGuide']['Send'],'Create Dread_Quad')
        self.assertEqual(attrs['Signal.*.DestroyGuide']['Target'],'Dread_Quad')
        self.assertEqual(attrs['Host']['Subject'],'Dread_Billboard')

    def test_path_scoped_collision_alias_does_not_rename_an_actual_mover(self):
        c=catalog('''<const id="Ground" path="CUnit.Collide.index" value="Land2"/>
                   <const id="Colossus" path="CUnit.Collide.index" value="Land5"/>
                   <CMoverAvoid id="Ground"/><CMoverAvoid id="Colossus"/>
                   <CUnit default="1"><Mover value="Ground"/><Collide index="Ground" value="1"/></CUnit>
                   <CUnit id="Normal"/><CUnit id="Tall"><Mover value="Colossus"/>
                     <Collide index="Land2" value="0"/><Collide index="Colossus" value="1"/>
                   </CUnit>''')
        self.assertEqual(c.explain_field('Unit','Normal','Mover')['value'],'Ground')
        self.assertEqual(c.explain_field('Unit','Tall','Mover')['value'],'Colossus')
        self.assertEqual(c.explain_field('Unit','Tall','Collide|Land2')['value'],'0')
        self.assertEqual(c.explain_field('Unit','Tall','Collide|Land5')['value'],'1')
        self.assertIsNone(c.explain_field('Unit','Tall','Collide|Ground')['value'])

    def test_arrays_defaults_tokens_and_cycle(self):
        c=catalog('''<CUnit default="1"><LifeMax value="30"/></CUnit>
          <CUnit id="Parent"><AbilArray index="0" Link="Move"/><AbilArray index="1" Link="Attack"/></CUnit>
          <CUnit id="Child" parent="Parent"><AbilArray index="0" Link=""/><AbilArray index="1" removed="1"/><AbilArray Link="Cast"/></CUnit>
          <CActorModel id="ParentActor" unitName="Child"><On Terms="UnitBirth.##unitName##" Send="Create"/></CActorModel>
          <CActorModel id="ChildActor" parent="ParentActor"/>
          <CUnit id="CycleA" parent="CycleB"/><CUnit id="CycleB" parent="CycleA"/>
        ''')
        fields=flatten(c.effective('Unit','Child'))
        self.assertEqual(fields['LifeMax'],'30')
        self.assertEqual(fields['AbilArray|0'],'')
        self.assertEqual(fields['AbilArray|2'],'Cast')
        self.assertNotIn('AbilArray|1',fields)
        self.assertEqual(flatten(c.effective('Actor','ChildActor'))['On|@Terms'],'UnitBirth.Child')
        c.effective('Unit','CycleA')
        self.assertTrue(any(d['code']=='inheritance_cycle' for d in c.diagnostics))

    def test_schema_discovers_nonheuristic_unit_link(self):
        from sc2_migrate_links import links
        node=encode_node(ET.fromstring('<CAbilEffectTarget id="Cast"><PlaceUnit value="Helper"/></CAbilEffectTarget>'))
        self.assertTrue(any(r['target']=='Unit:Helper' for r in links(node,'Abil','Cast')[0]))

    def test_path_escape_in_package_manifest_rejected(self):
        plan=self.plan();pkg=self.root/'package';export_package(plan,pkg)
        manifest=json.loads((pkg/'migration-manifest.json').read_text())
        manifest['files']['../escape']={'sha256':'bad','size':0}
        manifest['package_id']=digest({k:v for k,v in manifest.items() if k!='package_id'})
        (pkg/'migration-manifest.json').write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError,'Unsafe'):
            read_package(pkg)

    def test_added_catalog_invalidates_plan_and_target_default_change_blocks(self):
        plan=self.plan()
        path=self.source/'Base.SC2Data/GameData/NewData.xml'
        path.write_text('<Catalog><CUnit id="Added"/></Catalog>')
        with self.assertRaisesRegex(ValueError,'inventory changed'):
            export_package(plan,self.root/'package')
        path.unlink()
        target=self.target/'Base.SC2Data/GameData/UnitData.xml'
        target.write_text('<Catalog><CUnit default="1"><EnergyMax value="300"/></CUnit></Catalog>')
        with self.assertRaisesRegex(ValueError,'default semantics differ'):
            export_package(self.plan(),self.root/'package')

    def test_target_object_conflict_and_manual_target_change_are_blocked(self):
        plan=self.plan()
        new_id=plan['candidates'][0]['chain']['objects']['Unit:Demo']['id']
        target=self.target/'Base.SC2Data/GameData/UnitData.xml'
        target.write_text('<Catalog><CUnit id="'+new_id+'"><LifeMax value="1"/></CUnit></Catalog>')
        plan=self.plan();pkg=self.root/'package';export_package(plan,pkg)
        preview=preview_import(pkg)
        self.assertTrue(any(c['code']=='target_object_conflict' for c in preview['conflicts']))
        with self.assertRaisesRegex(ValueError,'conflicts'):
            apply_import(preview,apply=True)

    def test_unknown_actor_message_dynamic_token_and_budget_block(self):
        path=self.source/'Base.SC2Data/GameData/ActorData.xml'
        path.write_text('<Catalog><CActorModel id="HelperActor"><On Terms="UnitBirth.Demo" Send="Create"/><On Terms="ActorCreation" Send="UnrecognizedMessage Gun"/></CActorModel></Catalog>')
        demo=next(c for c in self.plan()['candidates'] if c['id']=='Demo')
        self.assertTrue(any(i['code']=='unclassified_actor_reference' for i in demo['chain']['issues']))
        path.write_text('<Catalog><CActorModel id="HelperActor"><On Terms="UnitBirth.Demo" Send="Create"/><On Terms="ActorCreation" Send="Create ##unknown##"/></CActorModel></Catalog>')
        demo=next(c for c in self.plan()['candidates'] if c['id']=='Demo')
        self.assertTrue(any(i['code']=='dynamic_reference' for i in demo['chain']['issues']))
        c=context(self.source,self.official);t=context(self.target,self.official)
        chain=closure(c,('Unit','Demo'),t,'Target_',max_objects=1)
        self.assertTrue(any(i['code']=='object_budget_exceeded' for i in chain['issues']))

    def test_utf16_target_text_and_locale_registration(self):
        text=self.target/'zhCN.SC2Data/LocalizedData/GameStrings.txt';text.parent.mkdir(parents=True)
        text.write_bytes(b'\xff\xfe'+'Existing/Key=宸叉湁\r\n'.encode('utf-16-le'))
        plan=self.plan();pkg=self.root/'package';export_package(plan,pkg)
        apply_import(preview_import(pkg),apply=True)
        raw=text.read_bytes()
        self.assertTrue(raw.startswith(b'\xff\xfe'))
        self.assertIn('Existing/Key=宸叉湁',raw[2:].decode('utf-16-le'))
        locales={n.get('Locale') for n in ET.parse(self.target/'ComponentList.SC2Components').getroot()}
        self.assertTrue({'zhCN','enUS'}<=locales)

    def test_repeated_apply_does_not_hide_later_target_edits(self):
        pkg=self.root/'package';export_package(self.plan(),pkg)
        apply_import(preview_import(pkg),apply=True)
        path=self.target/'Base.SC2Data/GameData/UnitData.xml'
        path.write_text(path.read_text().replace('value="100"','value="1"'))
        with self.assertRaisesRegex(ValueError,'previous import'):
            preview_import(pkg)

    def test_backup_is_restorable_through_existing_archive_interface(self):
        from sc2_archive import restore
        before=scan(self.target);pkg=self.root/'package';export_package(self.plan(),pkg)
        installed=apply_import(preview_import(pkg),apply=True)
        preview=restore(Path(installed['backup']))
        self.assertFalse(preview['applied'])
        restored=restore(Path(installed['backup']),apply=True)
        self.assertTrue(restored['applied'])
        self.assertEqual(before,scan(self.target))

    def test_default_tables_only_block_when_their_order_can_change_values(self):
        a=self.official/'Base.SC2Data/GameData/DefaultA.xml'
        b=self.official/'Base.SC2Data/GameData/DefaultB.xml'
        a.write_text('<Catalog><CUnit default="1"><LifeStart value="40"/></CUnit></Catalog>')
        b.write_text('<Catalog><CUnit default="1"><EnergyMax value="60"/></CUnit></Catalog>')
        c=context(self.source,self.official)
        self.assertFalse(any(i['code']=='ambiguous_default_order' for i in c.component_issues))
        b.write_text('<Catalog><CUnit default="1"><LifeStart value="90"/></CUnit></Catalog>')
        c=context(self.source,self.official)
        self.assertTrue(any(i['code']=='ambiguous_default_order' for i in c.component_issues))
        chain=closure(c,('Unit','Demo'),context(self.target,self.official),'Target_')
        self.assertTrue(any(i['code']=='ambiguous_default_order' for i in chain['issues']))

    def test_identity_predicate_does_not_import_an_unrelated_unit_tree(self):
        path=self.source/'Base.SC2Data/GameData/UnitData.xml'
        xml=path.read_text().replace('<Effect value="Hit"/><CmdButtonArray','<Effect value="Hit"/><AutoCastValidatorArray value="CheckMarine"/><CmdButtonArray')
        xml=xml.replace('</Catalog>','<CValidatorUnitType id="CheckMarine"><Value value="Marine"/></CValidatorUnitType></Catalog>')
        path.write_text(xml)
        plan=self.plan();demo=next(c for c in plan['candidates'] if c['id']=='Demo')
        self.assertIn('Validator:CheckMarine',demo['chain']['objects'])
        self.assertNotIn('Unit:Marine',demo['chain']['objects'])
        self.assertTrue(demo['chain']['executable'],demo['chain']['issues'])
        pkg=self.root/'package';export_package(plan,pkg)
        self.assertIn('value="Marine"',(pkg/'Base.SC2Data/GameData/ValidatorData.xml').read_text())

    def test_underscore_catalog_ids_are_not_assumed_to_be_actor_aliases(self):
        path=self.source/'Base.SC2Data/GameData/UnitData.xml'
        original=path.read_text()
        path.write_text(original.replace('<Effect value="Hit"/>','<Effect value="_Missing"/>'))
        demo=next(c for c in self.plan()['candidates'] if c['id']=='Demo')
        self.assertTrue(any(i.get('object')=='Effect:_Missing' for i in demo['chain']['issues']))
        path.write_text(original.replace('<Effect value="Hit"/>','<Effect value="_Custom"/>').replace(
            '</Catalog>','<CEffectDamage id="_Custom"><Amount value="10"/></CEffectDamage></Catalog>'))
        plan=self.plan();demo=next(c for c in plan['candidates'] if c['id']=='Demo')
        self.assertIn('Effect:_Custom',demo['chain']['objects'])
        self.assertTrue(demo['chain']['executable'],demo['chain']['issues'])


if __name__=='__main__':
    unittest.main()
