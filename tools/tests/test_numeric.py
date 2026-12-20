import sqlite3
import sys
import unittest
from pathlib import Path
from contextlib import closing

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sc2_numeric import solve
from sc2_decision import decide
from sc2_catalog_inputs import candidate_grams, index_substrings


class NumericTests(unittest.TestCase):
    def test_reverse_and_levels(self):
        spec = dict(domains={"n":[0,1,2], "buff":[0,1]}, fields={"x":"10"},
                    updates=[dict(field="x",op="Add",value=1,levels="$n"),
                             dict(field="x",op="Multiply",value="0.91",when=["Eq","$buff",1])],
                    where=["Eq","$x","10.92"],
                    outputs={"y":["If",["Gt","$x",0],["Clamp","$x",1,10],["Divide",1,0]]})
        r = solve(spec)
        self.assertEqual(r["evaluated"],6)
        self.assertEqual(r["solutions"],[dict(inputs=dict(n="2",buff="1"),outputs={"y":"10"})])

    def test_errors(self):
        for expr in ["NaN", "$unknown", ["Divide",1,0], ["exec",1], ["Add",True,1],
                     ["And",1,2],"1e1000",["Clamp",1,5,3]]:
            with self.assertRaises(ValueError):
                solve(dict(outputs={"x":expr}))
        with self.assertRaises(ValueError):
            solve(dict(domains=dict(x=list(range(4097)))))

    def test_owners(self):
        def edge(kind, name):
            return {"from":dict(catalog=kind,object_id=name), "confidence":"typed_field"}
        for status in ("exclusive","shared","incomplete","cycle","warnings","slot","proven","untyped","missing"):
            traces = {"V":dict(incoming=[edge("Validator","P")]),
                      "P":dict(incoming=[edge("Abil","A")])}
            if status == "shared":
                traces["P"]["incoming"].append(edge("Abil","B"))
            if status == "untyped":
                traces["P"]["incoming"][0]["confidence"] = "exact_id_candidate"
            if status == "proven":
                traces["V"]["slot_evidence"] = dict(index="0",radius="10")
            if status == "missing":
                traces["P"]["missing"] = ["unresolved"]
            if status == "cycle":
                traces["P"]["incoming"].append(edge("Validator","V"))
            if status == "warnings":
                traces["P"]["warnings"] = ["missing"]
            row = dict(validator="V",current=["10"],consumers=[("CAbilEffectInstant","A")])
            plan = dict(operations=[],validator_review=[row])
            branch = dict(validator="V",slot=None if status in ("slot","proven") else "0",radius="12")
            decide(dict(ability="A",change_plan=plan,derived=dict(branches=[branch])),
                   traces,status!="incomplete")
            self.assertEqual(row["decision"],dict(exclusive="include",shared="confirm",proven="normalize_first").get(status,"hold"))
            self.assertEqual(bool(plan["operations"]),status=="exclusive")

    def test_substrings(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("create table nodes(id,label)")
            db.executemany("insert into nodes values(?,?)",[("ABCD","text"),("DEF",'a"bcde'),("xyz","Abcd")])
            if not index_substrings(db):
                self.skipTest("trigram not installed")
            for q in ("abc","BCD",'a"b',"text"):
                sql = "select id from nodes where (id like ? or label like ?)"
                params = ["%"+q+"%"]*2
                self.assertEqual(db.execute(sql,params).fetchall(),db.execute(sql+
                    " and rowid in (select rowid from node_grams where node_grams match ?)",
                    params+[candidate_grams(q)]).fetchall())
            for q in ("_ab","%cd","xy","中文词"):
                self.assertIsNone(candidate_grams(q))

    def test_branch_join(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from sc2_mechanism import inspect_range
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)/"Base.SC2Data/GameData"
            folder.mkdir(parents=True)
            (folder/"data.xml").write_text("""<Catalog>
<CUnit id="Caster"><AbilArray Link="A"/></CUnit>
<CAbilEffectInstant id="A"><Effect value="E"/><Cost><Cooldown Link="CD"/></Cost>
<AutoCastRange value="10"/><AutoCastValidatorArray value="Root"/></CAbilEffectInstant>
<CEffectEnumArea id="E"><AreaArray Effect="Apply" Radius="10"/></CEffectEnumArea>
<CEffectApplyBehavior id="Apply"><Behavior value="Buff"/></CEffectApplyBehavior>
<CUpgrade id="U"><EffectArray Operation="Multiply" Reference="Abil,A,AutoCastRange" Value="1"/>
<EffectArray Operation="Multiply" Reference="Effect,E,AreaArray[0].Radius" Value="1"/></CUpgrade>
<CValidatorCombine id="Root"><Type value="Or"/><CombineArray value="Yes"/><CombineArray value="No"/></CValidatorCombine>
<CValidatorCombine id="Yes"><Type value="And"/><CombineArray value="Gate"/><CombineArray value="Y"/></CValidatorCombine>
<CValidatorCombine id="No"><Type value="And"/><CombineArray value="Off"/><CombineArray value="N"/></CValidatorCombine>
<CValidatorCombine id="Off"><Type value="And"/><Negate value="1"/><CombineArray value="Gate"/></CValidatorCombine>
<CValidatorPlayerRequirement id="Gate"><Find value="1"/><Value value="Req"/></CValidatorPlayerRequirement>
<CRequirement id="Req"><NodeArray index="Use" Link="Node"/></CRequirement>
<CRequirementCountUpgrade id="Node"><Count Link="G" State="CompleteOnly"/></CRequirementCountUpgrade>
<CValidatorUnitType id="T"><Value value="Target"/></CValidatorUnitType>""" +
                "".join(f'<CValidatorLocationEnumArea id="{i}"><AreaArray index="0"><Radius value="10"/>'
                        '<Count value="1"/><Compare value="GE"/><Validator value="T"/></AreaArray>'
                        '</CValidatorLocationEnumArea>' for i in "YN")+"</Catalog>")
            with patch("sc2_scenarios.activation",return_value={"U":{"G":1}}):
                d = inspect_range(tmp,"A",12)["derived"]
                self.assertEqual(d["spec"]["cases"],[dict(upgrades=["G","U"],radius=12),
                                                      dict(upgrades=[],radius=12)])
            with patch("sc2_scenarios.activation",return_value={"U":{"Unrelated":1}}):
                self.assertIn("blocked",inspect_range(tmp,"A",12)["derived"])
