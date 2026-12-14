import json

from src.messages import ABANDONED, MessageLog, Part


def test_round_trip(tmp_path):
    log = MessageLog(tmp_path / "m.jsonl")
    m = log.add("observe", "Observe: 23 years", after=1)
    m.prompts.append(2); m.parts.append(Part("narrative", 2, "Time passed.")); m.state = "done"
    log.save()
    again = MessageLog(tmp_path / "m.jsonl")
    assert again.items == log.items and again.last().parts[0].text == "Time passed."
    assert len((tmp_path / "m.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    assert json.loads((tmp_path / "m.jsonl").read_text(encoding="utf-8"))["kind"] == "observe"
    assert MessageLog(tmp_path / "missing.jsonl").items == []


def test_prune_drops_the_first_dead_message_and_every_later_one(tmp_path):
    path = tmp_path / "m.jsonl"
    log = MessageLog(path)
    a = log.add("observe", "Observe: 10 years", after=1); a.prompts = [2]; a.state = "done"
    b = log.add("observe", "Observe: 1 year", after=2); b.prompts = [3]; b.state = "done"
    c = log.add("explore", "Who rules?", after=3); c.state = "done"
    log.prune([1, 2])
    assert [m.id for m in log.items] == [a.id] and a.prompts == [2]
    assert [m.id for m in MessageLog(path).items] == [a.id]


def test_prune_promptless_message_follows_after(tmp_path):
    log = MessageLog(tmp_path / "m.jsonl")
    a = log.add("observe", "Observe: 1 year", after=1); a.prompts = [2]; a.state = "done"
    e = log.add("explore", "Who rules?", after=2); e.state = "done"
    log.prune([1, 2])
    assert [m.id for m in log.items] == [a.id, e.id]
    log.prune([1])
    assert log.items == []
    assert MessageLog(tmp_path / "m.jsonl").items == []


def test_prune_promptless_after_none_is_kept(tmp_path):
    log = MessageLog(tmp_path / "m.jsonl")
    e = log.add("explore", "Who?", after=None); e.state = "done"
    log.prune([])
    assert log.items == [e]


def test_abandon_running(tmp_path):
    path = tmp_path / "m.jsonl"
    log = MessageLog(path)
    m = log.add("intervene", "The king dies.", after=1)
    m.parts = [Part("block", block={"kind": "inquiry"})]
    done = log.add("observe", "b", after=1); done.state = "done"; done.parts = [Part("text", None, "keep")]
    log.prune([1])
    assert m.state == "running"
    log.abandon_running()
    again = MessageLog(path)
    assert [x.state for x in again.items] == ["abandoned", "done"]
    assert [(p.type, p.text) for p in again.items[0].parts] == [("failure", ABANDONED)]
    assert again.items[1].parts[0].text == "keep"
