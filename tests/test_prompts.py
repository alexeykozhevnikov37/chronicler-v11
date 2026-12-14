"""Pins on the shipped prompts in prompts/: stand-alone text, schema-true examples, caps equal to Limits."""
import json
import re
from pathlib import Path

import jsonschema
import pytest

from chronicler.chron import KINDS
from chronicler.config import Limits
from chronicler.report import REPORT_SCHEMA
from chronicler.roles import DOMAIN_ROLES, FOLDER
from chronicler.verdict import VERDICT_SCHEMA

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
MODE_PROMPTS = ["Domain-explore-prompt.md", "Continuity-preflight-prompt.md"]
ROLE_IDS = ["environment", "arcana", "population", "economy", "culture", "factions", "conflict"]
DOMAIN_FILES = {r: f"{r.capitalize()}-system-prompt.md" for r in ROLE_IDS}
DOMAIN_PARAMS = [pytest.param(r, id=r) for r in ROLE_IDS]


def read(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


def report_example(text: str) -> dict:
    """Parse the first fenced json block of a prompt."""
    m = re.search(r"```json\n(.*?)\n```", text, re.S)
    assert m, "no json block"
    return json.loads(m.group(1))


# --- mode prompts -------------------------------------------------------------

@pytest.mark.parametrize("name", MODE_PROMPTS)
def test_mode_prompt_exists_and_stands_alone(name):
    text = read(name)
    assert text.startswith("# ")
    assert "## Role" in text and "## Report format" in text
    assert "{world_stub}" not in text
    assert not re.search(r"\bskills?\b", text, re.I)


def test_explore_prompt_example_matches_schema():
    jsonschema.validate(report_example(read("Domain-explore-prompt.md")), REPORT_SCHEMA)


def test_preflight_prompt_example_matches_schema():
    jsonschema.validate(report_example(read("Continuity-preflight-prompt.md")), VERDICT_SCHEMA)


def test_explore_prompt_cap_matches_limits():
    caps = re.findall(r"at most (\d+) files", read("Domain-explore-prompt.md"))
    assert caps and {int(c) for c in caps} == {Limits().explore_files}


def test_explore_prompt_states_its_limits():
    text = read("Domain-explore-prompt.md")
    assert f"at most {Limits().explore_files} files" in text
    assert "one line" in text and "observations" in text
    assert "`list_files`" in text


def test_preflight_prompt_lists_all_four_statuses():
    text = read("Continuity-preflight-prompt.md")
    for status in ("accepted", "declined", "unclear", "needs_confirmation"):
        assert f"`{status}`" in text


# --- domain prompts -----------------------------------------------------------

@pytest.mark.parametrize("role", DOMAIN_PARAMS)
def test_domain_prompt_has_no_stale_text(role):
    text = read(DOMAIN_FILES[role])
    assert "{world_stub}" not in text
    assert "chronicle-domain" not in text
    assert "`needs`" not in text
    assert not re.search(r"\b(git|commit|commits|committed)\b", text, re.I)


@pytest.mark.parametrize("role", DOMAIN_PARAMS)
def test_domain_report_example_matches_schema(role):
    jsonschema.validate(report_example(read(DOMAIN_FILES[role])), REPORT_SCHEMA)


@pytest.mark.parametrize("role", DOMAIN_PARAMS)
def test_domain_report_example_is_a_free_text_report(role):
    ex = report_example(read(DOMAIN_FILES[role]))
    assert ex["headline"].strip() and ex["report"].strip()
    assert isinstance(ex["entities"], list)
    assert "events" not in ex
    for out in ex["inbox_out"]:
        assert out["to"] in DOMAIN_ROLES


@pytest.mark.parametrize("role", DOMAIN_PARAMS)
def test_domain_prompt_caps_match_limits(role):
    text, lim = read(DOMAIN_FILES[role]), Limits()
    for pat, want in ((r"about (\d+) entries", lim.tech_entries),
                      (r"(\d+) lines", lim.observations_max)):
        for n in re.findall(pat, text):
            assert int(n) == want, (pat, n)
    for n in re.findall(r"(\d+) words", text):
        assert int(n) in (lim.body_words, lim.report_words), n
    for n in re.findall(r"(\d+) characters", text):
        assert int(n) in (lim.summary_chars, lim.observation_chars, lim.headline_prompt_chars), n
    for n in re.findall(r"at most (\d+) files", text):
        assert int(n) in (lim.explore_files,)
    assert re.search(rf"{lim.body_words} words", text), "the body cap is stated"
    assert re.search(rf"{lim.report_words} words", text), "the report cap is stated"


@pytest.mark.parametrize("role", DOMAIN_PARAMS)
def test_domain_prompt_states_the_observations_rules(role):
    text = read(DOMAIN_FILES[role])
    assert f"observations/{FOLDER[role]}.md" in text
    assert "The following observations are true on" in text
    assert f"{Limits().observations_max} lines" in text


@pytest.mark.parametrize("role", DOMAIN_PARAMS)
def test_domain_prompt_dates_are_full(role):
    text = read(DOMAIN_FILES[role])
    assert not re.search(r"(?<![\d-])\d{1,2}-\d\d(?![\d-])", text)
    for d in re.findall(r"(?<![\d-])\d+-\d\d-\d\d(?![\d-])", text):
        y, m, day = d.split("-")
        assert len(m) == 2 and len(day) == 2 and 1 <= int(m) <= 99 and 1 <= int(day) <= 99


@pytest.mark.parametrize("role", DOMAIN_PARAMS)
def test_domain_prompt_names_every_tool(role):
    text = read(DOMAIN_FILES[role])
    for tool in ("read_necessary_files", "read_files", "write_files", "list_files", "touch_files",
                 "replace_in_files"):
        assert f"`{tool}`" in text
    para = next(p for p in text.split("\n\n") if "`read_necessary_files`" in p)
    assert "`read_files`" in para and "`write_files`" in para and "`list_files`" in para
    assert "`touch_files`" in para and "`replace_in_files`" in para
    assert "Use `touch_files` for files with no change" in para
    assert "Prefer `replace_in_files` for small edits instead of `write_files`" in para
    assert re.search(r"(app|Chronicler) calls `read_necessary_files` for you at the start", para)


@pytest.mark.parametrize("role", DOMAIN_PARAMS)
def test_domain_prompt_has_no_skill_or_mode_branch(role):
    text = read(DOMAIN_FILES[role])
    assert not re.search(r"\bskills?\b", text, re.I)
    assert not re.search(r"`mode`|explore", text, re.I)


# --- Continuity prompt --------------------------------------------------------

CONTINUITY = "Continuity-audit-prompt.md"


def test_continuity_prompt_has_no_stale_text():
    text = read(CONTINUITY)
    assert "{world_stub}" not in text
    assert "chronicle-domain" not in text
    assert "`needs`" not in text
    assert not re.search(r"\b(git|commit|commits|committed)\b", text, re.I)
    assert "two tools" not in text


def test_continuity_example_matches_verdict_schema():
    jsonschema.validate(report_example(read(CONTINUITY)), VERDICT_SCHEMA)


def test_continuity_prompt_has_no_preflight_branch_or_skill():
    text = read(CONTINUITY)
    assert not re.search(r"\bskills?\b", text, re.I)
    assert report_example(text)["preflight"]["status"] == "none"
    assert "needs_confirmation" not in text and "`unclear`" not in text


def test_continuity_prompt_covers_genesis_audit():
    text = read(CONTINUITY)
    assert "genesis" in text.lower()
    assert "`genesis: true`" in text
    assert "their absence is never a violation" in text
    assert "Reports, a period, mandatory items and requests do not exist yet" in text
    assert "the Chronicler makes the one correction" in text
    assert "the owner of the file is the agent who would correct it" not in text


def test_continuity_caps_match_limits():
    text, lim = read(CONTINUITY), Limits()
    assert f"{lim.canon_world} world-level lines" in text
    assert f"{lim.canon_domain} lines" in text
    assert f"{lim.canon_boundaries} open boundaries" in text
    assert f"{lim.canon_decrees} standing decrees" in text
    assert f"{lim.canon_line_chars} characters" in text
    assert f"about {lim.tech_entries} entries" in text
    for pat, want in ((r"(\d+) world-level lines", lim.canon_world), (r"(\d+) open boundaries", lim.canon_boundaries),
                      (r"(\d+) standing decrees", lim.canon_decrees), (r"(\d+) lines", lim.canon_domain),
                      (r"(\d+) characters", lim.canon_line_chars), (r"about (\d+) entries", lim.tech_entries)):
        for n in re.findall(pat, text):
            assert int(n) == want, (pat, n)


# --- Chronicler prompts and the whole set -------------------------------------

CHRONICLER_FILES = sorted(p.name for p in PROMPTS.glob("Chronicler-*-prompt.md"))
ALL_FILES = sorted(p.name for p in PROMPTS.glob("*.md"))

# Every "above" / "below" in the shipped prompts points into the prompt's own text. A new use
# fails the test until a human reads it and lists it here.
SELF_REFERENCES = {
    "Chronicler-end_of_tick-prompt.md": ["as described above"],
    "Chronicler-genesis-fix-prompt.md": ["a number above the highest", "the format below"],
    "Chronicler-explore_answer-prompt.md": ["The examples below"],
    "Chronicler-span-prompt.md": ["on the scale below", "(see above)"],
    "Continuity-preflight-prompt.md": ["cases below", "a case below", "four sources above", "Every key below"],
    "Continuity-audit-prompt.md": ["the Genesis audit, below", "listed above", "Genesis audit above",
                                    "nowhere above", "Every key below"],
}
for _n in ALL_FILES:
    if _n.endswith(("-system-prompt.md", "-audit-prompt.md", "-explore-prompt.md")):
        SELF_REFERENCES.setdefault(_n, []).append("Every key below")


@pytest.mark.parametrize("kind", KINDS)
def test_every_chronicler_kind_has_a_written_prompt(kind):
    text = read(f"Chronicler-{kind}-prompt.md")
    assert text.startswith("# Chronicler")
    assert len(text) > 2000
    assert "Placeholder" not in text


def test_no_prompt_without_a_kind():
    names = {f"Chronicler-{k}-prompt.md" for k in KINDS}
    assert set(CHRONICLER_FILES) <= names


def test_route_prompt_has_no_recall_path():
    text = read("Chronicler-explore_route-prompt.md")
    assert "`ask`" in text
    for gone in ("recall", "not_recorded", "records"):
        assert gone not in text


def test_chronicle_prompt_forbids_suggesting_the_next_action():
    assert "Never suggest what the user should do next" in read("Chronicler-chronicle-prompt.md")


@pytest.mark.parametrize("name", CHRONICLER_FILES)
def test_chronicler_prompts_carry_no_stub_text(name):
    assert "{world_stub}" not in read(name)


@pytest.mark.parametrize("name", ALL_FILES)
def test_prompts_never_mention_each_other(name):
    text = read(name)
    for other in ALL_FILES:
        assert other not in text and other[:-3] not in text
    for stem in ("-system-prompt", "-audit-prompt", "-explore-prompt", "-preflight-prompt"):
        assert stem not in text
    assert not re.search(r"Chronicler-(%s)\b" % "|".join(KINDS), text)
    assert not re.search(r"\bskills?\b", text, re.I)
    rest = text
    for phrase in SELF_REFERENCES.get(name, []):
        rest = rest.replace(phrase, "")
    assert not re.search(r"\b(above|below)\b", rest, re.I), "a new above/below: read it, then list it"


@pytest.mark.parametrize("role", DOMAIN_PARAMS)
def test_role_prompts_describe_only_their_own_calls(role):
    assert not re.search(r"explore|preflight", read(DOMAIN_FILES[role]), re.I)


def test_no_prompt_speaks_of_events_as_a_field():
    for name in ALL_FILES:
        text = read(name)
        for word in ("`events`", "upstream_events", "caused_by", "importance"):
            assert word not in text, (name, word)


def test_continuity_prompt_names_no_other_call_kind():
    text = read(CONTINUITY)
    for phrase in ("preflight call", "in a preflight", "before a decree"):
        assert phrase not in text


def test_every_required_prompt_file_exists_in_the_repository():
    from chronicler.config import PROMPTS_DIR
    from chronicler.prompts import required_prompt_names, verify_prompts
    verify_prompts(PROMPTS_DIR)
    assert set(required_prompt_names()) == set(ALL_FILES)


def test_missing_prompt_fails_fast_and_names_the_file(tmp_path):
    from chronicler.config import PROMPTS_DIR
    from chronicler.prompts import verify_prompts
    for f in PROMPTS_DIR.glob("*.md"):
        if f.name != "Continuity-audit-prompt.md":
            (tmp_path / f.name).write_text("x\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="Continuity-audit-prompt.md"):
        verify_prompts(tmp_path)


def test_loading_a_missing_prompt_raises(tmp_path):
    from chronicler.call import load_system_prompt
    with pytest.raises(FileNotFoundError, match="Continuity-audit-prompt.md"):
        load_system_prompt(tmp_path, "continuity", "audit")


def test_continuity_audit_call_uses_the_audit_prompt():
    from chronicler.prompts import role_prompt_name
    assert role_prompt_name("continuity", "audit") == "Continuity-audit-prompt.md"
    assert role_prompt_name("continuity", "preflight") == "Continuity-preflight-prompt.md"
    assert role_prompt_name("economy", "explore") == "Domain-explore-prompt.md"
    assert role_prompt_name("economy", "tick") == "Economy-system-prompt.md"


def test_compose_system_starts_with_the_units_text(tmp_path):
    from chronicler.prompts import compose_system
    (tmp_path / "Units-SI.md").write_text("UNITS=SI\n", encoding="utf-8")
    (tmp_path / "Units-US.md").write_text("UNITS=US\n", encoding="utf-8")
    (tmp_path / "X-prompt.md").write_text("BODY\n", encoding="utf-8")
    assert compose_system(tmp_path, "X-prompt.md", "SI") == "UNITS=SI\n\nBODY\n"
    assert compose_system(tmp_path, "X-prompt.md", "US") == "UNITS=US\n\nBODY\n"


def test_the_real_units_files_exist_and_differ():
    from chronicler.prompts import required_prompt_names
    si, us = read("Units-SI.md"), read("Units-US.md")
    assert si != us and si.endswith("\n") and us.endswith("\n")
    assert "Celsius" in si and "Fahrenheit" in us
    assert {"Units-SI.md", "Units-US.md"} <= set(required_prompt_names())


def test_only_agent_prompts_mention_read_necessary_files():
    """The app inserts the call for a sub-agent, and the tool is offered to it; the Chronicler model has no such tool."""
    from chronicler.prompts import role_prompt_name
    from chronicler.roles import ROLES
    agent_prompts = {role_prompt_name(r) for r in ROLES} | set(MODE_PROMPTS)
    for path in sorted(PROMPTS.glob("*.md")):
        mentions = "read_necessary_files" in path.read_text(encoding="utf-8")
        assert mentions == (path.name in agent_prompts), path.name


def test_tone_guideline_reads_the_file_and_is_empty_otherwise(tmp_path):
    from chronicler.prompts import tone_guideline
    (tmp_path / "Tone-epic.md").write_text("Sing it.\n", encoding="utf-8")
    (tmp_path / "Tone-realistic.md").write_text("  \n", encoding="utf-8")
    assert tone_guideline(tmp_path, "epic") == "Sing it.\n"
    assert tone_guideline(tmp_path, "intrigue") == ""        # no file
    assert tone_guideline(tmp_path, "realistic") == ""       # blank file
    assert tone_guideline(tmp_path, None) == "" and tone_guideline(None, "epic") == ""
    assert tone_guideline(tmp_path, "epic", "ignored note") == "Sing it.\n"


def test_the_note_of_the_other_tone_is_its_guideline(tmp_path):
    from chronicler.prompts import tone_guideline
    assert tone_guideline(tmp_path, "other", "  Dry and grim \n") == "Dry and grim"
    assert tone_guideline(tmp_path, "other", "") == "" and tone_guideline(tmp_path, "other") == ""


def test_the_four_tone_files_are_required_and_exist():
    from chronicler.config import TONE_DIR
    from chronicler.prompts import required_prompt_names, required_tone_names, verify_tones
    names = required_tone_names()
    for tone in ("all-round", "epic", "realistic", "intrigue"):
        assert f"Tone-{tone}.md" in names
        assert (TONE_DIR / f"Tone-{tone}.md").is_file()
        assert not (PROMPTS / f"Tone-{tone}.md").exists()
    assert "Tone-other.md" not in names
    assert not [n for n in required_prompt_names() if n.startswith("Tone-")]
    verify_tones(TONE_DIR)


def test_missing_tone_file_fails_fast_and_names_the_file(tmp_path):
    from chronicler.prompts import verify_tones
    for n in ("all-round", "epic", "realistic"):
        (tmp_path / f"Tone-{n}.md").write_text("x\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="Tone-intrigue.md"):
        verify_tones(tmp_path)


# --- Genesis prompts: one for the world files, one per domain, one for the general canon ----------

GENESIS_DOMAIN_FILES = {r: f"Chronicler-genesis-{r}-prompt.md" for r in ROLE_IDS}


@pytest.mark.parametrize("role", DOMAIN_PARAMS)
def test_genesis_domain_prompts_state_the_caps(role):
    text, lim = read(GENESIS_DOMAIN_FILES[role]), Limits()
    assert f"at most {lim.genesis_entities} entity files" in text
    assert f"observations/{FOLDER[role]}.md" in text
    assert f"{lim.observations_max} lines" in text and f"{lim.observation_chars} characters" in text
    canon = f"canon/{FOLDER[role]}"
    if role in ("population", "conflict"):
        assert canon not in text
    else:
        assert f"{canon}.md" in text
        assert f"{lim.canon_line_chars} characters" in text


def test_general_canon_prompt_states_the_caps():
    text, lim = read("Chronicler-genesis-general-canon-prompt.md"), Limits()
    assert f"at most {lim.canon_world}" in text
    assert f"at most {lim.canon_boundaries}" in text
    assert f"{lim.canon_line_chars} characters" in text
    assert "canon/general.md" in text


def test_genesis_prompts_state_only_limits_values():
    lim = Limits()
    allowed = {lim.genesis_entities, lim.observations_max, lim.observation_chars, lim.canon_line_chars,
               lim.canon_world, lim.canon_boundaries, lim.canon_domain, lim.tech_entries, lim.summary_chars,
               lim.body_words, lim.traits_max}
    for name in [*GENESIS_DOMAIN_FILES.values(), "Chronicler-genesis-general-canon-prompt.md"]:
        text = read(name)
        for pat in (r"at most (\d+)", r"(\d+) (?:lines|characters|words|entries|entity files)"):
            for n in re.findall(pat, text):
                assert int(n) in allowed, (name, pat, n)
