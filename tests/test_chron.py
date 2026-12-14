import pytest

from chronicler.chron import KINDS, ask, context, prompt_path
from chronicler.config import PROMPTS_DIR
from chronicler.runner import CallFailed
from chronicler.state import load_state, save_state
from tests.fakes import FakeClient, chron_json, payload_of, scripted_agent

SCHEMA = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"],
          "additionalProperties": False}


def test_ask_validates_corrects_and_logs(app):
    app.client = FakeClient(scripted_agent({"chronicler:span": lambda kw: [chron_json({"x": "no"}),
                                                                           chron_json({"x": 3})]}))
    events = []
    app.progress = events.append
    out = ask(app.env, "span", {"q": 1}, SCHEMA, check=lambda d: [] if d["x"] > 0 else ["x: positive"])
    assert out == {"x": 3} and events == [{"kind": "chronicler", "call": "span"}]
    first = app.client.calls[0]
    assert first["output_config"]["format"]["schema"] == SCHEMA and "tools" not in first
    assert payload_of(first) == {"q": 1} and app.call_log[-1]["call"] == "span"
    entry = app.call_log[-1]
    assert entry["started"] and entry["seconds"] >= 0 and entry["model_seconds"] >= 0
    assert set(entry["usage"]) == {"input", "output"} and "failed" not in entry


def test_ask_passes_max_tokens(app):
    from chronicler.config import Limits

    app.client = FakeClient(scripted_agent({"chronicler:span": lambda kw: [chron_json({"x": 1}), chron_json({"x": 1})]}))
    ask(app.env, "span", {}, SCHEMA, max_tokens=32000)
    ask(app.env, "span", {}, SCHEMA)
    assert [c["max_tokens"] for c in app.client.calls] == [32000, Limits().max_tokens]


def test_ask_with_a_role_shows_that_agent_as_working(app):
    app.client = FakeClient(scripted_agent({"chronicler:genesis-economy": lambda kw: [chron_json({"x": 1})]}))
    events = []
    app.progress = events.append
    ask(app.env, "genesis-economy", {}, SCHEMA, role="economy")
    assert events == [{"kind": "agent", "role": "economy", "mode": "genesis"}]


def test_stopped_passes_through_and_is_logged(app):
    from chronicler.runner import Stopped

    app.client = FakeClient(scripted_agent({"chronicler:span": lambda kw: [chron_json({"x": 1})]}))
    app.stop.set()
    with pytest.raises(Stopped):
        ask(app.env, "span", {}, SCHEMA)
    assert app.call_log[-1]["failed"] == "stopped" and app.client.calls == []


def test_ask_fails_after_correction(app):
    app.client = FakeClient(scripted_agent({"chronicler:span": lambda kw: [chron_json({}) for _ in range(app.env.limits.report_corrections + 1)]}))
    with pytest.raises(CallFailed):
        ask(app.env, "span", {}, SCHEMA)
    assert app.call_log[-1]["failed"] == "invalid_report"


def test_ask_failure_keeps_the_validation_errors(app):
    app.client = FakeClient(scripted_agent({"chronicler:span": lambda kw: [chron_json({}) for _ in range(app.env.limits.report_corrections + 1)]}))
    with pytest.raises(CallFailed):
        ask(app.env, "span", {}, SCHEMA)
    assert app.call_log[-1]["failed_detail"]


def test_ask_logs_every_invalid_answer(app, caplog):
    app.client = FakeClient(scripted_agent({"chronicler:span": lambda kw: [chron_json({}) for _ in range(app.env.limits.report_corrections + 1)]}))
    with caplog.at_level("WARNING", logger="chronicler"):
        with pytest.raises(CallFailed):
            ask(app.env, "span", {}, SCHEMA)
    assert sum("invalid answer" in r.getMessage() for r in caplog.records) == app.env.limits.report_corrections + 1


def test_image_block(app):
    app.client = FakeClient(scripted_agent({"chronicler:genesis-turn": lambda kw: [chron_json({"x": 1})]}))
    ask(app.env, "genesis-turn", {}, SCHEMA, images=[("image/png", b"\x89PNG")])
    blocks = app.client.calls[0]["messages"][0]["content"]
    assert blocks[1]["type"] == "image" and blocks[1]["source"]["media_type"] == "image/png"


def test_context_has_no_pause(app):
    s = load_state(app.main_world); s.paused = {"inquiry": {"question": "q"}}; save_state(app.main_world, s)
    c = context(app.main_world)
    assert "paused" not in c["state"] and c["world"]["name"] == "Testia"


def test_prompts_exist():
    for k in KINDS:
        text = prompt_path(PROMPTS_DIR, k).read_text(encoding="utf-8")
        assert text.endswith("\n") and text.startswith("# Chronicler") and "Placeholder" not in text


def test_roll_tool_validates_and_stays_in_range():
    import random

    from chronicler.tools import RollTool, ToolError

    r = RollTool(random.Random(1))
    assert all(2 <= int(r.roll_rnd(2, 6)) <= 6 for _ in range(50)) and r.roll_rnd(4, 4) == "4"
    for a, b in ((3, 2), (1.5, 2), ("1", 2), (True, 2), (None, 2)):
        with pytest.raises(ToolError):
            r.roll_rnd(a, b)


def test_roll_tool_loop(app):
    import random

    from chronicler.tools import RollTool
    from tests.fakes import response, text, tool

    def script(kw):
        if len(kw["messages"]) == 1:
            return response(tool("roll_rnd", {"a": 5, "b": 5}, "t1"), stop="tool_use")
        return response(text('{"x": 1}'))

    app.client = FakeClient(script)
    out = ask(app.env, "span", {}, SCHEMA, roll=RollTool(random.Random(0)))
    first, second = app.client.calls
    assert out == {"x": 1} and [t["name"] for t in first["tools"]] == ["roll_rnd"]
    assert second["messages"][-1]["content"][0]["content"] == "5"
    assert app.call_log[-1]["tools"] == {"roll_rnd": 1}


@pytest.mark.parametrize("kind,model", [("span", "claude-haiku-5-5"), ("intake", "claude-haiku-5-5"),
                                        ("explore_answer", "claude-haiku-5-5"), ("chronicle", "claude-sonnet-5-5")])
def test_ask_uses_the_model_of_its_kind(app, kind, model):
    app.client = FakeClient(scripted_agent({f"chronicler:{kind}": lambda kw: [chron_json({"x": 1})]}))
    ask(app.env, kind, {"q": 1}, SCHEMA)
    assert app.client.calls[0]["model"] == model


def test_unexpected_exception_is_logged_as_failed(app):
    app.client = FakeClient(scripted_agent({"chronicler:span": lambda kw: 1 / 0}))
    with pytest.raises(ZeroDivisionError):
        ask(app.env, "span", {}, SCHEMA)
    assert app.call_log[-1]["failed"] == "ZeroDivisionError"


def test_guideline_goes_into_the_first_message_not_the_system_prompt(app):
    app.client = FakeClient(scripted_agent({"chronicler:span": lambda kw: [chron_json({"x": 1})]}))
    ask(app.env, "span", {"q": 1}, SCHEMA, guideline="Sing it.\n")
    call = app.client.calls[0]
    assert call["messages"][0]["content"].startswith("Tone guideline:\n\nSing it.\n\nYour input:")
    assert "Sing it" not in call["system"][0]["text"]
