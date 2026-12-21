from sc2_mcp.galaxy_validation import check_files


def test_cycles_are_path_local_and_case_insensitive():
    files = {
        "main.galaxy": 'include "Left"\ninclude "right"\n',
        "left.galaxy": 'include "shared"\n',
        "right.galaxy": 'include "SHARED.galaxy"\n',
        "shared.galaxy": '// include "left"\nint n;\n',
        "unused.galaxy": 'include "unused"\n',
    }
    valid = check_files(files, "main.galaxy")
    assert valid["status"] == "static validation passed", valid
    files["shared.galaxy"] = 'include "LEFT"\n'
    result = check_files(files, "main.galaxy")
    cycle, = [d for d in result["diagnostics"] if d["code"] == "include_cycle"]
    assert cycle["file"] == "shared.galaxy"
    assert "left.galaxy -> shared.galaxy -> left.galaxy" in cycle["message"]
    assert check_files(files, "unused.galaxy")["status"] == "failed"


def test_graph_links_forward_prototype_shadowing_and_unbound_call():
    files = {"lib.galaxy": "int value;\nvoid Update();\nvoid Update(){value += 1;}\n",
             "main.galaxy": 'include "lib"\nvoid Main(int value){value = 4; Update(); Missing();}\n'}
    rows = check_files(files, "main.galaxy", symbols=True)["symbols"]
    call, = [r for r in rows if r["role"] == "call" and r["name"] == "Update"]
    assert call["definition"]["line"] == 3
    write, = [r for r in rows if r["role"] == "write"]
    change, = [r for r in rows if r["role"] == "read_write"]
    assert write["target"] != change["target"]
    assert change["owner"] == call["target"]
    assert write["owner"] == call["owner"]
    assert not next(r for r in rows if r["name"] == "Missing")["bound"]
