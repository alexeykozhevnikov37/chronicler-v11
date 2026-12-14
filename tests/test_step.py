import copy
import json

import pytest

from src import history
from src.blocks import Choice
from src.calendar import Span
from src.chronicle import narrative_of
from src.config import Limits
from src.runner import CallFailed
from src.state import State, load_state
from src.step import STEP_SCHEMA, StepError, StepResult, check_answer, run_step
from src.textio import load_yaml, read_text
from tests.fakes import FakeClient, final, response, tool

L = Limits()

CURRENT_100_07_01 = (
    "Current as of 100-07-01.\n"
    "\n"
    "## Ongoing\n"
    "- Karth: besieged by the League since spring\n"
    "\n"
    "## Karth\n"
    "The garrison counts 900.\n")


def use(name, args, id):
    return response(tool(name, args, id), stop="tool_use")


def write(content=CURRENT_100_07_01, id="t1"):
    return use("write_files", {"files": [{"path": "current.md", "content": content}]}, id)


DONE = final({"headline": "A quiet half year", "narrative": "Nothing stirred."})
STEP = [write(), DONE]
BAD = final({"headline": "", "narrative": ""})


def step(app, responses=STEP, span=Span(months=6), **kwargs):
    # a copy: the conversation replaces what a response wrote with a stub, in place
    app.client = FakeClient(responses if callable(responses) else copy.deepcopy(responses))
    return run_step(app, span, ask_user=kwargs.pop("ask_user", None), **kwargs)


def sent_input(app, request=0):
    return app.client.calls[request]["messages"][0]["content"]


def section(text, title):
    return text.split(f"=== {title} ===\n")[1].split("\n=== ")[0]


def pending(app):
    return app.local_dir / history.PENDING


def test_step_commits_tags_and_moves_the_date(app, repo, world):
    r = step(app)
    assert r == StepResult(2, "100-07-01", "A quiet half year", "Nothing stirred.", [])
    assert repo.live_prompts() == [1, 2] and repo.is_clean()
    assert repo.last_subject() == "[testia] P-0002 100-07-01 | A quiet half year"
    assert load_state(app.world) == State("100-07-01", {"years": 0, "months": 6, "days": 0})
    assert narrative_of(app.world, 2) == "Nothing stirred.\n"


def test_period_in_the_input_starts_the_day_after_today(app):
    step(app)
    call = load_yaml(section(sent_input(app), "call"))
    assert call == {"kind": "step", "date": "100-01-01",
                    "period": {"from": "100-01-02", "to": "100-07-01"}, "register": app.cfg.register}
    entry = read_text(app.world / "chronicle" / "P-0002-100-07-01.md")
    assert load_yaml(entry.split("---\n")[1])["period"] == {"from": "100-01-02", "to": "100-07-01"}


def test_input_carries_decree_rows_and_labels(app):
    step(app, decree="Karth falls.")
    text = sent_input(app)
    assert section(text, "user text").strip() == "Karth falls."
    assert "h-000001" in section(text, "history rows")
    assert section(text, "labels in use").strip() == "karth (1)"


def test_wrong_header_date_is_revised_in_the_same_conversation(app, repo):
    wrong = CURRENT_100_07_01.replace("100-07-01", "100-05-01")
    step(app, [write(wrong), DONE, write(id="t2"), DONE])
    revision = app.client.calls[2]["messages"]
    assert revision[0] == app.client.calls[0]["messages"][0]
    assert "- current.md: " in revision[-1]["content"]
    assert repo.live_prompts() == [1, 2] and read_text(app.world / "current.md") == CURRENT_100_07_01


def test_history_reads_are_committed_with_the_step(app, repo):
    step(app, [use("history_read", {"ids": ["h-000001"]}, "r"), *STEP])
    assert load_yaml(repo.show("P-0002", "history_reads.yaml")) == {"h-000001": 1}


def test_pending_reads_join_the_commit(app, repo):
    history.defer_reads(app.local_dir, ["h-000001", "h-000001"])
    step(app, [use("history_read", {"ids": ["h-000001"]}, "r"), *STEP])
    assert load_yaml(repo.show("P-0002", "history_reads.yaml")) == {"h-000001": 3}
    assert not pending(app).exists()


@pytest.mark.parametrize("target", ["history.commit_reads", "chronicle.write_entry", "save_state",
                                    "commit_main", "tag_prompt"])
def test_step_that_cannot_be_saved_is_undone(app, repo, monkeypatch, target):
    history.defer_reads(app.local_dir, ["h-000001"])
    base = repo.head()

    def refuse(*args):
        raise OSError("disk full")

    if target in ("commit_main", "tag_prompt"):
        monkeypatch.setattr(repo, target, refuse)
    else:
        monkeypatch.setattr(f"src.step.{target}", refuse)
    with pytest.raises(StepError) as e:
        step(app, notes=[("Dwell on trade.", None)])
    assert str(e.value) == "The step could not be saved: disk full"
    assert repo.head() == base and repo.changed_paths("P-0001") == [] and repo.live_prompts() == [1]
    assert load_state(app.world).date == "100-01-01"
    assert load_yaml(read_text(pending(app))) == {"h-000001": 1}


def test_failed_push_keeps_the_result(app, repo, tamper):
    history.defer_reads(app.local_dir, ["h-000001"])
    tamper.break_remote()
    r = step(app)
    assert (r.prompt, r.date, r.narrative) == (2, "100-07-01", "Nothing stirred.")
    assert r.warning.startswith("The step is saved, but it could not be pushed to the remote: git push ")
    assert r.warning.endswith(" Push it with git before the next action.")
    assert repo.live_prompts() == [1, 2] and repo.is_clean() and not pending(app).exists()


def test_notes_are_in_the_step_commit_and_in_the_result(app, repo):
    r = step(app, notes=[("Dwell on trade.", None)])
    assert r.notes == ["Noted: Dwell on trade."]
    assert "- [n-02] Dwell on trade. (source: P-0002)" in repo.show("P-0002", "world_notes.md")
    assert repo.is_clean()


def test_failed_step_leaves_the_world_at_its_date(app, repo):
    with pytest.raises(StepError) as e:
        step(app, lambda kw: BAD, span=Span(days=1), notes=[("Dwell on trade.", None)])
    assert str(e.value) == "The Chronicler's answer was still invalid after its corrections."
    assert repo.live_prompts() == [1] and repo.changed_paths("P-0001") == []
    assert load_state(app.world).date == "100-01-01"


def test_failed_lint_resets_what_the_model_wrote(app, repo):
    wrong = write(CURRENT_100_07_01.replace("100-07-01", "100-05-01"))

    def responder(kw):
        return wrong if len(kw["messages"]) == 1 else DONE

    with pytest.raises(StepError) as e:
        step(app, responder)
    assert str(e.value) == "The world's files were still wrong after the Chronicler's revisions."
    assert repo.changed_paths("P-0001") == [] and repo.live_prompts() == [1]


@pytest.mark.parametrize("reason,message", [
    ("turn_limit", "The Chronicler did not finish within its turns."),
    ("cut_off", "The Chronicler's answer was cut off too often."),
    ("api", "The model API failed: overloaded"),
    ("refusal", "The Chronicler declined to answer."),
])
def test_failure_sentences(app, repo, reason, message):
    def responder(kw):
        raise CallFailed(reason, "overloaded")

    with pytest.raises(StepError) as e:
        step(app, responder)
    assert str(e.value) == message
    assert repo.changed_paths("P-0001") == []


def test_retry_run_sees_the_notes_again(app, repo):
    step(app, [BAD, BAD, BAD, *STEP], notes=[("Dwell on trade.", None)])
    assert "[n-02] Dwell on trade." in section(sent_input(app, 3), "world_notes.md")
    assert repo.show("P-0002", "world_notes.md").count("Dwell on trade.") == 1


def test_inquiry_answer_reaches_the_model_and_nothing_is_committed_for_it(app, repo):
    base, seen = repo.head(), []
    ask = {"boundary": "b-01", "brief": "Ships sail west. What do they find?",
           "options": ["An empty ocean.", "A second continent.", "The fleet turns back."]}

    def asker(block):
        seen.append((repo.head(), repo.live_prompts()))
        return Choice(3, block.options[1])

    step(app, [use("ask_user", ask, "q"), *STEP], ask_user=asker)
    assert seen == [(base, [1])]
    result, = app.client.calls[1]["messages"][-1]["content"]
    assert json.loads(result["content"]) == {"choice": "2", "text": "A second continent."}
    assert repo.live_prompts() == [1, 2]


def test_narrative_over_1500_words_is_sent_back(app):
    long = final({"headline": "Long", "narrative": "word " * (L.narrative_words + 1)})
    r = step(app, [write(), long, DONE])
    assert r.headline == "A quiet half year"
    assert "narrative" in app.client.calls[2]["messages"][-1]["content"]


def test_step_schema():
    assert STEP_SCHEMA["required"] == ["headline", "narrative"] and STEP_SCHEMA["additionalProperties"] is False


@pytest.mark.parametrize("headline,narrative,bad", [
    ("h" * L.headline_chars, "word " * L.narrative_words, []),
    ("h" * (L.headline_chars + 1), "word", ["headline"]),
    ("", "word", ["headline"]),
    ("  ", "word", ["headline"]),
    ("two\nlines", "word", ["headline"]),
    ("one line\n", "word", ["headline"]),
    ("h", "", ["narrative"]),
    ("h", "word " * (L.narrative_words + 1), ["narrative"]),
])
def test_check_answer(headline, narrative, bad):
    errors = check_answer({"headline": headline, "narrative": narrative}, L)
    assert [e.split(":")[0] for e in errors] == bad
