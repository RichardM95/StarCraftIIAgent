import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from contextlib import closing

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sc2_catalog_inputs import attach_official, base_path, split_official
from sc2_mechanism import inspect_range


class Unified(unittest.TestCase):
    def test_bound_revisions(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, SC2_AGENT_RUNTIME_ROOT=tmp):
            root = Path(tmp)
            for name, target in [('A','one'),('B','two'),('C','one')]:
                with closing(sqlite3.connect(root / name)) as db:
                    db.executescript("""
                        CREATE TABLE definitions(node_id,catalog_family,object_id,source_class,source_name,file,tag,parent);
                        CREATE TABLE edges(id INTEGER PRIMARY KEY,source,target,type,evidence,source_file,source_class);
                        INSERT INTO definitions VALUES('a','Unit','a','active','WoL','file','CUnit',NULL);
                        INSERT INTO edges VALUES(1,'a','local','link','v','own','local_mod');
                    """)
                    db.execute("INSERT INTO edges VALUES(2,'a',?,'link','v','file','active')",(target,))
                    split_official(db, root, {'file': {'build':'1'}})
            with closing(sqlite3.connect(base_path(root))) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM relations').fetchone()[0], 2)
            for name, target in [('A','one'),('B','two'),('C','one')]:
                with closing(sqlite3.connect((root/name).as_uri()+'?mode=ro',uri=True)) as db:
                    attach_official(db, root)
                    self.assertEqual(set(db.execute('SELECT target FROM edges')), {(target,),('local',)})
                    self.assertEqual(db.execute('SELECT count(*) FROM definitions').fetchone()[0],1)

    def test_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)/"Base.SC2Data/GameData"
            data.mkdir(parents=True)
            (data/"example.xml").write_text("""<Catalog>
              <CButton id="A"/><CAbilEffectInstant id="A"><AutoCastRange value="10"/>
              <Effect value="B"/><AutoCastValidatorArray value="V"/></CAbilEffectInstant>
              <CValidatorCombine id="V"><CombineArray value="V"/><CombineArray value="W"/></CValidatorCombine>
              <CValidatorLocationEnumArea id="W"><AreaArray><Radius value="10"/></AreaArray></CValidatorLocationEnumArea>
              <CEffectEnumArea id="B"><AreaArray Radius="10"/></CEffectEnumArea>
              <CUpgrade id="U"><EffectArray Operation="Multiply" Reference="Effect,B,AreaArray[0].Radius" Value="0.91"/></CUpgrade>
              <CUpgrade id="X"><EffectArray Operation="Set" Reference="Abil,A,AutoCastRange" Value="11"/></CUpgrade>
            </Catalog>""")
            result = inspect_range(tmp,'A','12')
            self.assertEqual(result['scenarios'][0]['predicted'], ['12','10.92'])
            self.assertEqual(result['validator_radii'], {'W':['10']})
            self.assertEqual(result['unknown'], ['X'])
            self.assertEqual(result['probe_plan'][0]['expected'], {'matched_mask': 15})
            self.assertEqual([x['bit'] for x in result['probe_plan'][0]['cases']], [1,2,4,8])
            self.assertFalse(result['runtime_verified'])
            with self.assertRaises(ValueError):
                inspect_range(tmp,'A','NaN')

    def test_agent_intent_and_escalation(self):
        from sc2_route import route
        result = route("还有谁用了它", ["icon"], intent="change", risks=["shared"])
        self.assertEqual(set(result["tasks"]), {"icon","references"})
        self.assertEqual(result["depth"], "system")
        self.assertTrue(result["review_required"])
        self.assertFalse(result["write_authorized"])
        self.assertIn("source.generated", result["checks"])
        self.assertEqual(route("技能范围")["depth"], "mechanism")
        self.assertEqual(route("技能元数据")["depth"], "quick")
        with self.assertRaises(ValueError):
            route("", ["arbitrary_command"])

    def test_conditional_graph_and_shared_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)/"Base.SC2Data/GameData"
            data.mkdir(parents=True)
            (data/"ability.xml").write_text("""<Catalog>
              <CAbilEffectInstant id="A"><AutoCastRange value="10"/><Effect value="Search"/>
              <AutoCastValidatorArray value="Test"/></CAbilEffectInstant>
              <CAbilEffectInstant id="Other"><AutoCastValidatorArray value="Test"/></CAbilEffectInstant>
              <CValidatorCombine id="Test"><CombineArray value="Area"/><CombineArray value="Requirement"/></CValidatorCombine>
              <CValidatorLocationEnumArea id="Area"><AreaArray><Radius value="10"/></AreaArray></CValidatorLocationEnumArea>
              <CValidatorPlayerRequirement id="Requirement"><Value value="R"/></CValidatorPlayerRequirement>
              <CRequirement id="R"><NodeArray index="Use" Link="Node"/></CRequirement>
              <CRequirementCountUpgrade id="Node"><Count Link="Up"/></CRequirementCountUpgrade>
              <CEffectEnumArea id="Search"><AreaArray Radius="10" Effect="Dispatch"/></CEffectEnumArea>
              <CEffectSwitch id="Dispatch"><CaseArray Validator="Test" Effect="Pass"/><CaseDefault value="Fail"/></CEffectSwitch>
            </Catalog>""")
            result = inspect_range(tmp, "A", "12")
            graph = result["condition_graph"]
            self.assertEqual(graph["Requirement:Node"]["upgrade"]["Link"], "Up")
            self.assertEqual(graph["Effect:Dispatch"]["links"][-1]["target"], "Effect:Fail")
            self.assertEqual(result["change_plan"]["validator_review"][0]["status"], "shared")
            self.assertFalse(result["change_plan"]["apply"])
