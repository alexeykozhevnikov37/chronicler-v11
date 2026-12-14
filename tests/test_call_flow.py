from chronicler.calendar import Calendar, Period, WorldDate
from chronicler.config import Limits
from chronicler.dossier import build_dossier
from chronicler.entity import parse_entity, dump_entity
from chronicler.index import build_index, write_index
from chronicler.lint import lint_call, passing_files
from chronicler.tools import ToolBox, minimal_set
from tests.fakes import observations_entry

W = ""
CAL = Calendar([(f"M{i:02d}", 30) for i in range(1, 13)], [])

def test_one_call_from_branch_to_master(repo):
    L = Limits(); main_w, agent_w = repo.main / W, repo.agent / W
    period = Period(WorldDate(100, 1, 1), WorldDate(110, 1, 1))
    index = build_index(main_w)
    d = build_dossier("factions", index, CAL, period.start, L, seeds=[], regions=[], recently_changed=[], listed=[], last_reads=[])
    own = [i.path for i in d.own]

    repo.start_call("T1-6-factions")
    box = ToolBox("factions", agent_w, minimal_set("factions", own, d.foreign_paths), "tick", L)
    files = box.read_necessary_files()
    box.read_files(["population/karth-city.md"])                     # an extra read
    for path in own:                                                # the "agent" brings each file current
        e = parse_entity(files[path], path); e.as_of = str(period.end)
        box.write_files([{"path": path, "content": dump_entity(e)}])
    box.write_files([observations_entry("factions", str(period.end))])
    repo.commit_call("factions call")

    changed = [p.removeprefix(W) for p in repo.changed_files("T1-6-factions")]
    errs = lint_call("factions", "tick", main_w, agent_w, changed, index, L, period=period, dossier_own=own)
    assert errs == [] and sorted(passing_files(changed, errs)) == sorted(own + ["observations/factions.md"])

    repo.merge_call("T1-6-factions", "[testia] T1 110-01-01 | Factions: quiet decade.")
    repo.finish_call("T1-6-factions")
    ix = build_index(main_w); write_index(main_w, ix); repo.commit_main("[testia] T1 index")
    assert all(ix.active[i.id].as_of == "110-01-01" for i in d.own)
    assert [r.path for r in box.read_log] == ["population/karth-city.md"]
    assert repo.call_branches() == [] and repo.head("master") == repo.head()
