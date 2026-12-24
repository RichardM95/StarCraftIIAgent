import sqlite3
from contextlib import closing

import pytest

from sc2_mcp import agent_bridge, graph_project, graph_store, reference_index, probes
from sc2_mcp.errors import SC2Error
from sc2_catalog_inputs import save_manifest


def test_partition_isolation_and_recovery(tmp_path):
    root = tmp_path / "A.SC2Mod"
    path = tmp_path / "catalog/catalog.sqlite"
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("create table metadata(key text primary key,value text)")
        db.execute("insert into metadata values('build_id','a')")
        db.execute("create table nodes(id)")
        db.execute("insert into nodes values('immutable')")
    save_manifest(path, {}, build_id="a", selection={"primary":str(root)})
    assert graph_project.core(tmp_path, root) is None  # Missing owner cannot authorize writes.
    save_manifest(path, {}, build_id="a", selection={"primary": str(root), "workspace_root": str(tmp_path)})
    assert graph_project.core(tmp_path, root) is None
    selection = {"primary": str(root), "workspace_root": str(agent_bridge.WORKSPACE)}
    save_manifest(path, {}, build_id="a", selection=selection)
    assert graph_project.core(tmp_path, root) == path
    assert graph_project.core(tmp_path, tmp_path / "B.SC2Mod") is None
    assert not graph_store.meta(path)
    with graph_project.symbol_writer(path, {"key":"first"}) as db:
        db.execute("create table symbols(name)")
        db.execute("insert into symbols values('Helper')")
    with pytest.raises(RuntimeError):
        with graph_project.symbol_writer(path, {"key":"second"}):
            raise RuntimeError("interrupted")
    with graph_store.publish(path, {"context":"ctx"}, None) as db:
        for table, columns in (("models","path"),("files","path"),("links","source,target"),
                               ("gui","source,target"),("names","id")):
            db.execute(f"create table {table}({columns})")
    assert graph_store.meta(path)["context"] == "ctx"
    assert graph_store.meta(path,"symbol_manifest") == {"key":"first"}
    with closing(sqlite3.connect(path)) as db:
        reference_index.configure(db, True)
        assert db.execute("select name from symbols").fetchone() == ("Helper",)
        assert db.execute("select * from nodes").fetchone() == ("immutable",)
        assert db.execute("pragma quick_check").fetchone() == ("ok",)
    save_manifest(path, {}, build_id="b", selection=selection)
    assert graph_project.core(tmp_path, root) is None


def test_range_fixture_has_independent_measurements():
    from sc2_mcp.range_probe import render
    spec = dict(ability="Spell", caster="Queen", target="Roach", cooldown="CD", behavior="Buff", effect="Search",
                cases=[dict(radius=10, upgrades=["Boost"]), dict(radius=7, upgrades=[])])
    raw, phases, checks = render(spec, "1"*32)
    assert probes.render_template("range_boundary", spec, "1"*32) == (raw, phases)
    assert len(phases) == 4 and len(checks) == 32
    assert b"PlayerGetCooldown" in raw and b"UnitBehaviorCount" in raw
    assert b"SC2MCPProbe_" + b"1"*32 in raw
    assert [c["expected"] for c in checks[:16] if c["key"] in ("Valid","Cast","Hit")] == [1,1,1,1,0,0]
    for invalid in [dict(effect='Bad"'), dict(cases=[dict(radius=float("nan"), upgrades=[])]),
                    dict(cases=[dict(radius=10, upgrades=["X","X"])])]:
        with pytest.raises(SC2Error):
            render({**spec, **invalid}, "1"*32)


def test_alias_pagination_equivalence():
    from sc2_mcp.graph import walk
    from sc2_catalog_inputs import index_aliases
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE nodes(id, label, kind);
            INSERT INTO nodes VALUES('asset:Y','Unit.SC2Assets/X','asset');
            CREATE TABLE edges(id,source,target,type,evidence,source_file,source_class);
            INSERT INTO edges VALUES(1,'root','asset:x','ref','a','file','local_mod'),
                                    (2,'asset:Y','next','ref','b','file','local_mod');
        """)
        def page():
            return walk(db, "root", "outgoing", 2, "active", 1, 1)
        previous = page()
        index_aliases(db)
        assert page() == previous
        assert previous["total"] == 2 and previous["items"][0]["target"] == "next"


def test_validator_usages_cold_and_cached(tmp_path, monkeypatch):
    from sc2_mcp.service import Service
    root = tmp_path / "Abilities.SC2Map"
    data = root / "Base.SC2Data/GameData"
    data.mkdir(parents=True)
    (root / "DocumentInfo").write_text("<DocInfo/>")
    (data / "ValidatorData.xml").write_text("""<Catalog>
        <CValidatorCombine id="Test"><CombineArray value="Near"/><CombineArray value="Far"/></CValidatorCombine>
        <CValidatorLocationEnumArea id="Near"/>
        <CValidatorLocationEnumArea id="Far"/>
        </Catalog>""")
    service = Service(tmp_path/"state")
    try:
        pid = service.projects.open(str(root))["project_id"]
        ctx = service.prepare_dependencies(pid)
        identifiers = ["Near", "Far"]
        with monkeypatch.context() as simulated:
            simulated.setattr(reference_index, "assert_source_context_current", lambda _: None)
            incomplete = reference_index.validator_usages(service, pid, dict(ctx, complete=False), identifiers)
            assert incomplete["Near"]["error"] == "incomplete_dependencies"
        initial = reference_index.query(service, pid, "Validator", "Test", None, "auto")
        assert initial["mode"] == "direct" and not initial["closure_included"]
        cold = reference_index.validator_usages(service, pid, ctx, identifiers)
        assert cold["Near"]["incoming"][0]["from"]["object_id"] == "Test"
        from threading import Event
        stop = Event()
        stop.set()
        with pytest.raises(SC2Error) as caught:
            reference_index.warm_references(service, pid, ctx, stop)
        assert caught.value.code == "cancelled"
        assert reference_index.warm_references(service, pid, ctx) == "refreshed"
        assert reference_index.warm_references(service, pid, ctx) == "hit"
        monkeypatch.setattr(service, "_query_library", lambda *_: pytest.fail("cache miss"))
        cached = reference_index.query(service, pid, "Validator", "Test", None, "auto")
        assert cached["mode"] == "full" and cached["closure_included"]
        warm = reference_index.validator_usages(service, pid, ctx, identifiers)
        assert [x["from"] for x in warm["Far"]["incoming"]] == [x["from"] for x in cold["Far"]["incoming"]]
        def stale(_):
            raise SC2Error("source_context_stale", "changed")
        monkeypatch.setattr(reference_index, "assert_source_context_current", stale)
        with pytest.raises(SC2Error, match="changed"):
            reference_index.validator_usages(service, pid, ctx, identifiers)
    finally:
        service.jobs.shutdown()


def test_auto_closure_bound_and_cycle():
    with closing(sqlite3.connect(":memory:")) as db:
        reference_index.configure(db)
        keys = [reference_index.encode(("Unit", str(n))) for n in range(257)]
        db.executemany("insert into owner(id,data) values(?,?)", [(k,b"x") for k in keys])
        db.executemany("insert into link(src,dest) values(?,?)", zip(keys, keys[1:]))
        db.execute("insert into link(src,dest) values(?,?)", (keys[-1],keys[1]))
        assert not reference_index.compact_closure(db, ("Unit","0"))
        assert reference_index.compact_closure(db, ("Unit","1"))
        db.execute("update owner set data=zeroblob(524289) where id=?", (keys[1],))
        assert not reference_index.compact_closure(db, ("Unit","1"))
