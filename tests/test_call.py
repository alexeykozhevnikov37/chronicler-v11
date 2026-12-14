import dataclasses
import json
import logging

import pytest

from src.blocks import Choice
from src.calendar import Calendar, parse_date
from src.call import run_world_call
from src.config import Limits
from src.inputs import world_block
from src.runner import CallFailed, Stopped
from src.tools import WorldTools
from tests.fakes import FakeClient, final, response, text, tool

L = Limits()
CAL = Calendar([(f"M{i:02d}", 30) for i in range(1, 13)], [])
TODAY = parse_date("100-06-30")
STEP_SCHEMA_STUB = {"type": "object", "properties": {"headline": {"type": "string"}},
                    "required": ["headline"], "additionalProperties": False}
ANSWER = {"headline": "A quiet year"}
CURRENT = "Current as of 100-06-30.\n"
ASK = {"boundary": "b-01", "brief": "Ships sail west. What do they find?",
       "options": ["An empty ocean.", "A second continent.", "The fleet turns back and the west stays unknown."]}


class Asker:
    def __init__(self):
        self.blocks = []

    def __call__(self, block):
        self.blocks.append(block)
        return Choice(3, block.options[1])


def use(name, args, id="a"):
    return response(tool(name, args, id), stop="tool_use")


def write():
    return use("write_files", {"files": [{"path": "current.md", "content": CURRENT}]}, "w")


def done():
    return final(ANSWER)


def run(app, responses, *, lint=lambda a, t: [], reset=lambda: None, asker=None, make_input=None,
        check=lambda a: [], images=()):
    app.client = FakeClient(responses)
    asker = asker or Asker()
    return run_world_call(
        app, "step",
        make_tools=lambda s: WorldTools(app.world, "step", app.limits, CAL, TODAY, 2, settled=s, ask_user=asker),
        make_input=make_input or (lambda s: "INPUT " + json.dumps(s)),
        schema=STEP_SCHEMA_STUB, check=check, lint=lint, reset=reset, images=images)


def limit(app, **limits):
    app.cfg = dataclasses.replace(app.cfg, limits=Limits(**limits))


def test_app_properties(app):
    assert app.world == app.cfg.repo and app.local_dir == app.repo.local_dir and app.limits == L
    assert len(app.calendar.months) == 12
    env = app.env
    assert env.models == app.cfg.models and env.call_log is app.call_log and env.units == app.cfg.units
    assert env.stop() is False
    app.stop.set()
    assert env.stop() is True


def test_happy_path_returns_answer_and_tools(app):
    answer, tools = run(app, [write(), done()])
    assert answer == ANSWER and tools.written == ["current.md"]
    entry, = app.call_log
    assert entry["kind"] == "step" and entry["written"] == ["current.md"] and entry["tools"] == {"write_files": 1}
    assert entry["history_read"] == [] and entry["history_added"] == 0 and entry["errors"] == []
    assert "failed" not in entry and entry["started"] and entry["seconds"] >= 0 and entry["model_seconds"] >= 0
    assert entry["usage"] == {"input": 0, "output": 0}


def test_request_of_the_call(app):
    run(app, [done()])
    sent, = app.client.calls
    assert sent["model"] == app.cfg.models["step"] and sent["output_config"]["effort"] == app.cfg.effort["step"]
    assert [b["text"] for b in sent["system"]] == ["UNITS=SI\n\nKIND=step\n", world_block(app.world)]
    assert sent["max_tokens"] == L.world_max_tokens
    assert sent["messages"][0]["content"] == 'INPUT {"inquiries": [], "clarification": null}'


def test_images_follow_the_input_text(app):
    run(app, [done()], make_input=lambda s: "INPUT", images=[("image/png", b"abc")])
    assert app.client.calls[0]["messages"][0]["content"] == [
        {"type": "text", "text": "INPUT"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "YWJj"}}]


def test_invalid_answer_twice_then_valid(app):
    check = lambda a: [] if a["headline"] == ANSWER["headline"] else ["headline: wrong"]
    answer, _ = run(app, [response(text("not json")), final({"headline": "x"}), done()], check=check)
    assert answer == ANSWER and len(app.client.calls) == 3
    entry, = app.call_log
    assert len(entry["errors"]) == 2 and "invalid JSON" in entry["errors"][0]
    assert entry["errors"][1] == "headline: wrong"
    assert "- headline: wrong" in app.client.calls[2]["messages"][-1]["content"]


def test_corrections_are_counted_over_the_whole_run(app):
    """A lint revision does not give the answer new corrections."""
    bad = response(text("not json"))
    lint_errors = [["current.md: wrong date"]]
    limit(app, call_retries=0)
    with pytest.raises(CallFailed) as e:
        run(app, [bad, done(), bad, bad], lint=lambda a, t: lint_errors.pop() if lint_errors else [])
    assert e.value.reason == "invalid_answer" and len(app.client.calls) == 1 + L.answer_corrections + 1
    assert app.call_log[0]["failed"] == "invalid_answer"


def test_lint_errors_continue_the_same_conversation(app):
    lint_errors = [["current.md: wrong date"]]
    answer, _ = run(app, [done(), done()], lint=lambda a, t: lint_errors.pop() if lint_errors else [])
    assert answer == ANSWER
    first, second = app.client.calls
    assert second["messages"][0] == first["messages"][0] and len(second["messages"]) == 3
    sent = second["messages"][-1]["content"]
    assert sent.startswith("The files have these problems. Fix them with your tools, then return the whole JSON "
                           "answer again:")
    assert "- current.md: wrong date" in sent
    entry, = app.call_log
    assert entry["errors"] == ["current.md: wrong date"]


def test_fourth_lint_failure_fails_the_run_and_the_call_runs_again(app, caplog):
    resets, events = [], []
    app.progress = events.append
    with caplog.at_level(logging.WARNING, logger="chronicler"):
        with pytest.raises(CallFailed) as e:
            run(app, lambda kw: done(), lint=lambda a, t: ["current.md: wrong date"],
                reset=lambda: resets.append(len(app.client.calls)))
    per_run = L.lint_revisions + 1
    assert e.value.reason == "lint" and resets == [per_run] and len(app.client.calls) == 2 * per_run
    assert [c["failed"] for c in app.call_log] == ["lint", "lint"]
    assert all(c["errors"] == per_run * ["current.md: wrong date"] for c in app.call_log)
    assert events.count({"kind": "phase", "phase": "lint"}) == 2 * L.lint_revisions
    assert sum("current.md: wrong date" in r.getMessage() for r in caplog.records
               if "invalid tree" in r.getMessage()) == 2 * per_run


def test_second_run_carries_settled_inquiries_and_refuses_the_boundary(app):
    limit(app, max_turns=2)
    asker, given = Asker(), []

    def make_input(settled):
        given.append(json.loads(json.dumps(settled)))
        return "INPUT"

    answer, tools = run(app, [use("ask_user", ASK), use("list_files", {"folder": "knowledge"}),
                              use("ask_user", ASK), done()], asker=asker, make_input=make_input)
    assert answer == ANSWER and len(asker.blocks) == 1
    assert [c.get("failed") for c in app.call_log] == ["turn_limit", None]
    assert given[0] == {"inquiries": [], "clarification": None}
    inquiry, = given[1]["inquiries"]
    assert inquiry["boundary"] == "b-01" and inquiry["choice"] == "2" and inquiry["text"] == ASK["options"][1]
    refused, = app.client.calls[3]["messages"][-1]["content"]
    assert refused["is_error"] and "already asked" in refused["content"]
    assert tools.settled_now()["inquiries"] == [inquiry]


def test_stopped_propagates_without_retry(app):
    resets = []

    def responder(kw):
        app.stop.set()
        return use("list_files", {"folder": "knowledge"})

    with pytest.raises(Stopped):
        run(app, responder, reset=lambda: resets.append(1))
    assert not resets and len(app.client.calls) == 1
    entry, = app.call_log
    assert entry["failed"] == "stopped"


def test_progress_events_in_order(app):
    events = []
    app.progress = events.append
    run(app, [use("read_files", {"paths": ["current.md"]}), write(), done()])
    assert events == [
        {"kind": "call", "call": "step"},
        {"kind": "tool", "tool": "read_files", "paths": ["current.md"]},
        {"kind": "tool", "tool": "write_files", "paths": ["current.md"]},
        {"kind": "phase", "phase": "saving"},
    ]


def test_answered_follows_the_users_reply_only(app):
    events, asker = [], Asker()
    app.progress = events.append

    def asking(block):
        events.append("asked")
        return asker(block)

    run(app, [use("ask_user", ASK), use("ask_user", ASK), done()], asker=asking)
    ask_event = {"kind": "tool", "tool": "ask_user", "paths": []}
    assert events[1:-1] == [ask_event, "asked", {"kind": "phase", "phase": "answered"}, ask_event]


def test_reads_of_a_failed_run_are_not_in_the_returned_tools(app):
    limit(app, max_turns=2)
    read = lambda: use("history_read", {"ids": ["h-000001"]})
    _, tools = run(app, [read(), use("list_files", {"folder": "knowledge"}), done()])
    assert tools.reads == []
    assert [c["history_read"] for c in app.call_log] == [["h-000001"], []]
