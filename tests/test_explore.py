import copy
import json

import pytest

from src import history
from src.config import Limits
from src.explore import EXPLORE_SCHEMA, ExploreResult, check_answer, run_explore
from src.step import StepError
from src.textio import load_yaml, read_text
from tests.fakes import FakeClient, final, response, tool

L = Limits()

GATES = "Karth has four gates."
NOT_WRITTEN = ("established: you listed details but wrote none of them; write each into the knowledge base, "
               "current.md or the history, or return an empty list")
NOT_LISTED = "established: you changed the world's files; list each detail you newly wrote"


def use(name, args, id):
    return response(tool(name, args, id), stop="tool_use")


def write_gates(id="t1"):
    return use("replace_in_files", {"edits": [{"path": "knowledge/lands.md", "old_text": "river Ael.\n",
                                               "new_text": f"river Ael. {GATES}\n"}]}, id)


def read_history(id="r1"):
    return use("history_read", {"ids": ["h-000001"]}, id)


def answer(reply="Karth has four gates.", *established):
    return final({"reply": reply, "established": list(established)})


ESTABLISH = [write_gates(), answer("Four.", GATES)]


def explore(app, responses, text="How many gates has Karth?", clarify=None):
    # a copy: the conversation replaces what a response wrote with a stub, in place
    app.client = FakeClient(responses if callable(responses) else copy.deepcopy(responses))
    return run_explore(app, text, clarify=clarify)


def sent_input(app, request=0):
    return app.client.calls[request]["messages"][0]["content"]


def last_message(app, request):
    return app.client.calls[request]["messages"][-1]["content"]


def section(text, title):
    return text.split(f"=== {title} ===\n")[1].split("\n=== ")[0]


def pending(app):
    return app.local_dir / history.PENDING


def pending_reads(app):
    return load_yaml(read_text(pending(app)))


def assert_nothing_committed(repo, base):
    assert repo.head() == base and repo.live_prompts() == [1] and repo.is_clean()


def test_answer_from_the_record_commits_nothing(app, repo):
    base = repo.head()
    r = explore(app, [read_history(), answer("Karth was founded in 90.")], text="When was Karth founded?")
    assert r == ExploreResult("Karth was founded in 90.", [], None)
    assert r.text() == "Karth was founded in 90."
    assert_nothing_committed(repo, base)
    assert pending_reads(app) == {"h-000001": 1}


def test_input_carries_the_question_rows_and_date_but_no_period(app):
    explore(app, [answer()], text="What is Karth?")
    text = sent_input(app)
    assert load_yaml(section(text, "call")) == {"kind": "explore", "date": "100-01-01",
                                                "register": app.cfg.register}
    assert section(text, "user text").strip() == "What is Karth?"
    assert "h-000001" in section(text, "history rows")
    assert section(text, "labels in use").strip() == "karth (1)"


def test_established_detail_is_committed_and_tagged(app, repo):
    r = explore(app, ESTABLISH)
    assert r.prompt == 2 and r.warning == "" and repo.live_prompts() == [1, 2] and repo.is_clean()
    assert repo.last_subject() == "[testia] P-0002 100-01-01 | Explore"
    assert "four gates" in repo.show("P-0002", "knowledge/lands.md")
    assert r.text() == f"Four.\n\nNewly established:\n- {GATES}"
    assert not (app.world / "chronicle" / "P-0002-100-01-01.md").exists()
    assert read_text(app.world / "state.yaml") == repo.show("P-0001", "state.yaml")


def test_past_detail_recorded_in_history_alone_is_committed(app, repo):
    entry = {"about": ["karth"], "from": "95-01-01", "to": "100-01-01", "summary": "Karth opened a fourth gate.",
             "description": "The north gate."}
    r = explore(app, [use("history_add", {"entries": [entry]}, "a"), answer("Four.", GATES)])
    assert r.prompt == 2 and "h-000002" in repo.show("P-0002", "history.jsonl")


def test_reads_waiting_from_earlier_calls_are_in_the_next_commit(app, repo):
    explore(app, [read_history(), answer()])
    explore(app, [read_history(), answer()])
    assert pending_reads(app) == {"h-000001": 2}
    explore(app, [read_history(), *ESTABLISH])
    assert load_yaml(repo.show("P-0002", "history_reads.yaml")) == {"h-000001": 3}
    assert not pending(app).exists()


def test_established_without_a_write_is_sent_back(app, repo):
    base = repo.head()
    r = explore(app, [answer("Four.", GATES), answer("It is not recorded.")])
    assert NOT_WRITTEN in last_message(app, 1)
    assert r == ExploreResult("It is not recorded.", [], None)
    assert_nothing_committed(repo, base)


def test_write_without_established_is_sent_back(app, repo):
    r = explore(app, [write_gates(), answer("Four."), answer("Four.", GATES)])
    assert NOT_LISTED in last_message(app, 2)
    assert r.established == [GATES] and r.prompt == 2


def test_changing_the_header_date_is_a_lint_error(app, repo):
    current = read_text(app.world / "current.md")
    later = current.replace("100-01-01", "100-02-01")

    def write(content, id):
        return use("write_files", {"files": [{"path": "current.md", "content": content}]}, id)

    explore(app, [write(later, "t1"), answer("Four.", GATES),
                  write(current + GATES + "\n", "t2"), answer("Four.", GATES)])
    assert "- current.md: " in last_message(app, 2)
    assert repo.show("P-0002", "current.md") == current + GATES + "\n"


def test_history_entry_after_today_is_refused_by_the_tool(app, repo):
    base = repo.head()
    entry = {"about": ["karth"], "from": None, "to": "100-01-02", "summary": "Karth fell.", "description": ""}
    explore(app, [use("history_add", {"entries": [entry]}, "a"), answer("Time will tell.")])
    result, = last_message(app, 1)
    assert result["is_error"] and "after the current date 100-01-01" in result["content"]
    assert_nothing_committed(repo, base)


def test_clarify_reply_reaches_the_model_once(app):
    asked = []

    def clarify(question):
        asked.append(question)
        return "The city."

    ask = {"question": "The city or the province?"}
    explore(app, [use("clarify", ask, "q1"), use("clarify", ask, "q2"), answer()], clarify=clarify)
    first, = last_message(app, 1)
    second, = last_message(app, 2)
    assert json.loads(first["content"]) == {"reply": "The city."}
    assert second["is_error"] and "already asked" in second["content"]
    assert asked == ["The city or the province?"]


def test_second_run_is_given_the_clarification(app, repo):
    bad = answer("")
    ask = use("clarify", {"question": "Which Karth?"}, "q")
    explore(app, [ask, bad, bad, bad, answer()], clarify=lambda q: "The city.")
    assert "The city." in section(sent_input(app, 4), "settled")


@pytest.mark.parametrize("responses,message", [
    ([write_gates(), *[answer("")] * 3] * 2, "The Chronicler's answer was still invalid after its corrections."),
    ([write_gates(), *[answer("Four.")] * 4] * 2,
     "The world's files were still wrong after the Chronicler's revisions."),
])
def test_failure_resets_and_raises_step_error(app, repo, responses, message):
    history.defer_reads(app.local_dir, ["h-000001"])
    base = repo.head()
    with pytest.raises(StepError) as e:
        explore(app, responses)
    assert str(e.value) == message
    assert_nothing_committed(repo, base)
    assert repo.changed_paths(base) == [] and pending_reads(app) == {"h-000001": 1}


@pytest.mark.parametrize("target", ["history.commit_reads", "commit_main", "tag_prompt"])
def test_explore_that_cannot_be_saved_is_undone(app, repo, monkeypatch, target):
    history.defer_reads(app.local_dir, ["h-000001"])
    base = repo.head()

    def refuse(*args):
        raise OSError("disk full")

    if target == "history.commit_reads":
        monkeypatch.setattr(f"src.explore.{target}", refuse)
    else:
        monkeypatch.setattr(repo, target, refuse)
    with pytest.raises(StepError) as e:
        explore(app, ESTABLISH)
    assert str(e.value) == "The Explore result could not be saved: disk full"
    assert_nothing_committed(repo, base)
    assert repo.changed_paths(base) == [] and pending_reads(app) == {"h-000001": 1}


def test_failed_push_keeps_the_result(app, repo, tamper):
    history.defer_reads(app.local_dir, ["h-000001"])
    tamper.break_remote()
    r = explore(app, ESTABLISH)
    assert (r.prompt, r.established) == (2, [GATES])
    assert r.warning.startswith("The Explore result is saved, but it could not be pushed to the remote: git push ")
    assert r.warning.endswith(" Push it with git before the next action.")
    assert r.warning not in r.text()
    assert repo.live_prompts() == [1, 2] and repo.is_clean() and not pending(app).exists()


def test_explore_schema():
    assert EXPLORE_SCHEMA["required"] == ["reply", "established"]
    assert EXPLORE_SCHEMA["properties"]["established"] == {"type": "array", "items": {"type": "string"}}
    assert EXPLORE_SCHEMA["additionalProperties"] is False


@pytest.mark.parametrize("reply,established,bad", [
    ("word " * L.reply_words, [], []),
    ("word", ["One.", "Two."], []),
    ("", [], ["reply"]),
    ("word " * (L.reply_words + 1), [], ["reply"]),
    ("word", ["  "], ["established"]),
    ("word", ["One.", "two\nlines"], ["established"]),
    ("word", ["One.\n"], ["established"]),
])
def test_check_answer(reply, established, bad):
    errors = check_answer({"reply": reply, "established": established}, L)
    assert [e.split(":")[0] for e in errors] == bad
