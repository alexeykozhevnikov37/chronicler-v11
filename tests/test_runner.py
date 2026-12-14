import copy
import json
import logging
from types import SimpleNamespace

import anthropic
import pytest

from src.calendar import Calendar, parse_date
from src.config import PROMPT_CACHE_TTL, Limits
from src.inputs import world_block
from src.logs import _logger
from src.prompts import compose_system
from src.runner import (CUT_OFF_REPORT, CUT_OFF_STUB, CUT_OFF_TOOL, WRITTEN_STUB, CallFailed, Conversation, Stopped,
                        Usage, make_client, retry_waits)
from src.tools import WorldTools
from tests.fakes import FakeClient, response, text, tool

CAL = Calendar([(f"M{i:02d}", 30) for i in range(1, 13)], [])
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
          "additionalProperties": False}
DONE = '{"ok": true}'
LANDS = "# Lands\nThe regions of Testia and their nature.\n\nKarth is a walled city.\n"


def step_tools(world, limits=None):
    return WorldTools(world, "step", limits or Limits(), CAL, parse_date("100-06-30"), 2)


def conversation(world, responder, limits=None, **kwargs):
    limits = limits or Limits()
    kwargs.setdefault("tools", step_tools(world, limits))
    return Conversation(FakeClient(responder), "m", "SYS", limits, **kwargs)


def final():
    return response(text(DONE))


def use(name, args, id="a", stop="tool_use"):
    return response(tool(name, args, id), stop=stop)


def results(conv, request=1):
    return conv.client.calls[request]["messages"][-1]["content"]


def write(path="knowledge/lands.md", content=LANDS):
    return {"files": [{"path": path, "content": content}]}


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    """The waits between the attempts of a request are recorded, not slept."""
    got = []
    monkeypatch.setattr("src.runner._sleep", got.append)
    return got


def http():
    """The HTTP library of the installed SDK."""
    return pytest.importorskip("httpx2" if hasattr(anthropic._base_client, "httpx2") else "httpx")


def no_connection():
    return anthropic.APIConnectionError(message="getaddrinfo failed", request=http().Request("POST", "https://api"))


def status_error(code):
    reply = http().Response(code, request=http().Request("POST", "https://api"))
    return anthropic.APIStatusError(f"status {code}", response=reply, body=None)


def failing(errors):
    """A responder that raises the errors in order and then answers."""
    left = list(errors)

    def responder(kw):
        if left:
            raise left.pop(0)
        return final()
    return responder


@pytest.fixture
def prompts_tools(world, prompts):
    return compose_system(prompts, "step", "SI"), world_block(world), step_tools(world)


@pytest.fixture
def records():
    got = []
    handler = logging.Handler()
    handler.emit = got.append
    level = _logger.level
    _logger.addHandler(handler)
    _logger.setLevel(logging.INFO)
    yield got
    _logger.removeHandler(handler)
    _logger.setLevel(level)


def messages_of(records, prefix):
    return [r.getMessage() for r in records if r.getMessage().startswith(prefix)]


def test_request_has_three_cache_breakpoints(prompts_tools):
    system, block, tools = prompts_tools
    client = FakeClient([final()])
    Conversation(client, "m", system, Limits(), tools=tools, world_context=block).ask("Go.", SCHEMA)
    kwargs = client.calls[0]
    assert [b["text"] for b in kwargs["system"]] == [system, block]
    assert all(b["cache_control"] == {"type": "ephemeral", "ttl": "1h"} for b in kwargs["system"])
    assert PROMPT_CACHE_TTL == "1h" and kwargs["cache_control"] == {"type": "ephemeral"}
    assert kwargs["tools"] == tools.schemas() and "tool_choice" not in kwargs
    assert kwargs["messages"] == [{"role": "user", "content": "Go."}]
    assert kwargs["max_tokens"] == Limits().max_tokens


def test_without_tools_and_world_context(world):
    client = FakeClient([final()])
    Conversation(client, "m", "SYS", Limits(), max_tokens=123).ask("Go.", SCHEMA)
    kwargs = client.calls[0]
    assert "tools" not in kwargs and len(kwargs["system"]) == 1 and kwargs["max_tokens"] == 123


def test_output_config_carries_effort_and_a_clean_schema(world):
    schema = {"type": "object", "required": ["n"], "additionalProperties": False,
              "properties": {"n": {"type": "integer", "minimum": 0}}}
    conv = conversation(world, [final()], effort="low")
    conv.ask("Go.", schema)
    config = conv.client.calls[0]["output_config"]
    assert config["effort"] == "low" and config["format"]["type"] == "json_schema"
    assert "minimum" not in config["format"]["schema"]["properties"]["n"]
    assert schema["properties"]["n"]["minimum"] == 0
    plain = conversation(world, [final()])
    plain.ask("Go.", SCHEMA)
    assert plain.client.calls[0]["output_config"] == {"format": {"type": "json_schema", "schema": SCHEMA}}


def test_requests_are_streamed(world):
    conv = conversation(world, [final()])
    assert not hasattr(conv.client.messages, "create")
    assert conv.ask("Go.", SCHEMA) == DONE


def test_tool_loop_returns_the_final_text(world):
    conv = conversation(world, [use("read_files", {"paths": ["knowledge/lands.md"]}), final()])
    assert conv.ask("Go.", SCHEMA) == DONE
    assert conv.tool_counts == {"read_files": 1} and conv.turns == 2
    assert "Karth is a walled city" in results(conv)[0]["content"] and not results(conv)[0].get("is_error")
    assert conv.model_seconds >= 0


def test_written_content_leaves_the_conversation(world):
    conv = conversation(world, [use("write_files", write()), final()])
    conv.ask("Go.", SCHEMA)
    block = conv.messages[1]["content"][0]
    assert block.input["files"] == [{"path": "knowledge/lands.md",
                                     "content": WRITTEN_STUB.format(chars=len(LANDS))}]
    assert conv.client.calls[1]["messages"][1]["content"][0].input == block.input
    assert (world / "knowledge" / "lands.md").read_text(encoding="utf-8") == LANDS


def test_refused_write_keeps_its_text_and_is_an_error_result(world, records):
    conv = conversation(world, [use("write_files", write("world.yaml", "y" * 300)), final()], label="step")
    conv.ask("Go.", SCHEMA)
    assert results(conv)[0]["is_error"] and "not a writable path" in results(conv)[0]["content"]
    assert conv.messages[1]["content"][0].input["files"][0]["content"] == "y" * 300
    line, = messages_of(records, "tool error ")
    assert line.startswith("tool error step tool=write_files reason=Nothing was written.")


def test_each_refused_item_of_a_batch_is_logged(world, records):
    edits = {"edits": [{"path": "knowledge/lands.md", "old_text": "nowhere", "new_text": "x"}]}
    conv = conversation(world, [response(tool("replace_in_files", edits, "a"),
                                         tool("read_files", {"paths": ["knowledge/none.md"]}, "b"), stop="tool_use"),
                                final()], label="step")
    conv.ask("Go.", SCHEMA)
    assert [line.split(" reason=")[0] for line in messages_of(records, "tool error ")] == [
        "tool error step tool=replace_in_files path=knowledge/lands.md",
        "tool error step tool=read_files path=knowledge/none.md"]


def test_parallel_tools_answer_in_one_message_and_bad_calls_are_errors(world):
    conv = conversation(world, [response(tool("nope", {}, "a"), tool("read_files", {"paths": 5}, "b"),
                                         tool("read_files", "str", "c"),
                                         tool("list_files", {"folder": "knowledge"}, "d"), stop="tool_use"),
                                final()])
    conv.ask("Go.", SCHEMA)
    got = results(conv)
    assert [r["tool_use_id"] for r in got] == ["a", "b", "c", "d"]
    assert [bool(r.get("is_error")) for r in got] == [True, True, True, False]
    assert conv.tool_counts == {"nope": 1, "read_files": 2, "list_files": 1}


def test_a_tool_use_without_tools_is_an_error(world):
    conv = conversation(world, [use("read_files", {"paths": []}), final()], tools=None)
    conv.ask("Go.", SCHEMA)
    assert results(conv)[0]["is_error"]


def test_cut_off_tool_call_is_not_run_and_third_cut_off_fails(world):
    cut = tool("write_files", write("knowledge/new.md", "x" * 500), "a")
    conv = conversation(world, [response(cut, stop="max_tokens"), final()])
    conv.ask("Go.", SCHEMA)
    assert not (world / "knowledge" / "new.md").exists()
    assert results(conv) == [{"type": "tool_result", "tool_use_id": "a", "content": CUT_OFF_TOOL, "is_error": True}]
    assert cut.input == {"files": []} and conv.tool_counts == {"write_files": 1}

    again = conversation(world, lambda kw: response(copy.deepcopy(cut), stop="max_tokens"))
    with pytest.raises(CallFailed) as e:
        again.ask("Go.", SCHEMA)
    assert e.value.reason == "cut_off" and len(again.client.calls) == Limits().cut_off_retries + 1


def test_cut_off_answer_is_asked_again(world):
    conv = conversation(world, [response(text('{"ok": tr'), stop="max_tokens"), final()])
    assert conv.ask("Go.", SCHEMA) == DONE
    assert conv.client.calls[1]["messages"][-2:] == [
        {"role": "assistant", "content": [{"type": "text", "text": CUT_OFF_STUB}]},
        {"role": "user", "content": CUT_OFF_REPORT}]


def test_turn_limit(world):
    limits = Limits(max_turns=3)
    conv = conversation(world, lambda kw: use("read_files", {"paths": []}), limits=limits)
    with pytest.raises(CallFailed) as e:
        conv.ask("Go.", SCHEMA)
    assert e.value.reason == "turn_limit" and len(conv.client.calls) == 3


def test_refusal_and_api_failures(world):
    with pytest.raises(CallFailed) as e:
        conversation(world, [response(stop="refusal")]).ask("Go.", SCHEMA)
    assert e.value.reason == "refusal"

    class Boom(anthropic.APIError):
        def __init__(self):
            Exception.__init__(self, "boom")

    def boom(kw):
        raise Boom()

    with pytest.raises(CallFailed) as e:
        conversation(world, boom).ask("Go.", SCHEMA)
    assert e.value.reason == "api" and "boom" in str(e.value)


@pytest.mark.parametrize("error", ["ReadError", "RemoteProtocolError", "ReadTimeout"])
def test_a_connection_lost_mid_stream_is_an_api_failure(world, error):
    """The errors of the HTTP library are not all wrapped by the SDK while a stream is read."""
    http = pytest.importorskip("httpx2" if hasattr(anthropic._base_client, "httpx2") else "httpx")

    class Dropped:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def get_final_message(self):
            raise getattr(http, error)("connection lost")

    conv = conversation(world, [])
    conv.client.messages.stream = lambda **kwargs: Dropped()
    with pytest.raises(CallFailed) as e:
        conv.ask("Go.", SCHEMA)
    assert e.value.reason == "api" and "connection lost" in e.value.detail


def test_retry_waits_double_and_add_up_to_the_limit():
    waits = retry_waits(Limits())
    assert len(waits) == Limits().api_attempts - 1 == 9
    assert sum(waits) == pytest.approx(Limits().api_wait_s) and Limits().api_wait_s == 300
    assert all(b == pytest.approx(2 * a) for a, b in zip(waits, waits[1:]))
    assert retry_waits(Limits(api_attempts=1)) == []


def test_a_request_that_cannot_connect_is_sent_again(world, sleeps, records):
    conv = conversation(world, failing([no_connection(), no_connection()]), label="step")
    assert conv.ask("Go.", SCHEMA) == DONE
    assert len(conv.client.calls) == 3 and conv.turns == 1
    assert sum(sleeps) == pytest.approx(sum(retry_waits(Limits())[:2]))
    assert [line.split(" reason=")[0] for line in messages_of(records, "retry ")] == [
        "retry step attempt=2/10 wait=0.6", "retry step attempt=3/10 wait=1.2"]


def test_a_request_fails_after_its_attempts(world, sleeps):
    conv = conversation(world, lambda kw: (_ for _ in ()).throw(no_connection()))
    with pytest.raises(CallFailed) as e:
        conv.ask("Go.", SCHEMA)
    assert e.value.reason == "api" and "getaddrinfo failed" in e.value.detail
    assert len(conv.client.calls) == Limits().api_attempts
    assert sum(sleeps) == pytest.approx(Limits().api_wait_s)


@pytest.mark.parametrize("code, calls", [(429, 2), (500, 2), (529, 2), (400, 1), (401, 1)])
def test_only_a_passing_status_is_sent_again(world, code, calls):
    conv = conversation(world, failing([status_error(code)]))
    if calls == 1:
        with pytest.raises(CallFailed):
            conv.ask("Go.", SCHEMA)
    else:
        assert conv.ask("Go.", SCHEMA) == DONE
    assert len(conv.client.calls) == calls


def test_stop_ends_the_wait_for_the_next_attempt(world, sleeps):
    conv = conversation(world, failing([no_connection()]), stop=lambda: bool(sleeps))
    with pytest.raises(Stopped):
        conv.ask("Go.", SCHEMA)
    assert len(conv.client.calls) == 1 and sleeps == [Limits().stop_poll_s]


def test_the_client_leaves_the_retries_to_the_app(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    assert make_client().max_retries == 0


def test_stop_flag_raises_stopped_before_a_request(world):
    conv = conversation(world, [], stop=lambda: True)
    with pytest.raises(Stopped):
        conv.ask("Go.", SCHEMA)
    assert conv.client.calls == []


def test_on_tool_is_called_with_name_and_args(world):
    seen = []

    def on_tool(name, args):
        seen.append((name, json.dumps(args), (world / "knowledge" / "new.md").exists()))

    args = write("knowledge/new.md", "# New\nA new file.\n")
    conv = conversation(world, [use("write_files", args), final()], on_tool=on_tool)
    expected = json.dumps(args)
    conv.ask("Go.", SCHEMA)
    assert seen == [("write_files", expected, False)]


def test_reply_continues_and_usage_sums(world):
    u = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=None, cache_creation_input_tokens=2)
    conv = conversation(world, [response(text("bad"), usage=u), response(text(DONE), usage=u)])
    conv.ask("Go.", SCHEMA)
    assert conv.reply("fix it") == DONE
    assert conv.client.calls[1]["messages"][-1] == {"role": "user", "content": "fix it"}
    assert conv.client.calls[1]["output_config"]["format"]["schema"] == SCHEMA
    assert (conv.usage.input, conv.usage.output, conv.usage.cache_write, conv.turns) == (20, 10, 4, 2)
    assert isinstance(conv.usage, Usage) and conv.usage.total_input == 24


def test_every_request_logs_its_token_split_and_tools(world, records):
    u = SimpleNamespace(input_tokens=1, output_tokens=5, cache_read_input_tokens=20, cache_creation_input_tokens=300)
    conv = conversation(world, [response(tool("write_files", write("knowledge/new.md", "# New\nNew.\n"), "a"),
                                         stop="tool_use", usage=u),
                                response(text(DONE), usage=u)], label="step")
    conv.ask("Go.", SCHEMA)
    split = "input=1 cache_read=20 cache_write=300 total_input=321 output=5"
    assert messages_of(records, "request ") == [
        f"request step turn=1 {split} tools=write_files[knowledge/new.md]", f"request step turn=2 {split}"]
