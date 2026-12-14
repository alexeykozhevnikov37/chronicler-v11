import copy
from dataclasses import replace

import pytest

from src.blocks import Choice
from src.calendar import Span
from src.messages import ABANDONED
from src.runner import Stopped
from src.session import Rejected, SessionError, Status, WorldSession, status_line
from src.step import FAILURES
from src.textio import read_text, write_text
from tests.fakes import FakeClient, final, response, tool
from tests.repo_builders import Tamper, build_genesis_repo

NARRATIVE = "Years passed over Karth."
ONGOING = "Karth: besieged by the League since spring"
ASK = {"boundary": "b-01", "brief": "Ships sail west. What do they find?",
       "options": ["An empty ocean.", "A second continent.", "The fleet turns back."]}


def use(name, args, id):
    return response(tool(name, args, id), stop="tool_use")


def current_md(date):
    return f"Current as of {date}.\n\n## Ongoing\n- {ONGOING}\n\n## Karth\nThe garrison counts 900.\n"


def step_calls(date="123-01-01"):
    return [use("write_files", {"files": [{"path": "current.md", "content": current_md(date)}]}, "w1"),
            final({"headline": "Quiet years", "narrative": NARRATIVE})]


def intake(status="accepted", decree=None, notes=(), reason=""):
    return final({"status": status, "decree": decree,
                  "notes": [{"text": t, "replaces": r} for t, r in notes], "reason": reason})


def inquiry_calls(date="123-01-01"):
    return [use("ask_user", ASK, "q1"), *step_calls(date)]


def explored(reply, *established):
    return final({"reply": reply, "established": list(established)})


def establishing():
    edit = {"path": "knowledge/lands.md", "old_text": "river Ael.\n", "new_text": "river Ael. It has four gates.\n"}
    return [use("replace_in_files", {"edits": [edit]}, "e1"), explored("Four.", "Karth has four gates.")]


def client(session, responses):
    # a copy: the conversation replaces what a response wrote with a stub, in place
    session.app.client = FakeClient(responses if callable(responses) else copy.deepcopy(responses))


def types(m):
    return [p.type for p in m.parts]


@pytest.fixture
def settings_with_world(tmp_path, world, settings, repo_cls):
    s = replace(settings, worlds_home=tmp_path / "home")
    build_genesis_repo(repo_cls, world, tmp_path, main=s.worlds_home / "testia")
    return s


@pytest.fixture
def client_stub():
    return FakeClient([])


@pytest.fixture
def events():
    return []


@pytest.fixture
def session(settings_with_world, client_stub, events):
    s = WorldSession.open(settings_with_world, "testia", client_stub, events.append)
    yield s
    s.close()


@pytest.fixture
def tamper(session, tmp_path):
    return Tamper(session.app.repo, tmp_path)


def test_status_line():
    assert status_line("Valdoria", "3899-11-07", None) == "Valdoria Year 3899"
    assert status_line("Valdoria", "3899-11-07", {"years": 23, "months": 0, "days": 0}) == "Valdoria Year 3899"
    assert status_line("Valdoria", "3899-11-07", {"years": 0, "months": 6, "days": 0}) == "Valdoria Year 3899 Month 11"
    assert status_line("Valdoria", "3899-11-07", {"years": 2, "months": 0, "days": 3}) == "Valdoria Year 3899 Month 11 Day 7"


def test_open_creates_the_genesis_message(settings_with_world):
    local = settings_with_world.worlds_home / "testia" / ".git" / "chronicler"
    write_text(local / "genesis-debug.json", '[{"kind": "genesis-world"}]')
    s = WorldSession.open(settings_with_world, "testia", FakeClient([]), lambda e: None)
    try:
        m, = s.messages.items
        assert (m.kind, m.text, m.prompts, m.state) == ("genesis", "Testia", [1], "done")
        assert types(m) == ["narrative"] and m.parts[0].text == "Grain fills the valleys of Testia.\n"
        assert m.debug == [{"kind": "genesis-world"}]
    finally:
        s.close()


def test_status_shows_date_and_first_seven_ongoing(session):
    assert session.status().ongoing == [ONGOING]
    assert session.status() == Status("Testia Year 100", [ONGOING], can_undo=False, busy=False)
    lines = "".join(f"- Karth: matter {i}\n" for i in range(1, 10))
    write_text(session.app.world / "current.md", f"Current as of 100-01-01.\n\n## Ongoing\n{lines}")
    assert session.status().ongoing == [f"Karth: matter {i}" for i in range(1, 8)]


def test_observe_message_has_narrative_and_prompt(session, events):
    client(session, step_calls())
    m = session.observe(Span(years=23), ask=None)
    assert (m.kind, m.text, m.prompts, m.state, m.after) == ("observe", "Observe: 23 years", [2], "done", 1)
    assert types(m) == ["narrative"] and m.parts[0].text == NARRATIVE
    assert [d["kind"] for d in m.debug] == ["step"] and session.app.call_log == []
    assert {"kind": "message", "id": m.id} in events
    st = session.status()
    assert st.line == "Testia Year 123" and st.can_undo and not st.busy


def test_observe_text_shows_the_chosen_span(session):
    client(session, [final({"years": 23, "months": 0, "days": 0, "reason": "quiet times"}), *step_calls()])
    seen = []
    session.app.progress = lambda e: seen.append(session.messages.items[-1].text) if e["kind"] == "span" else None
    m = session.observe(None, ask=None)
    assert seen == ["Observe: 23 years"] and m.text == "Observe: 23 years"


def test_intervene_notes_come_before_the_narrative(session):
    client(session, [intake(decree="Karth falls.", notes=[("Dwell on trade.", None)]), *step_calls()])
    m = session.intervene("Karth falls. Dwell on trade.", Span(years=23), ask=None)
    assert (m.text, m.state, m.prompts) == ("Intervene: 23 years", "done", [2])
    assert types(m) == ["note", "narrative"] and m.parts[0].text == "Noted: Dwell on trade."
    assert [d["kind"] for d in m.debug] == ["intake", "step"]


def test_intervene_unclear_returns_rejected_and_leaves_no_message(session, events):
    client(session, [intake("unclear", reason="Which king?")])
    r = session.intervene("The king.", Span(years=1), ask=None)
    assert r == Rejected("Which king?", "The king.")
    assert len(session.messages.items) == 1 and session.app.call_log == []
    assert events[-1] == {"kind": "message", "id": 2}


def test_declined_and_failed_steps_end_as_failed_with_one_error_part(session):
    client(session, [intake("declined", reason="No magic exists here.")])
    m = session.intervene("A wizard rises.", Span(years=1), ask=None)
    assert m.state == "failed" and types(m) == ["error"] and m.parts[0].text == "No magic exists here."
    client(session, [response(stop="refusal"), response(stop="refusal")])
    m = session.observe(Span(years=23), ask=None)        # StepError
    assert m.state == "failed" and types(m) == ["error"] and m.parts[0].text == FAILURES["refusal"]
    client(session, [response(stop="refusal"), response(stop="refusal")])
    m = session.observe(None, ask=None)                  # CallFailed of the span choice
    assert m.state == "failed" and types(m) == ["error"] and m.parts[0].text == FAILURES["refusal"]
    assert m.prompts == [] and session.app.repo.live_prompts() == [1] and not session.status().busy


def test_inquiry_block_is_recorded_with_the_choice(session):
    client(session, inquiry_calls())
    seen = []

    def ask(block):
        seen.append((types(session.messages.items[-1]), session.status().busy))
        return Choice(3, block.options[1])

    m = session.observe(Span(years=23), ask=ask)
    assert seen == [(["block"], True)] and m.state == "done" and types(m) == ["block", "narrative"]
    block = m.parts[0]
    assert block.block["boundary"] == "b-01" and block.block["options"] == ASK["options"]
    assert block.chosen == {"option": 3, "text": "A second continent."}


def test_empty_own_text_asks_the_block_again_with_an_error(session):
    client(session, inquiry_calls())
    errors = []
    answers = [Choice(1, "  "), Choice(1, "Nothing but mist.")]

    def ask(block):
        errors.append(block.error)
        return answers.pop(0)

    m = session.observe(Span(years=23), ask=ask)
    assert errors[0] == "" and errors[1] and len(errors) == 2
    assert types(m) == ["block", "narrative"] and m.parts[0].block["error"] == ""
    assert m.parts[0].chosen == {"option": 1, "text": "Nothing but mist."}


def test_explore_without_change_takes_no_prompt_and_with_change_takes_one(session):
    client(session, [explored("Karth is a walled city.")])
    m = session.explore("What is Karth?", ask_question=None)
    assert (m.kind, m.text, m.prompts, m.state) == ("explore", "What is Karth?", [], "done")
    assert types(m) == ["text"] and m.parts[0].text == "Karth is a walled city." and m.parts[0].prompt is None
    client(session, establishing())
    m = session.explore("How many gates?", ask_question=None)
    assert m.prompts == [2] and types(m) == ["text"] and m.parts[0].prompt == 2
    assert m.parts[0].text == "Four.\n\nNewly established:\n- Karth has four gates."


def test_explore_question_and_reply_are_recorded(session):
    client(session, [use("clarify", {"question": "Which Karth?"}, "c1"), explored("The city.")])
    m = session.explore("Karth?", ask_question=lambda q: "the city")
    assert types(m) == ["question", "text"] and m.parts[0].text == "Which Karth?" and m.parts[0].reply == "the city"


@pytest.mark.parametrize("text", ["", "  \n "])
def test_empty_question_starts_no_call(session, text):
    with pytest.raises(SessionError):
        session.explore(text, ask_question=None)
    assert session.app.client.calls == [] and len(session.messages.items) == 1


def test_step_that_cannot_be_pushed_is_done_with_a_warning(session, tamper):
    responses = step_calls()

    def respond(kwargs):
        tamper.break_remote()
        return responses.pop(0)

    client(session, respond)
    m = session.observe(Span(years=23), ask=None)
    assert m.state == "done" and m.prompts == [2] and types(m) == ["narrative", "error"]
    assert "could not be pushed" in m.parts[-1].text


def test_explore_that_cannot_be_pushed_is_done_with_a_warning(session, tamper):
    responses = establishing()

    def respond(kwargs):
        tamper.break_remote()
        return responses.pop(0)

    client(session, respond)
    m = session.explore("How many gates?", ask_question=None)
    assert m.state == "done" and m.prompts == [2] and types(m) == ["text", "error"]
    assert "could not be pushed" in m.parts[-1].text


def test_unexpected_error_fails_the_message_and_the_next_action_recovers(session):
    client(session, [step_calls()[0], use("ask_user", ASK, "q1")])

    def ask(block):
        raise RuntimeError("the window is gone")

    m = session.observe(Span(years=23), ask=ask)
    assert m.state == "failed" and types(m) == ["block", "error"] and "the window is gone" in m.parts[-1].text
    assert not session.status().busy and session.app.call_log == []
    client(session, step_calls())
    assert session.observe(Span(years=23), ask=None).state == "done"
    assert session.app.repo.live_prompts() == [1, 2] and session.app.repo.is_clean()


def test_undo_removes_the_message_and_reports(session):
    client(session, step_calls())
    session.observe(Span(years=23), ask=None)
    assert session.undo().text == "Undone: Observe: 23 years. The world is back at 100-01-01" and len(session.messages.items) == 1
    assert session.app.repo.live_prompts() == [1] and not session.status().can_undo


def test_undo_of_an_explore_that_established_a_detail(session):
    client(session, establishing())
    session.explore("How many gates?", ask_question=None)
    assert session.status().can_undo
    assert session.undo().text == "Undone: How many gates?. The world is back at 100-01-01"
    assert len(session.messages.items) == 1
    assert "four gates" not in read_text(session.app.world / "knowledge" / "lands.md")


def test_undo_with_only_genesis_raises(session):
    with pytest.raises(SessionError):
        session.undo()


def test_foreign_commit_blocks_the_action_and_names_it(session, tamper):
    sha = tamper.add_foreign_commit("notes.txt", "by hand\n")
    m = session.observe(Span(years=23), ask=None)
    assert m.state == "failed" and types(m) == ["error"] and sha[:7] in m.parts[0].text
    assert session.app.client.calls == []


def test_closed_while_an_inquiry_waits(settings_with_world, client_stub):
    first = WorldSession.open(settings_with_world, "testia", client_stub, lambda e: None)
    client(first, [step_calls()[0], use("ask_user", ASK, "q1")])

    def ask(block):
        raise Stopped()

    with pytest.raises(Stopped):
        first.observe(Span(years=23), ask=ask)
    assert first.app.repo.changed_paths("P-0001") == ["current.md"]
    first.close()
    reopened = WorldSession.open(settings_with_world, "testia", FakeClient([]), lambda e: None)
    try:
        m = reopened.messages.items[-1]
        assert m.state == "abandoned" and [p.text for p in m.parts] == [ABANDONED]
        assert reopened.app.repo.changed_paths("P-0001") == [] and reopened.status().line.endswith("Year 100")
    finally:
        reopened.close()


def test_second_open_of_a_locked_world_fails(settings_with_world):
    first = WorldSession.open(settings_with_world, "testia", FakeClient([]), lambda e: None)
    try:
        with pytest.raises(SessionError):
            WorldSession.open(settings_with_world, "testia", FakeClient([]), lambda e: None)
    finally:
        first.close()
    WorldSession.open(settings_with_world, "testia", FakeClient([]), lambda e: None).close()


def test_blocked_guard_stops_open(settings_with_world, repo_cls):
    repo = repo_cls(settings_with_world.worlds_home / "testia")
    Tamper(repo, settings_with_world.worlds_home.parent).add_foreign_commit("notes.txt", "by hand\n")
    with pytest.raises(SessionError, match="not made by the Chronicler"):
        WorldSession.open(settings_with_world, "testia", FakeClient([]), lambda e: None)


def test_check_span_counts_months_with_the_calendar(session):
    assert session.check_span(Span(years=23)) is None
    assert session.check_span(Span()) is not None
    assert session.check_span(Span(months=12_000_000)) is None
    assert session.check_span(Span(months=12_000_001)) is not None


def test_set_units_and_register_change_what_the_next_call_gets(session):
    assert session.app.cfg.units == "SI"
    session.set_units("US")
    session.set_register(80)
    assert (session.app.env.units, session.app.cfg.register) == ("US", 80)


def test_stop_sets_the_flag(session):
    session.stop()
    assert session.app.stop.is_set()
