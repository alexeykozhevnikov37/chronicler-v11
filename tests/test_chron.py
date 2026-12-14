import logging
import threading

import pytest
import yaml

from src.chron import ChronEnv, ask, parse_answer
from src.config import DEFAULT_EFFORT, DEFAULT_MODELS, Limits
from src.runner import CallFailed, Stopped
from tests.fakes import FakeClient, final, response, text

SCHEMA = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"],
          "additionalProperties": False}
ATTEMPTS = 1 + Limits().answer_corrections


@pytest.fixture
def events():
    return []


@pytest.fixture
def env(prompts, events):
    return ChronEnv(FakeClient([final({"x": 1})]), DEFAULT_MODELS, DEFAULT_EFFORT, prompts, Limits(), events.append,
                    threading.Event().is_set, [], "SI")


def invalid(kw):
    return response(text("not json"))


def test_ask_returns_the_answer_and_records_the_call(env):
    assert ask(env, "span", {"q": 1}, SCHEMA) == {"x": 1}
    sent, = env.client.calls
    assert sent["model"] == DEFAULT_MODELS["span"] and sent["output_config"]["effort"] == "low"
    assert sent["output_config"]["format"]["schema"] == SCHEMA and "tools" not in sent
    assert [b["text"] for b in sent["system"]] == ["UNITS=SI\n\nKIND=span\n"]
    content = sent["messages"][0]["content"]
    assert content.startswith("Your input:\n\n```yaml\n") and content.endswith("```\n")
    assert yaml.safe_load(content.split("```yaml\n")[1].split("```")[0]) == {"q": 1}
    entry, = env.call_log
    assert set(entry) == {"kind", "started", "seconds", "model_seconds", "usage", "tools"}
    assert entry["kind"] == "span" and entry["started"] and entry["seconds"] >= 0 and entry["model_seconds"] >= 0
    assert entry["usage"] == {"input": 0, "output": 0} and entry["tools"] == {}


def test_invalid_answer_is_sent_back_then_accepted(env):
    env.client = FakeClient([final({"x": "no"}), final({"x": -1}), final({"x": 3})])
    out = ask(env, "span", {}, SCHEMA, check=lambda d: [] if d["x"] > 0 else ["x: positive"])
    assert out == {"x": 3} and len(env.call_log) == 1
    second, third = (c["messages"][-1]["content"] for c in env.client.calls[1:])
    assert "- x: 'no' is not of type 'integer'" in second and "- x: positive" in third


def test_three_invalid_answers_fail_and_the_call_runs_once_more(env, caplog):
    env.client = FakeClient(invalid)
    with caplog.at_level(logging.WARNING, logger="chronicler"):
        with pytest.raises(CallFailed) as e:
            ask(env, "span", {}, SCHEMA)
    assert e.value.reason == "invalid_answer" and "invalid JSON" in e.value.detail
    assert len(env.client.calls) == 2 * ATTEMPTS and len(env.call_log) == 2
    assert [len(c["messages"]) for c in env.client.calls] == 2 * [1, 3, 5]
    assert all(c["failed"] == "invalid_answer" and c["failed_detail"] for c in env.call_log)
    assert sum("invalid answer" in r.getMessage() for r in caplog.records) == 2 * ATTEMPTS


def test_a_failed_call_that_then_works_returns_the_answer(env):
    env.client = FakeClient([response(stop="refusal"), final({"x": 2})])
    assert ask(env, "intake", {}, SCHEMA) == {"x": 2}
    assert [c.get("failed") for c in env.call_log] == ["refusal", None]


def test_stopped_is_not_retried(env):
    stop = threading.Event()
    stop.set()
    env.stop = stop.is_set
    with pytest.raises(Stopped):
        ask(env, "span", {}, SCHEMA)
    assert env.client.calls == [] and [c["failed"] for c in env.call_log] == ["stopped"]


def test_unexpected_exception_is_recorded_and_not_retried(env):
    env.client = FakeClient(lambda kw: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        ask(env, "span", {}, SCHEMA)
    assert [c["failed"] for c in env.call_log] == ["ZeroDivisionError"]


def test_progress_event(env, events):
    env.client = FakeClient([response(stop="refusal"), final({"x": 1})])
    ask(env, "span", {}, SCHEMA)
    assert events == [{"kind": "call", "call": "span"}]


def test_image_block(env):
    ask(env, "genesis-sheet", {}, SCHEMA, images=[("image/png", b"\x89PNG")])
    blocks = env.client.calls[0]["messages"][0]["content"]
    assert blocks[0]["type"] == "text" and blocks[1]["type"] == "image"
    assert blocks[1]["source"] == {"type": "base64", "media_type": "image/png", "data": "iVBORw=="}


def test_parse_answer():
    assert parse_answer(' {"x": 1}\n', SCHEMA) == ({"x": 1}, [])
    assert parse_answer("[1]", SCHEMA) == (None, ["the answer must be a JSON object"])
    data, errors = parse_answer("{", SCHEMA)
    assert data is None and errors[0].startswith("invalid JSON")
    assert parse_answer("{}", SCHEMA)[1] == ["(answer): 'x' is a required property"]
    assert parse_answer('{"x": 0}', SCHEMA, lambda d: ["x: positive"]) == ({"x": 0}, ["x: positive"])
    assert parse_answer("{}", SCHEMA, lambda d: d["x"])[1] == ["(answer): 'x' is a required property"]
