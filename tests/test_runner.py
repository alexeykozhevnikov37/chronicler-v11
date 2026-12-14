from types import SimpleNamespace

import anthropic
import pytest

from chronicler.config import PROMPT_CACHE_TTL, Limits
from chronicler.runner import CUT_OFF_STUB, AgentSession, CallFailed, Stopped
from chronicler.tools import STABLE_FILES, ToolBox, minimal_set
from tests.fakes import FakeClient, response, text, tool


def box(world, role="factions", mode="tick", own=("factions/karth.md",)):
    return ToolBox(role, world, minimal_set(role, list(own), []), mode, Limits())


def test_inserted_first_call_and_request_shape(world):
    c = FakeClient([response(text("log: ok"))])
    s = AgentSession(c, "m", "SYS", box(world), Limits(), effort="low")
    assert s.start("Your brief") == "log: ok"
    kw = c.calls[0]
    assert kw["messages"][1]["content"][0]["name"] == "read_necessary_files"
    assert not kw["messages"][2]["content"][0]["content"].startswith("=== world.yaml ===")
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": PROMPT_CACHE_TTL}
    assert "tool_choice" not in kw
    assert kw["output_config"] == {"effort": "low"} and kw["max_tokens"] == 16000


def test_no_effort_no_output_config(world):
    c = FakeClient([response(text("log: ok"))])
    AgentSession(c, "m", "S", box(world), Limits()).start("B")
    assert "output_config" not in c.calls[0] and c.calls[0]["cache_control"] == {"type": "ephemeral"}


def test_output_schema_merged_with_effort(world):
    schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
    c = FakeClient([response(text("{}")), response(text("{}"))])
    AgentSession(c, "m", "S", box(world), Limits(), effort="low", output_schema=schema).start("B")
    assert c.calls[0]["output_config"] == {
        "effort": "low", "format": {"type": "json_schema", "schema": schema}}
    c2 = FakeClient([response(text("{}"))])
    AgentSession(c2, "m", "S", box(world), Limits(), output_schema=schema).start("B")
    assert c2.calls[0]["output_config"] == {"format": {"type": "json_schema", "schema": schema}}
    assert all(t["strict"] is True for t in c2.calls[0]["tools"])


def test_inline_minimal(world):
    c = FakeClient([response(text("log: ok"))])
    AgentSession(c, "m", "S", box(world), Limits(), inline_minimal=True).start("B")
    m = c.calls[0]["messages"]
    assert len(m) == 1 and "=== world.yaml ===" not in m[0]["content"]
    assert "=== factions/karth.md ===" in m[0]["content"]


def test_parallel_tools_one_result_message_and_errors(world):
    c = FakeClient([response(tool("read_files", {"paths": ["factions/velm.md"]}, "a"),
                             tool("write_files", {"files": [{"path": "canon/general.md", "content": "x"}]}, "b"),
                             stop="tool_use"),
                    response(text("log: ok"))])
    s = AgentSession(c, "m", "S", box(world), Limits()); s.start("B")
    results = c.calls[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["a", "b"]
    assert not results[0].get("is_error") and results[1]["is_error"]


def test_list_files_is_dispatched_and_not_logged(world):
    c = FakeClient([response(tool("list_files", {"folder": "factions"}, "a"),
                             tool("list_files", {"folder": "canon"}, "b"),
                             tool("list_files", {}, "c"), stop="tool_use"),
                    response(text("log: ok"))])
    b = box(world); AgentSession(c, "m", "S", b, Limits()).start("B")
    r = c.calls[1]["messages"][-1]["content"]
    assert "factions/karth.md | Karth | state" in r[0]["content"] and not r[0].get("is_error")
    assert r[1]["is_error"] and r[2]["is_error"]
    assert "list_files" in [t["name"] for t in c.calls[0]["tools"]]
    assert b.read_log == []


def test_write_result_unknown_tool_and_bad_input(world):
    c = FakeClient([response(tool("write_files", {"files": [{"path": "factions/new.md", "content": "x"}]}, "a"),
                             tool("nope", {}, "b"),
                             tool("read_files", {"paths": 5}, "c"),
                             tool("read_files", "str", "d"),
                             stop="tool_use"),
                    response(text("log: ok"))])
    b = box(world); AgentSession(c, "m", "S", b, Limits()).start("B")
    r = c.calls[1]["messages"][-1]["content"]
    assert r[0]["content"] == "written factions/new.md" and b.written == ["factions/new.md"]
    assert all(x["is_error"] for x in r[1:])


def test_cut_off_tool_call_runs_nothing(world):
    c = FakeClient([response(tool("write_files", {"files": [{"path": "factions/new.md"}]}, "a"), stop="max_tokens"),
                    response(text("log: ok"))])
    b = box(world); AgentSession(c, "m", "S", b, Limits()).start("B")
    assert b.written == [] and "cut off" in c.calls[1]["messages"][-1]["content"][0]["content"]


def test_cut_off_write_leaves_the_history(world):
    cut = tool("write_files", {"files": [{"path": "factions/new.md", "content": "x" * 500}]}, "a")
    c = FakeClient([response(cut, stop="max_tokens"), response(text("log: ok"))])
    AgentSession(c, "m", "S", box(world), Limits()).start("B")
    assert cut.input == {"files": []}
    assert "cut off" in c.calls[1]["messages"][-1]["content"][0]["content"]


def test_requests_are_streamed(world):
    c = FakeClient([response(text("log: ok"))])
    assert not hasattr(c.messages, "create")
    assert AgentSession(c, "m", "S", box(world), Limits()).start("B") == "log: ok"
    assert len(c.calls) == 1


def test_cut_off_answer_fails_after_the_cap(world):
    c = FakeClient(lambda kw: response(text("{"), stop="max_tokens"))
    with pytest.raises(CallFailed) as e:
        AgentSession(c, "m", "S", box(world), Limits()).start("B")
    assert e.value.reason == "cut_off"
    assert len(c.calls) == Limits().cut_off_retries + 1


def test_cut_off_tool_call_counts_toward_the_cap(world):
    call = tool("write_files", {"files": [{"path": "factions/new.md", "content": "x\n"}]}, "a")
    c = FakeClient(lambda kw: response(call, stop="max_tokens"))
    with pytest.raises(CallFailed) as e:
        AgentSession(c, "m", "S", box(world), Limits()).start("B")
    assert e.value.reason == "cut_off"
    assert len(c.calls) == Limits().cut_off_retries + 1


def test_one_batch_is_one_turn(world):
    files = [{"path": f"factions/b{i}.md", "content": "x\n"} for i in range(25)]
    c = FakeClient([response(tool("write_files", {"files": files}, "a"), stop="tool_use"),
                    response(text("log: ok"))])
    sess = AgentSession(c, "m", "S", box(world), Limits())
    sess.start("B")
    assert sess.turns == 2 and len(sess.box.written) == 25


def test_written_text_leaves_the_history_after_the_turn(world):
    ok = {"path": "factions/new.md", "content": "x" * 300}
    c = FakeClient([response(tool("write_files", {"files": [ok]}, "a"), stop="tool_use"),
                    response(text("log: ok"))])
    sess = AgentSession(c, "m", "S", box(world), Limits())
    sess.start("B")
    sent = c.calls[1]["messages"][-2]["content"][0].input["files"][0]
    assert sent["path"] == "factions/new.md" and "300 characters" in sent["content"] and "x" * 10 not in sent["content"]
    assert (world / "factions/new.md").read_text(encoding="utf-8").startswith("x" * 300)


def test_a_refused_write_keeps_its_text_in_the_history(world):
    bad = {"path": "population/x.md", "content": "y" * 300}
    c = FakeClient([response(tool("write_files", {"files": [bad]}, "a"), stop="tool_use"),
                    response(text("log: ok"))])
    AgentSession(c, "m", "S", box(world), Limits()).start("B")
    assert c.calls[1]["messages"][-1]["content"][0]["is_error"]
    assert c.calls[1]["messages"][-2]["content"][0].input["files"][0]["content"] == "y" * 300


def test_every_request_logs_its_token_split(world, caplog):
    import logging
    from chronicler.logs import _logger
    u = SimpleNamespace(input_tokens=1, output_tokens=5, cache_read_input_tokens=20, cache_creation_input_tokens=300)
    c = FakeClient([response(tool("read_files", {"paths": []}, "a"), stop="tool_use", usage=u),
                    response(text("log: ok"), usage=u)])
    records = []
    h = logging.Handler(); h.emit = records.append
    _logger.addHandler(h); _logger.setLevel(logging.INFO)
    try:
        AgentSession(c, "m", "S", box(world), Limits()).start("B")
    finally:
        _logger.removeHandler(h)
    lines = [r.getMessage() for r in records if r.getMessage().startswith("request ")]
    assert lines == ["request factions turn=1 input=1 cache_read=20 cache_write=300 total_input=321 output=5 tools=read_files",
                     "request factions turn=2 input=1 cache_read=20 cache_write=300 total_input=321 output=5"]


def _request_lines(run):
    import logging
    from chronicler.logs import _logger
    records = []
    h = logging.Handler(); h.emit = records.append
    _logger.addHandler(h); _logger.setLevel(logging.INFO)
    try:
        run()
    finally:
        _logger.removeHandler(h)
    return [r.getMessage() for r in records if r.getMessage().startswith("request ")]


def test_session_counts_tools_and_names_them_on_the_request_lines(world):
    c = FakeClient([response(tool("read_files", {"paths": []}, "a"), tool("read_files", {"paths": []}, "b"),
                             stop="tool_use"),
                    response(tool("write_files", {"files": [{"path": "factions/new.md", "content": "x"}]}, "c"),
                             stop="tool_use"),
                    response(text("log: ok"))])
    s = AgentSession(c, "m", "S", box(world), Limits())
    lines = _request_lines(lambda: s.start("B"))
    assert s.tool_counts == {"read_files": 2, "write_files": 1}
    assert lines[0].endswith(" tools=read_files,read_files")
    assert lines[1].endswith(" tools=write_files[factions/new.md]")
    assert "tools=" not in lines[2]


def test_refused_and_unknown_tools_are_counted(world):
    c = FakeClient([response(tool("nope", {}, "a"), tool("read_files", {"paths": 5}, "b"), stop="tool_use"),
                    response(text("log: ok"))])
    s = AgentSession(c, "m", "S", box(world), Limits()); s.start("B")
    assert s.tool_counts == {"nope": 1, "read_files": 1}


def test_cut_off_tool_uses_are_counted(world):
    c = FakeClient([response(tool("read_files", {"paths": []}, "a"), stop="max_tokens"),
                    response(text("log: ok"))])
    s = AgentSession(c, "m", "S", box(world), Limits()); s.start("B")
    assert s.tool_counts == {"read_files": 1}


def test_cut_off_report_asks_again(world):
    c = FakeClient([response(text("log: par"), stop="max_tokens"), response(text("log: ok"))])
    assert AgentSession(c, "m", "S", box(world), Limits()).start("B") == "log: ok"
    assert c.calls[1]["messages"][-1] == {"role": "user", "content": "Your report was cut off. Return the whole JSON report again."}
    assert c.calls[1]["messages"][-2] == {"role": "assistant", "content": [{"type": "text", "text": CUT_OFF_STUB}]}


def test_turn_limit_refusal_api(world):
    loop = lambda kw: response(tool("read_files", {"paths": ["factions/velm.md"]}, "x"), stop="tool_use")
    with pytest.raises(CallFailed) as e:
        AgentSession(FakeClient(loop), "m", "S", box(world), Limits(max_turns=3)).start("B")
    assert e.value.reason == "turn_limit"
    with pytest.raises(CallFailed) as e:
        AgentSession(FakeClient([response(stop="refusal")]), "m", "S", box(world), Limits()).start("B")
    assert e.value.reason == "refusal"

    class Boom(anthropic.APIError):
        def __init__(self): Exception.__init__(self, "boom")

    def boom(kw): raise Boom()
    with pytest.raises(CallFailed) as e:
        AgentSession(FakeClient(boom), "m", "S", box(world), Limits()).start("B")
    assert e.value.reason == "api" and "boom" in str(e.value)


def test_reply_continues_and_usage_sums(world):
    u = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=None, cache_creation_input_tokens=2)
    c = FakeClient([response(text("bad"), usage=u), response(text("log: ok"), usage=u)])
    s = AgentSession(c, "m", "S", box(world), Limits())
    s.start("B"); assert s.reply("fix it") == "log: ok"
    assert (s.usage.input, s.usage.output, s.usage.cache_write, s.turns) == (20, 10, 4, 2)
    assert s.usage.total_input == 24


def test_stop_before_request(world):
    client = FakeClient([])
    s = AgentSession(client, "m", "ROLE=factions", box(world), Limits(), stop=lambda: True)
    with pytest.raises(Stopped):
        s.start("brief")
    assert client.calls == []


def test_request_sends_a_clean_schema(world):
    schema = {"type": "object", "required": ["n"], "additionalProperties": False,
              "properties": {"n": {"type": "integer", "minimum": 0}}}
    c = FakeClient([response(text("{}"))])
    AgentSession(c, "m", "S", box(world), Limits(), output_schema=schema).start("B")
    sent = c.calls[0]["output_config"]["format"]["schema"]
    assert "minimum" not in sent["properties"]["n"]
    assert schema["properties"]["n"]["minimum"] == 0


def test_the_inserted_first_result_is_the_rendered_minimal_set(world):
    from chronicler.tools import render_minimal
    b = box(world)
    c = FakeClient([response(text("log: ok"))])
    AgentSession(c, "m", "S", b, Limits()).start("Your brief")
    rest = {p: t for p, t in b.read_necessary_files().items() if p not in STABLE_FILES}
    assert c.calls[0]["messages"][2]["content"][0]["content"] == render_minimal(rest)


def test_world_files_are_a_second_cached_system_block(world):
    """world.yaml and canon/general.md are almost constant: they follow the system prompt as a block of their
    own, each ending in a one-hour breakpoint, and are left out of the inserted result."""
    from chronicler.tools import render_minimal
    b = box(world)
    c = FakeClient([response(text("log: ok"))])
    AgentSession(c, "m", "SYS", b, Limits()).start("Your brief")
    system = c.calls[0]["system"]
    files = b.read_necessary_files()
    assert [blk["text"] for blk in system] == [
        "SYS", render_minimal({p: files[p] for p in STABLE_FILES})]
    assert all(blk["cache_control"] == {"type": "ephemeral", "ttl": PROMPT_CACHE_TTL} for blk in system)
    assert c.calls[0]["cache_control"] == {"type": "ephemeral"}
    sent = c.calls[0]["messages"][2]["content"][0]["content"]
    assert not any(f"=== {p} ===" in sent for p in STABLE_FILES)
