"""Hold the dispatcher until the background graph job finishes."""
import json
import sys
from pathlib import Path
from .agent_bridge import runtime_base
from .dispatch import Dispatcher
from .errors import SC2Error


def main(target):
    dispatcher = Dispatcher(runtime_base() / "sc2", project_states=True)
    try:
        from .generation_context import resolve_context
        from .storage import digest
        source = Path(target).resolve()
        key = digest(str(source).casefold().encode())[:20]
        # Avoid reopening a live writable registration as read-only or losing its search roots.
        listing = dispatcher.call("sc2_project_list", {})["result"]
        if any(project["project_id"] == key for project in listing.get("projects", [])):
            result = {"ok": True, "result": {"project_id": key}}
        else:
            options = {"path": str(source), "writable": False}
            try:
                bound = resolve_context(source)
            except SC2Error as exc:
                if exc.code != "generation_context_missing":
                    raise
            else:
                options["generation_context"] = {
                    name: bound[name] for name in ("installation", "mods_dir", "campaigns_dir", "official_cache")
                    if bound.get(name) and Path(bound[name]).is_dir()
                }
            result = dispatcher.call("sc2_project_open", options)
        if result["ok"]:
            result = dispatcher.call("sc2_graph_prepare", {"project_id": result["result"]["project_id"]})
        print(json.dumps(result, ensure_ascii=True), flush=True)
        for service in dispatcher.services.values():
            service.jobs.shutdown(wait=True)
    except SC2Error as exc:
        print(json.dumps({"ok": False, "error": exc.as_dict()}, ensure_ascii=True), flush=True)
    finally:
        dispatcher.close()


if __name__ == "__main__":
    main(sys.argv[1])
