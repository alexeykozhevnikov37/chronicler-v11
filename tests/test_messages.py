import json

from chronicler.messages import ABANDONED, MessageLog, Part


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


def test_prune_undo_answer_and_pause(tmp_path):
    log = MessageLog(tmp_path / "m.jsonl")
    a = log.add("observe", "Observe: 10 years", after=1)
    a.prompts = [2, 3]
    a.parts = [Part("block", 2, block={"kind": "inquiry"}, chosen={"option": 1, "text": "Clans.", "prompt": 3}),
               Part("narrative", 3, "Ten years.")]
    a.state = "done"
    b = log.add("explore", "Who rules?", after=3); b.state = "done"
    log.prune([1, 2])                                  # the answer, P-0003, was undone
    assert [m.id for m in log.items] == [a.id] and a.prompts == [2] and a.state == "paused"
    assert a.parts[0].chosen is None and len(a.parts) == 1
    log.prune([1])                                     # the pause, P-0002, was undone
    assert log.items == []


def test_prune_promptless_message_follows_after(tmp_path):
    log = MessageLog(tmp_path / "m.jsonl")
    a = log.add("observe", "Observe: 1 year", after=1); a.prompts = [2]; a.state = "done"
    e = log.add("explore", "Who rules?", after=2); e.state = "done"
    log.prune([1, 2])
    assert [m.id for m in log.items] == [a.id, e.id]
    log.prune([1])
    assert log.items == []
    assert MessageLog(tmp_path / "m.jsonl").items == []


def test_abandon_running(tmp_path):
    log = MessageLog(tmp_path / "m.jsonl")
    log.add("intervene", "The king dies.", after=1)
    log.abandon_running()
    assert log.last().state == "abandoned" and log.last().parts[0].text == ABANDONED


def _confirm(kind="confirm"):
    return Part("block", None, block={"kind": kind})


def test_prune_then_abandon_running_confirmation(tmp_path):
    path = tmp_path / "m.jsonl"
    log = MessageLog(path)
    m = log.add("intervene", "The king dies.", after=1)
    m.parts = [Part("note", None, "Checking."), _confirm()]
    log.prune([1])
    assert m.state == "running"
    log.abandon_running()
    again = MessageLog(path)
    assert again.last().state == "abandoned"
    assert [(p.type, p.text) for p in again.last().parts] == [("failure", ABANDONED)]


def test_prune_pauses_only_inquiry_and_keeps_states(tmp_path):
    path = tmp_path / "m.jsonl"
    log = MessageLog(path)
    a = log.add("intervene", "x", after=1); a.state = "done"; a.parts = [_confirm()]
    b = log.add("intervene", "y", after=1); b.state = "failed"; b.parts = [_confirm("cap")]
    c = log.add("observe", "z", after=1); c.prompts = [2]; c.state = "done"
    c.parts = [Part("block", 2, block={"kind": "inquiry"}, chosen={"option": 1, "text": "t", "prompt": 2})]
    log.prune([1, 2])
    assert [m.state for m in log.items] == ["done", "failed", "done"]
    assert c.parts[0].chosen is not None
    log.abandon_running()
    assert [m.state for m in MessageLog(path).items] == ["done", "failed", "done"]


def test_abandon_running_leaves_paused_and_done(tmp_path):
    log = MessageLog(tmp_path / "m.jsonl")
    a = log.add("observe", "a", after=1); a.state = "paused"; a.parts = [Part("text", None, "keep")]
    b = log.add("observe", "b", after=1); b.state = "done"
    log.abandon_running()
    assert [m.state for m in log.items] == ["paused", "done"] and a.parts[0].text == "keep"


def test_prune_promptless_after_none_is_kept(tmp_path):
    log = MessageLog(tmp_path / "m.jsonl")
    e = log.add("explore", "Who?", after=None); e.state = "done"
    log.prune([])
    assert log.items == [e]
