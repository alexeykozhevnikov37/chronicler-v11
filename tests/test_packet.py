from chronicler.brief import about_status, build_continuity_brief
from chronicler.calendar import WorldDate
from chronicler.call import run_agent_call
from chronicler.config import Limits
from chronicler.inbox import Inbox
from chronicler.index import Tombstone, build_index
from chronicler.packet import build_packet, call_summary, changed_domains, mechanical_findings
from chronicler.textio import dump_yaml, load_yaml
from tests.fakes import FakeClient, quiet_with, scripted_agent
from tests.test_call import ctx  # noqa: F401


def test_findings(world):
    g = world / "canon/general.md"
    g.write_text(g.read_text(encoding="utf-8").replace(
        "## Decrees\n", "## Decrees\n- [d-2] (about: karth) A fair each spring. (source: D-2) [until: 101-01-01]\n"
        "- [d-3] (about: ghost) Ghost law. (source: D-3)\n- [p-1] (about: karth) Pinned. (source: pin-T1)\n"),
        encoding="utf-8")
    ix = build_index(world)
    ix.tombstones["old-king"] = Tombstone("old-king", "Old King", [], "person", "factions", "lowlands",
                                          "died", "a king", "99-01-01", "_archive/factions/old-king.md")
    (world / "factions/karth.md").write_text((world / "factions/karth.md").read_text(encoding="utf-8")
                                             + "Heir of old-king.\n", encoding="utf-8")
    ib = Inbox()
    ib.add(1, "conflict", "factions", "effect", [], "100-01-01", "x", "t")
    ib.add(3, "continuity", "economy", "violation", [], "100-01-01", "x", "t")
    f = mechanical_findings(world, ix, ib, 4, WorldDate(110, 1, 1), Limits(), ["factions/karth.md"])
    assert f["expired"] == ["d-2"] and f["orphaned"] == ["d-3"] and f["pinned"] == ["p-1"]
    assert f["tombstone_mentions"] == [{"path": "factions/karth.md", "id": "old-king"}]
    assert [o["id"] for o in f["overdue"]] == ["req-T1-1"] and f["carried"] == ["req-T3-1"]


def test_packet_groups_calls(ctx):  # noqa: F811
    ctx.client = FakeClient(scripted_agent({"factions": quiet_with(
        headline="A new council.", report="Karth seats a council in 105.",
        log="[contradiction] the river was dry\nfine")}))
    rec = run_agent_call(ctx, "factions", {"mode": "tick", "mandatory": [{"id": "D-1"}]},
                         ["factions/karth.md"], [])
    s = load_yaml(dump_yaml(call_summary(rec)))
    p = build_packet(repo=ctx.repo, cfg=ctx.cfg, world=ctx.cfg.repo / ctx.cfg.world_rel, pass_id="T1",
                     period={"from": "100-01-02", "to": "110-01-01"},
                     mandatory=[{"id": "D-1", "text": "Ban.", "kind": "instant"}], calls=[s], inbox=ctx.inbox,
                     index=ctx.index, tick=1, today=WorldDate(110, 1, 1))
    assert list(p) == ["pass", "period", "mandatory", "calls", "pending", "index", "findings"]
    assert p["mandatory"] == [{"id": "D-1", "text": "Ban.", "kind": "instant"}]
    c = p["calls"][0]
    assert c["headline"] == "A new council." and c["report"] == "Karth seats a council in 105."
    assert "events" not in c
    assert c["mandatory"] == ["D-1"] and c["tagged_log"] == ["[contradiction] the river was dry"]
    assert "factions/karth.md" in c["diff"]
    assert {r["id"] for r in p["index"]["records"]} == {"karth", "karth-city"}
    assert changed_domains([s]) == ["factions"] and s["commit"] == rec.commit


def test_continuity_briefs(world):
    ix = build_index(world)
    b = build_continuity_brief("preflight", world_notes="", text="Velm falls.", kind="instant",
                               about=about_status(ix, ["velm", "nowhere"]), date="110-01-01")
    assert list(b) == ["mode", "text", "kind", "about", "date", "world_notes"]
    assert b["about"] == [{"id": "velm", "status": "active"}, {"id": "nowhere", "status": "unknown"}]
    q = build_continuity_brief("preflight", world_notes="", text="Velm.", kind="answer", question="Who rules?")
    assert list(q) == ["mode", "text", "kind", "question", "about", "date", "world_notes"]
    assert q["question"] == "Who rules?"
    assert build_continuity_brief("audit", world_notes="n", packet={"pass": "T1"}) == \
        {"mode": "audit", "pass": "T1", "world_notes": "n"}


def _tomb(i):
    return Tombstone(i, i.title(), [], "person", "factions", "lowlands", "died", "gone", "99-01-01",
                     f"_archive/factions/{i}.md")


def test_index_slice_tombstones_and_errors(ctx):  # noqa: F811
    world = ctx.cfg.repo / ctx.cfg.world_rel
    ix = build_index(world)
    ix.tombstones["t-link"], ix.tombstones["t-ref"] = _tomb("t-link"), _tomb("t-ref")
    ix.active["karth"].links.append({"to": "t-link", "rel": "x", "since": "1-01-01"})
    k = world / "factions/karth.md"
    k.write_text(k.read_text(encoding="utf-8").replace("refs: []", "refs:\n- to: t-ref\n  rel: old"),
                 encoding="utf-8")
    s = {"role": "factions", "merged": ["factions/karth.md"], "commit": None}
    p = _packet(ctx, ix, [_summary(**s)])
    assert [t["id"] for t in p["index"]["tombstones"]] == ["t-link", "t-ref"]
    assert "errors" not in p["index"]
    k.write_text("not an entity", encoding="utf-8")
    p = _packet(ctx, ix, [_summary(**s)])
    assert p["index"]["errors"][0]["path"] == "factions/karth.md"
    assert {r["id"] for r in p["index"]["records"]} == {"karth", "karth-city"}


def _summary(role, merged, commit, name="n"):
    return {"name": name, "role": role, "mode": "tick", "period": None, "mandatory": [], "headline": "", "report": "",
            "inquiries": [], "tagged_log": [], "shared_proposals": [], "read_log": [],
            "merged": merged, "base": "", "commit": commit}


def _packet(ctx, ix, calls):
    return build_packet(repo=ctx.repo, cfg=ctx.cfg, world=ctx.cfg.repo / ctx.cfg.world_rel,
                        pass_id="T1", period=None, mandatory=[], calls=calls, inbox=ctx.inbox, index=ix, tick=1,
                        today=WorldDate(110, 1, 1))


def test_packet_calls_pending_and_ordering(ctx):  # noqa: F811
    ctx.inbox.add(1, "conflict", "factions", "effect", ["karth"], "100-01-01", "x", "Do it.")
    calls = [_summary("factions", ["factions/karth.md"], None, "a"),
             _summary("continuity", [], None, "b"), _summary("economy", ["x"], None, "c"),
             _summary("culture", [], None, "d")]
    assert changed_domains(calls) == ["economy", "factions"]
    p = _packet(ctx, ctx.index, calls)
    assert [c["name"] for c in p["calls"]] == ["a", "c", "d"]
    assert all(c["diff"] == "" for c in p["calls"])
    assert p["pending"] == [{"id": "req-T1-1", "from": "conflict", "to": "factions", "kind": "effect",
                             "about": ["karth"], "when": "100-01-01", "text": "Do it."}]


def test_about_status_ended_and_tombstone(world):
    ix = build_index(world)
    ix.active["velm"].status = "ended"
    ix.tombstones["old-king"] = _tomb("old-king")
    assert about_status(ix, ["velm", "old-king", "karth"]) == [
        {"id": "velm", "status": "ended"}, {"id": "old-king", "status": "tombstone"},
        {"id": "karth", "status": "active"}]


def test_packet_diff_paths_have_no_leading_slash(ctx, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(ctx.repo, 'commit_diff', lambda sha, paths: seen.append(list(paths)) or '')
    ctx.client = FakeClient(scripted_agent({'factions': quiet_with()}))
    rec = run_agent_call(ctx, 'factions', {'mode': 'tick', 'mandatory': []}, ['factions/karth.md'], [])
    s = load_yaml(dump_yaml(call_summary(rec)))
    build_packet(repo=ctx.repo, cfg=ctx.cfg, world=ctx.cfg.repo / ctx.cfg.world_rel, pass_id='T1',
                 period=None, mandatory=[], calls=[s], inbox=ctx.inbox, index=ctx.index, tick=1,
                 today=WorldDate(110, 1, 1))
    assert seen and all(not p.startswith('/') for p in seen[0]) and 'factions' in seen[0] and 'technology' in seen[0]


def test_observations_do_not_make_a_domain_changed():
    calls = [_summary("economy", ["observations/economy.md"], None, "a"),
             _summary("factions", ["observations/factions.md", "factions/karth.md"], None, "b")]
    assert changed_domains(calls) == ["factions"]


def test_mechanical_findings_skip_observations(world):
    from chronicler.textio import write_text
    write_text(world / "observations" / "economy.md", "The following observations are true on 100-01-01.\n\n- karth-city grows.\n")
    ix = build_index(world)
    ix.tombstones["karth-city"] = _tomb("karth-city")
    out = mechanical_findings(world, ix, Inbox(), 1, WorldDate(110, 1, 1), Limits(), ["observations/economy.md"])
    assert out["tombstone_mentions"] == []
