# Chronicler v11 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor the app in `src/` from the multi-agent design (domain agents, Continuity, ticks, canon, entities) to the v11 design: one Chronicler model that writes a knowledge base, a current events file and an append-only history through tools, in one git working tree per world.

**Architecture:** The old engine is deleted first, so nothing of it can leak into the new one. Small pure modules for the three stores (`knowledge.py`, `current.py`, `history.py`) are built bottom-up, then the tools and the lint over them, then one driver for a call with tools (`call.py`) that the step, Explore and the Genesis world call share. The session and the PySide6 screens keep their shape and are adapted last.

**Tech Stack:** Python ≥ 3.11, `anthropic` (streamed requests, strict tools, JSON output format), `jsonschema`, `pyyaml`, PySide6, git CLI; pytest, pytest-qt, pytest-xdist.

**Spec:** `docs/specs/chronicler-v11.md`. Section numbers (§) below refer to it. Read the sections a task names before starting the task.

## Global Constraints

- The Python package is `src` (`from src.x import y`, `python -m src`). The project, the gui script, the loggers (`chronicler`, `chronicler.git`, `chronicler.ui`), `chronicler.log`, `.git/chronicler/`, `~/.chronicler/` and the `CHRONICLER_*` environment variables keep the name Chronicler.
- Every numeric limit lives in `src/config.py` (`Limits`). No literal caps elsewhere, including in tests of shipped prompts (compare with `Limits()`).
- Only `src/gitops.py` runs git. A change to a public `Repo` method changes `tests/fake_repo.py` and `tests/test_repo_contract.py` in the same commit.
- Dates are `Y-MM-DD` (`431-06-12`); a date before year 1 has a leading minus and is allowed only in history entries. There is no year 0.
- Paths inside a world are POSIX-style and relative to the world folder. Text files are UTF-8, use `\n` and end with a newline.
- The app does in code whatever code can do. The closed list of model calls is §12: `step`, `explore`, `genesis-sheet`, `genesis-world`, `intake`, `span`.
- Code is read, searched and edited with Serena tools only; Markdown with Read and Edit (CLAUDE.md). Do not create or switch git worktrees inside a session.
- Tests: `python -m pytest tests -q` (git faked). `python -m pytest tests -q --real-git` must pass in every task that touches `src/gitops.py` or `tests/fake_repo.py`.
- Each task ends with one commit. Commit messages are short and imperative.
- Where the plan decides something the spec leaves open (list below), the task that owns it adds the sentence to the spec section in the same commit.

### Decisions beyond the spec

| Decision | Owner |
|---|---|
| The configuration file is `chronicler.toml` in the application folder (the parent of `src/`); `CHRONICLER_CONFIG` overrides the path (§14). | Task 3 |
| `knowledge/boundaries.md` at Genesis is `# Boundaries\nWhat this world deliberately leaves undefined.\n`. Besides its two first lines and blank lines it holds boundary lines only (§5.2). | Task 6 |
| The tools write every file with `\r\n` and `\r` turned into `\n` and with one trailing newline (§7). | Task 9 |
| `history_read` and `read_files` answer per item: found ones in `entries`/`files`, the others in `errors`; only found history entries are counted as read (§7). | Task 9 |
| History reads of a call that failed are not counted (§5.4, §8.6). | Task 12 |
| Note errors in Intake's answer are sent back like any invalid answer, at most `Limits.answer_corrections` times, instead of once (§8.2). | Task 13 |
| An Explore that commits has the subject `[<world>] P-NNNN <date> \| Explore` and writes no chronicle entry (§8.5). | Task 15 |
| In Explore, `established` is non-empty exactly when the call changed a store; a mismatch is sent back as a lint error (§8.5). | Task 15 |
| Load world checks the lock when it lists; the guard runs when a world is opened, and its reason is then shown in the world's row (§13.2). | Task 18 |

## Review Focus

1. **Undo while the remote cannot be reached.** The user expects the notice with the git error, the world unchanged, and Undo to work once the remote is back. Test in Task 5.
2. **The app is closed while an Inquiry block waits.** On the next open the message reads "Abandoned when the Chronicler was closed.", the world is at its last tag and no half-written file is left. Test in Task 17.
3. **Explore says it established a detail but wrote nothing (or wrote and said nothing).** The user must never be told an unrecorded detail. Test in Task 15.
4. **A label that is a prefix of another word.** `karth` must not pick entries for a text about "Karthage"; `grey-fever` must match "Grey Fever", "grey-fever" and "GREY FEVER". Test in Task 7.
5. **The model writes a file with Windows line ends, without a final newline, or to a path such as `knowledge/../world.yaml` or `knowledge\x.md`.** The first two are repaired silently; the last two are refused and nothing is written. Tests in Task 9.

## File structure after the plan

```
src/
  __main__.py      entry: python -m src
  textio.py        unchanged
  calendar.py      + dates before year 1
  schemas.py       unchanged
  config.py        Limits (§11), Settings, AppConfig, models and efforts per call kind
  prefs.py         units and register
  prompts.py       the six prompt names, compose_system, verify_prompts
  gitops.py        one working tree; no agent folder, no call branches
  worlds.py        worlds home, world id, list of worlds
  world.py         world sheet schema and checks, world.yaml from the sheet
  state.py         state.yaml: date, last_span
  notes.py         world_notes.md (kept)
  knowledge.py     knowledge files and boundaries: parse and check   (new)
  current.py       current.md: parse and check                        (new)
  history.py       history.jsonl, find, labels, read counts, prefetch  (new)
  chronicle.py     chronicle entry files                              (new)
  inputs.py        the second system block and the input message (§6)  (new)
  tools.py         WorldTools: the ten tools of §7                    (rewritten)
  lint.py          lint of the working tree (§10)                     (rewritten)
  runner.py        Conversation: request loop, cache, cut-offs
  chron.py         a call without tools: structured, corrected, retried
  engine.py        App: what every engine function is handed            (new)
  call.py          a call with tools: corrections, lint revisions, retry (rewritten)
  blocks.py        ChoiceBlock and Choice of the Inquiry
  actions.py       intake, span choice, Observe and Intervene         (rewritten)
  step.py          one step (§8.3)                                     (rewritten)
  explore.py       Explore (§8.5)                                      (rewritten)
  genesis.py       GenesisFlow (§8.8)
  messages.py      message log
  session.py       WorldSession: what the UI talks to
  logs.py          log files and call lines
  ui/              app, menu, runner, texts, world_view, actions_view, genesis_view, debug_view
prompts/           six Chronicler-*-prompt.md, Units-SI.md, Units-US.md
```

Deleted for good: `brief, canon, decree, dossier, entity, inbox, index, narrate, observations, packet, policy, record, report, reports, roles, technology, tick, verdict` and their tests; every old prompt; the tone setting.

---

### Task 1: Finish the `chronicler` → `src` rename of code paths

The code lives in `src/` but still imports `chronicler.*`, and `pyproject.toml` still names a `chronicler` package, so nothing imports today.

**Files:**
- Modify: every `.py` under `src/` and `tests/` that has `from chronicler`, `import chronicler` or a `"chronicler.<module>.<name>"` monkeypatch target
- Modify: `pyproject.toml`, `README.md`, `.serena/memories/core.md`, `.serena/memories/suggested_commands.md`

**Interfaces:**
- Produces: importable package `src`; console script `chronicler = "src.ui.app:main"`.

- [ ] **Step 1: Replace import paths.** `from chronicler.` → `from src.`, `import chronicler` → `import src` (and uses of the bare module name that follow it), monkeypatch and `importlib` targets `"chronicler.<module>…"` → `"src.<module>…"`. Relative imports (`from .x`) stay.
- [ ] **Step 2: Leave these untouched:** logger names (`"chronicler"`, `"chronicler.git"`, `"chronicler.ui"`), `chronicler.log`, `.git/chronicler`, `.chronicler`, `chronicler.toml`, `CHRONICLER_CONFIG`, `CHRONICLER_LOG_DIR`, `CHRONICLER_PREFS`, `IDENTITY_NAME`, `IDENTITY_EMAIL`, model keys.
- [ ] **Step 3: `pyproject.toml`:** `[project.gui-scripts] chronicler = "src.ui.app:main"`; `[tool.setuptools] packages = ["src", "src.ui"]`. `name = "chronicler"` stays.
- [ ] **Step 4: Docs:** README Launch line becomes `chronicler    # or: python -m src`; the two Serena memories say `python -m src`.
- [ ] **Step 5: Verify.**

Run: `pip install -e ".[dev]"`, then `python -c "import src.ui.app, src.session, src.genesis"` — expected: no output.
Run a search for `from chronicler|import chronicler|"chronicler\.[a-z_]+\.[A-Za-z_]` in `src/` and `tests/` — expected: no match.
Run: `python -m pytest tests -q -x --co -q` — expected: collection without import errors.
Run: `python -m pytest tests -q` and note the result in the commit body. Failures in tests of the old design are not fixed: Task 2 deletes them.

- [ ] **Step 6: Commit** `rename the package to src`.

---

### Task 2: Remove the old engine, its tests and its prompts

Pure deletion, plus a new test world. After this task only the modules that survive unchanged are tested; the modules that later tasks adapt stay on disk, unimportable, and their tests are kept out of collection by an explicit list that later tasks shrink.

**Files:**
- Delete (src): `brief.py canon.py decree.py dossier.py entity.py inbox.py index.py narrate.py observations.py packet.py policy.py record.py report.py reports.py roles.py technology.py tick.py verdict.py` and the modules that are rewritten from nothing: `tools.py lint.py call.py step.py actions.py explore.py state.py`
- Delete (tests): `test_audit test_blocks test_brief test_call test_call_flow test_canon test_continuity_call test_decree test_dossier test_entity test_explore test_final_fixes test_followup test_inbox test_index test_inquiry test_lint test_narrate test_observations test_packet test_policy test_record test_report test_reports test_state test_step test_technology test_tick test_tools test_verdict test_actions test_world_root test_fixture_backend` (`.py`)
- Delete (prompts): every file in `prompts/` except `Units-SI.md` and `Units-US.md`
- Delete: every `__pycache__` folder under `src/` and `tests/` (untracked; they hold bytecode of deleted modules)
- Modify: `tests/conftest.py`, `tests/fakes.py`, `tests/repo_builders.py`

**Interfaces:**
- Produces (tests): fixture `world(tmp_path) -> Path` in the v11 layout; `tests/fakes.py` exports `text(s)`, `tool(name, input, id)`, `response(*blocks, stop="end_turn", usage=None)`, `FakeClient(responder)` and new `final(obj) -> response` (a response whose one text block is `json.dumps(obj)`); `collect_ignore` in `tests/conftest.py`.

- [ ] **Step 1: Delete the files listed above.**
- [ ] **Step 2: Cut `tests/fakes.py` down** to `text`, `tool`, `response`, `_FakeStream`, `FakeClient`, and add `final(obj)`. Everything about roles, briefs, reports, verdicts and decrees goes.
- [ ] **Step 3: Rewrite the `world` fixture** in `tests/conftest.py`. It writes exactly these files under `tmp_path / "worlds" / "testia"`:

```
world.yaml         name: Testia, known_world: false, magic: low, magic_notes: "", start_date: 100-01-01,
                   calendar: months M01..M12 of 30 days; seasons Spring M01-M03, Summer M04-M06,
                   Autumn M07-M09, Winter M10-M12
world_notes.md     - [n-01] Name new towns after rivers. (source: P-0001)
state.yaml         date: 100-01-01 / last_span: null
knowledge/boundaries.md
                   # Boundaries
                   What this world deliberately leaves undefined.
                   (blank)
                   - [b-01] What lies beyond the Western Sea
knowledge/lands.md # Lands
                   The regions of Testia and their nature.
                   (blank)
                   Karth is a walled city on the river Ael.
current.md         Current as of 100-01-01.
                   (blank)
                   ## Ongoing
                   - Karth: besieged by the League since spring
                   (blank)
                   ## Karth
                   The garrison counts 900.
history.jsonl      {"id": "h-000001", "about": ["karth"], "from": "90-03-01", "to": "90-03-01",
                    "summary": "Karth was founded on the river Ael.", "description": "Settlers from the coast raised the first wall.",
                    "recorded": "100-01-01", "prompt": "P-0001", "replaces": null}
chronicle/P-0001-100-01-01.md
                   ---
                   prompt: P-0001
                   period: {from: 100-01-01, to: 100-01-01}
                   headline: The world begins
                   ---
                   Grain fills the valleys of Testia.
```

- [ ] **Step 4: Trim the rest of `tests/conftest.py`.** Keep `pytest_addoption`, `pytest_collection_modifyitems`, `repo_cls`, `git_env`, `repo`, `tamper`. `repo_backend` patches only `src.gitops.Repo` for now. Remove `prompts`, `tones`, `app`, `settings` (later tasks add their own) and add:

```python
collect_ignore = [
    "ui", "test_config.py", "test_prefs.py", "test_prompts.py", "test_notes.py", "test_logs.py",
    "test_worlds.py", "test_runner.py", "test_chron.py", "test_genesis.py", "test_session.py",
]
```

- [ ] **Step 5: Adapt `tests/test_repo_contract.py` and `tests/test_gitops.py`** only where they name a file of the old test world (use `knowledge/lands.md`, `current.md`).
- [ ] **Step 6: Verify.**

Run: `python -m pytest tests -q` — expected: PASS (`test_calendar`, `test_messages`, `test_schemas`, `test_gitops`, `test_repo_contract`).
Run: `python -m pytest tests -q --real-git` — expected: PASS.

- [ ] **Step 7: Commit** `remove the multi-agent engine, its tests and prompts`.

---

### Task 3: Configuration, preferences and prompt names

**Files:**
- Modify: `src/config.py`, `src/prefs.py`, `src/prompts.py`, `src/notes.py` (import path only, if needed)
- Test: `tests/test_config.py`, `tests/test_prefs.py`, `tests/test_prompts.py` (all three rewritten), `tests/test_notes.py` (kept)
- Modify: `tests/conftest.py` (remove the four files from `collect_ignore`; add fixtures)

**Interfaces:**
- Produces:
  - `prompts.CALL_KINDS = ("step", "explore", "genesis-sheet", "genesis-world", "intake", "span")`
  - `prompts.prompt_name(kind: str) -> str` → `f"Chronicler-{kind}-prompt.md"`; `prompts.required_prompt_names() -> list[str]` (six + `Units-SI.md`, `Units-US.md`); `prompts.verify_prompts(prompts_dir: Path) -> None` (raises `FileNotFoundError` naming every missing file); `prompts.compose_system(prompts_dir: Path, kind: str, units: str) -> str` (units text, blank line, prompt text)
  - `prefs.load_units`, `prefs.save_units` (kept); `prefs.load_register(path: Path, limits: Limits) -> int`; `prefs.save_register(path: Path, value: int) -> None`
  - `config.Limits` with exactly the fields below; `config.PROMPT_CACHE_TTL = "1h"`; `config.DEFAULT_MODELS`, `config.DEFAULT_EFFORT` keyed by call kind
  - `config.Settings(worlds_home, branch, remote, models, effort, prompts_dir, logs_dir, limits, units, register)`; `config.AppConfig(repo: Path, world: str, branch, remote, models, effort, prompts_dir, limits, units, register)`; `config.load_settings(path=None) -> Settings`; `config.world_config(s, world_id) -> AppConfig`
  - Fixtures: `prompts(tmp_path) -> Path` (the eight files, each `KIND=<kind>\n` or `UNITS=<u>\n`), `settings(tmp_path, prompts, git_env) -> Settings`

`Limits` fields and defaults (§11; the last group is the UI's and is kept from the old class):

```
span_min_days=1  span_max_years=1_000_000
kb_files=40  kb_file_chars=20_000  kb_total_chars=200_000  kb_description_chars=200  boundaries_max=15
current_chars=40_000  ongoing_max=20  ongoing_chars=200  ongoing_shown=7
history_summary_chars=150  history_description_chars=1000  history_about_max=8  label_chars=40
history_prefetch=40  history_recent_prompts=3  labels_shown=300
history_find_max=50  history_read_batch=20  history_add_batch=50  genesis_history=300
tool_batch_files=40  max_turns=50  cut_off_retries=2  answer_corrections=2  lint_revisions=3  call_retries=1
headline_chars=140  narrative_words=1500  reply_words=800
inquiries_per_step=2  brief_sentences=3  choice_options=3  option_chars=200  explore_questions=1
genesis_questions=3  imagined_items=40  notes_max=30  note_chars=200  chronicle_given=2
register_min=0  register_max=100  register_step=10  register_default=50
max_tokens=16_000  world_max_tokens=32_000
window_width=1200  window_height=800  load_rows=5  map_preview_px=240  button_width=140  hourglass_ms=500
span_edit_max=99_999_999  log_bytes=5_000_000  log_backups=3  close_wait_s=30.0
```

- [ ] **Step 1: Write the failing tests.**

```python
# tests/test_config.py
def test_limits_are_the_spec_values():
    l = Limits()
    assert (l.kb_files, l.kb_file_chars, l.kb_total_chars, l.kb_description_chars) == (40, 20_000, 200_000, 200)
    assert (l.history_prefetch, l.history_recent_prompts, l.labels_shown) == (40, 3, 300)
    assert (l.answer_corrections, l.lint_revisions, l.call_retries, l.cut_off_retries) == (2, 3, 1, 2)
    assert not hasattr(l, "calls_per_tick") and not hasattr(l, "canon_world")

def test_default_models_per_call_kind():
    assert set(DEFAULT_MODELS) == set(CALL_KINDS)
    assert DEFAULT_MODELS["step"] == DEFAULT_MODELS["genesis-world"] == "claude-sonnet-5-5"
    assert DEFAULT_MODELS["intake"] == DEFAULT_MODELS["span"] == "claude-haiku-5-5"

def test_settings_file_is_beside_the_application(monkeypatch, tmp_path):
    monkeypatch.delenv("CHRONICLER_CONFIG", raising=False)
    assert config.default_config_path() == Path(config.__file__).resolve().parent.parent / "chronicler.toml"

def test_unknown_limit_and_unknown_model_key_raise(tmp_path): ...   # ValueError "unknown limit: x" / "unknown call kind: x"
def test_toml_overrides_limits_models_effort_and_paths(tmp_path): ...
def test_settings_carry_units_and_register_from_prefs(tmp_path, monkeypatch): ...

# tests/test_prefs.py
def test_register_default_when_missing_invalid_or_off_step(tmp_path):
    p = tmp_path / "preferences.json"
    assert load_register(p, Limits()) == 50
    for bad in ('{"register": 55}', '{"register": 110}', '{"register": "x"}', "not json"):
        p.write_text(bad); assert load_register(p, Limits()) == 50

def test_saving_register_keeps_units(tmp_path):
    p = tmp_path / "preferences.json"; save_units(p, "US"); save_register(p, 80)
    assert (load_units(p), load_register(p, Limits())) == ("US", 80)

# tests/test_prompts.py
def test_required_names():
    assert sorted(required_prompt_names()) == sorted([f"Chronicler-{k}-prompt.md" for k in CALL_KINDS] + ["Units-SI.md", "Units-US.md"])
def test_verify_names_every_missing_file(tmp_path): ...
def test_compose_system_puts_units_first(prompts):
    assert compose_system(prompts, "step", "US") == "UNITS=US\n\nKIND=step\n"
```

- [ ] **Step 2: Run** `python -m pytest tests/test_config.py tests/test_prefs.py tests/test_prompts.py -q` — expected: FAIL (import errors).
- [ ] **Step 3: Implement.** In `config.py` remove every import of roles, tone and Chronicler kinds; add `default_config_path() -> Path`; the `[models]` and `[effort]` tables accept only call kinds; `DEFAULT_EFFORT = {k: "low" for k in CALL_KINDS}`; `load_settings` reads units and register with `prefs_path()`. In `prefs.py` delete `TONES`, `DEFAULT_TONE`, `clean_tone_note`, `load_tone`, `save_tone`. In `prompts.py` delete the role, genesis-kind and tone functions.
- [ ] **Step 4: Run** the three files and `tests/test_notes.py` — expected: PASS. Then `python -m pytest tests -q` — PASS.
- [ ] **Step 5: Spec.** Add the configuration path sentence to §14. **Commit** `configuration, preferences and prompt names of v11`.

---

### Task 4: Dates before year 1 and `state.yaml`

**Files:**
- Modify: `src/calendar.py`
- Create: `src/state.py`
- Test: `tests/test_calendar.py` (extend), `tests/test_state.py` (new)

**Interfaces:**
- Produces:
  - `calendar.parse_date(text: str) -> WorldDate` accepts `-?[0-9]+-MM-DD`; year 0 raises `ValueError`. `str(WorldDate(-44, 3, 15)) == "-44-03-15"`. `WorldDate` compares by `(year, month, day)` (`order=True`).
  - `Calendar.valid(d) -> bool` is true for a negative year with a real month and day.
  - Unchanged and relied on later: `Span`, `Period(start, end)` (start exclusive, end inclusive), `period_dict(cal, period) -> {"from", "to"}`, `Calendar.from_world`, `Calendar.add`, `Calendar.add_days`, `is_standard`.
  - `state.State(date: str, last_span: dict | None = None)`; `state.load_state(world: Path) -> State`; `state.save_state(world: Path, s: State) -> None` (keys `date`, `last_span` with `years`, `months`, `days`).

- [ ] **Step 1: Write the failing tests.**

```python
def test_negative_year_round_trip():
    d = parse_date("-44-03-15"); assert (d.year, d.month, d.day) == (-44, 3, 15); assert str(d) == "-44-03-15"
def test_year_zero_is_rejected():
    with pytest.raises(ValueError): parse_date("0-01-01")
def test_dates_order_across_year_one():
    assert parse_date("-2-12-30") < parse_date("-1-01-01") < parse_date("1-01-01")
def test_adding_a_month_clamps_the_day():          # standard calendar
    assert str(std.add(parse_date("431-01-31"), Span(months=1))) == "431-02-28"
def test_state_round_trip(tmp_path):
    save_state(tmp_path, State("431-06-30", {"years": 0, "months": 6, "days": 0}))
    assert load_state(tmp_path) == State("431-06-30", {"years": 0, "months": 6, "days": 0})
    assert (tmp_path / "state.yaml").read_bytes().endswith(b"\n")
```

- [ ] **Step 2: Run** `python -m pytest tests/test_calendar.py tests/test_state.py -q` — FAIL.
- [ ] **Step 3: Implement.** Date arithmetic (`add`, `add_days`, `days_between`) stays defined for years ≥ 1 only; nothing in v11 does arithmetic on a negative date.
- [ ] **Step 4: Run** — PASS. **Step 5: Commit** `dates before year 1; state.yaml holds date and last span`.

---

### Task 5: Git layer on one working tree

§5.1, §8.1, §8.7. The agent worktree and the call branches go; a failed call is undone with `reset_main`.

**Files:**
- Modify: `src/gitops.py`, `tests/fake_repo.py`, `tests/repo_builders.py`, `tests/test_repo_contract.py`, `tests/test_gitops.py`, `src/worlds.py`, `tests/test_worlds.py`, `tests/conftest.py` (un-ignore `test_worlds.py`; `repo_backend` also patches `src.worlds.Repo`)

**Interfaces:**
- Produces:
  - `Repo(main: Path, branch: str = "master", remote: str = "origin")`; `Repo.init(main, branch="master") -> Repo`
  - Removed: `agent`, `setup_agent_folder`, `start_call`, `commit_call`, `merge_call`, `finish_call`, `discard_call`, `call_branches`, `changed_files`, `changed_outside`, `restore_tree`, `_park_agent`, `_check_agent`, the `agent` parameter of `is_clean`
  - New: `Repo.changed_paths(ref: str) -> list[str]` — sorted POSIX paths that differ between the working tree and `ref`, untracked and deleted files included, `.git` excluded. `Repo.lock_info() -> str | None` — the text of the lock file when one exists, without taking the lock.
  - Kept: `local_dir`, `lock()`, `head`, `show(ref, path)`, `tag_date`, `subjects`, `last_subject`, `is_clean()`, `commit_count`, `commit_main(subject) -> str | None`, `commit_diff`, `reset_main(ref)`, `live_prompts`, `next_prompt`, `tag_prompt(n)`, `push_prompt(n)`, `fetch`, `guard() -> GuardResult`, `rewind() -> RewindResult`, `has_remote`
  - `rewind()` on a failed push raises `GitError` and leaves the local tags and `master` as they were before the call.
  - `worlds.WorldEntry(id, name, date, changed, blocked: str = "")`; `worlds.list_worlds(s) -> list[WorldEntry]` sets `blocked` from `lock_info()`; `AGENTS_DIR` is gone; `clean_unfinished` removes only the world folder.
  - `tests.repo_builders.build_genesis_repo(repo_cls, world, tmp_path, with_remote=True, main=None) -> Repo`

- [ ] **Step 1: Contract tests.** Delete the tests of the removed methods (`test_agent_folder_must_be_own_worktree`, `test_call_cycle`, every `merge`/`call`/`changed_files`/`changed_outside`/`restore_tree` test). Add:

```python
def test_changed_paths_lists_edits_new_and_deleted_files(any_repo):
    w = any_repo.main
    write_text(w / "current.md", "x\n"); write_text(w / "knowledge/new file.md", "y\n"); (w / "knowledge/lands.md").unlink()
    assert any_repo.changed_paths("P-0001") == ["current.md", "knowledge/lands.md", "knowledge/new file.md"]

def test_changed_paths_is_empty_on_a_clean_tree(any_repo):
    assert any_repo.changed_paths("P-0001") == []

def test_lock_info(any_repo):
    assert any_repo.lock_info() is None
    with any_repo.lock(): assert "pid=" in any_repo.lock_info()

def test_rewind_with_broken_remote_changes_nothing(any_repo, tamper):     # Review Focus 1
    # build P-0002 on top of P-0001 and push it, then:
    tamper.break_remote(); head = any_repo.head()
    with pytest.raises(GitError): any_repo.rewind()
    assert any_repo.live_prompts() == [1, 2] and any_repo.head() == head and any_repo.next_prompt() == 3

def test_guard_resets_unfinished_work_in_the_one_tree(any_repo):
    write_text(any_repo.main / "current.md", "half\n")
    g = any_repo.guard(); assert g.ok and g.abandoned.startswith("abandoned/")
    assert any_repo.changed_paths("P-0001") == []
```

- [ ] **Step 2: Run** `python -m pytest tests/test_repo_contract.py tests/test_gitops.py tests/test_worlds.py -q` and with `--real-git` — FAIL.
- [ ] **Step 3: Implement in `gitops.py`,** then mirror it in `fake_repo.py` (drop `_Model.agent_call`, `_agent_tree` and the overrides of removed methods). In `rewind`, when a push raises: delete the new `rewound/` tag, restore the `P-` tag, re-raise. `guard` no longer parks an agent folder or deletes call branches.
- [ ] **Step 4: `worlds.py`:** `Repo(folder, s.branch, s.remote)`; add the lock check to `list_worlds`; a `test_worlds.py` case asserts a locked world is listed with a non-empty `blocked`.
- [ ] **Step 5: Run** both test commands — PASS. **Step 6: Commit** `git layer works on one tree; rewind survives a failed push`.

---

### Task 6: Knowledge base and current events

§5.2, §5.3. Pure text modules: no git, no model.

**Files:**
- Create: `src/knowledge.py`, `src/current.py`
- Test: `tests/test_knowledge.py`, `tests/test_current.py`

**Interfaces:**
- Produces:
  - `knowledge.DIR = "knowledge"`, `knowledge.BOUNDARIES = "knowledge/boundaries.md"`, `knowledge.EMPTY_BOUNDARIES = "# Boundaries\nWhat this world deliberately leaves undefined.\n"`
  - `knowledge.is_path(path: str) -> bool` — `knowledge/<name>.md` with `<name>` matching `[a-z0-9-]+`
  - `knowledge.paths(world: Path) -> list[str]` (sorted); `knowledge.description(text: str) -> str` (the second line)
  - `knowledge.Boundary(id: str, text: str)`; `knowledge.parse_boundaries(text: str) -> list[Boundary]` (well-formed lines only)
  - `knowledge.check_file(path: str, text: str, limits: Limits) -> list[str]`; `knowledge.check_base(files: dict[str, str], limits: Limits) -> list[str]` (per-file checks plus count, total size, `boundaries.md` present). Messages start with `<path>: `.
  - `current.PATH = "current.md"`; `current.header_date(text: str) -> str | None`; `current.ongoing(text: str) -> list[tuple[str, str]]` (subject, what; well-formed lines of the first section); `current.check(text: str, expected_date: str, limits: Limits) -> list[str]`

Rules `check_file` enforces: line 1 is `# ` plus a non-empty title; line 2 is non-empty, not a heading, at most `kb_description_chars`; the file is at most `kb_file_chars` characters. For `boundaries.md` every other non-blank line matches `- \[b-\d{2,}\] \S.*`, ids are unique, and there are at most `boundaries_max`.

Rules `current.check` enforces: line 1 is exactly `Current as of <expected_date>.`; the first heading of the file is `## Ongoing`; every non-blank line of that section matches `- <subject>: <what>` (both non-empty), is at most `ongoing_chars` characters and there are at most `ongoing_max`; the file is at most `current_chars` characters. A section with no lines is valid.

- [ ] **Step 1: Write the failing tests.**

```python
# tests/test_knowledge.py
L = Limits()
def test_names(): assert is_path("knowledge/grey-fever2.md") and not any(map(is_path, ["knowledge/Karth.md", "knowledge/a/b.md", "knowledge/x.txt", "current.md", "knowledge/.md"]))
def test_good_file_has_no_errors(): assert check_file("knowledge/lands.md", "# Lands\nThe regions.\n\nText.\n", L) == []
def test_head_lines():
    assert "first line" in check_file("knowledge/a.md", "Lands\nx\n", L)[0]
    assert "second line" in check_file("knowledge/a.md", "# A\n\nbody\n", L)[0]
    assert "200" in check_file("knowledge/a.md", "# A\n" + "d" * 201 + "\n", L)[0]
def test_file_cap(): assert check_file("knowledge/a.md", "# A\nd\n" + "x" * 20_000, L)
def test_boundaries_form_duplicates_and_cap():
    head = EMPTY_BOUNDARIES + "\n"
    assert check_file(BOUNDARIES, head + "- [b-01] The far north\n", L) == []
    assert check_file(BOUNDARIES, head + "- the far north\n", L)
    assert check_file(BOUNDARIES, head + "- [b-01] a\n- [b-01] b\n", L)
    assert check_file(BOUNDARIES, head + "".join(f"- [b-{i:02d}] x\n" for i in range(1, 17)), L)
    assert parse_boundaries(head + "- [b-02] The far north\n") == [Boundary("b-02", "The far north")]
def test_base_caps_and_missing_boundaries():
    ok = {BOUNDARIES: EMPTY_BOUNDARIES}
    assert check_base(ok, L) == []
    assert any("boundaries.md" in e for e in check_base({"knowledge/a.md": "# A\nd\n"}, L))
    assert any("40" in e for e in check_base({**ok, **{f"knowledge/f{i}.md": "# A\nd\n" for i in range(40)}}, L))
    assert any("200000" in e or "200,000" in e for e in check_base({**ok, **{f"knowledge/f{i}.md": "# A\nd\n" + "x" * 19_000 for i in range(11)}}, L))

# tests/test_current.py
GOOD = "Current as of 431-06-30.\n\n## Ongoing\n- Karth: besieged by the League since spring\n\n## Karth\nThe garrison counts 900.\n"
def test_good(): assert check(GOOD, "431-06-30", L) == [] and header_date(GOOD) == "431-06-30"
def test_ongoing_rows(): assert ongoing(GOOD) == [("Karth", "besieged by the League since spring")]
def test_wrong_date(): assert "431-07-01" in check(GOOD, "431-07-01", L)[0]
def test_ongoing_must_be_the_first_section(): assert check(GOOD.replace("## Ongoing", "## Now"), "431-06-30", L)
def test_empty_ongoing_is_valid(): assert check("Current as of 1-01-01.\n\n## Ongoing\n", "1-01-01", L) == []
def test_line_form_length_count_and_cap():
    bad = lambda body: check("Current as of 1-01-01.\n\n## Ongoing\n" + body, "1-01-01", L)
    assert bad("- no colon here\n") and bad("- a: " + "x" * 200 + "\n") and bad("- a: b\n" * 21) and bad("- a: b\n\n## X\n" + "x" * 40_000)
```

- [ ] **Step 2: Run** `python -m pytest tests/test_knowledge.py tests/test_current.py -q` — FAIL.
- [ ] **Step 3: Implement** both modules. **Step 4: Run** — PASS.
- [ ] **Step 5: Spec** (§5.2 boundaries sentence). **Commit** `knowledge base and current events: parsing and checks`.

---

### Task 7: History

§5.4 and the `history_*` rows of §7.

**Files:**
- Create: `src/history.py`
- Test: `tests/test_history.py`

**Interfaces:**
- Consumes: `calendar.parse_date`, `Calendar.valid`, `WorldDate`, `Limits`.
- Produces:
  - `history.PATH = "history.jsonl"`, `history.READS = "history_reads.yaml"`, `history.PENDING = "pending_reads.yaml"` (in `.git/chronicler/`)
  - `history.Entry(id, about: list[str], from_: str | None, to: str, summary, description, recorded, prompt, replaces: str | None)`; `Entry.to_json() -> str` (keys in the order of the §5.4 table, `from` not `from_`, `ensure_ascii=False`); `Entry.row() -> dict` (`id, about, from, to, summary`)
  - `history.parse(text: str) -> list[Entry]` (raises `ValueError` naming the line number); `history.load(world: Path) -> list[Entry]`
  - `history.check_new(raws: list[dict], entries: list[Entry], cal: Calendar, today: WorldDate, limits: Limits) -> list[str]` — messages start with `entry <n>: ` (1-based position in `raws`)
  - `history.append(world: Path, raws: list[dict], recorded: str, prompt: int) -> list[str]` — the new ids, `h-%06d` following the last line
  - `history.replaced(entries) -> set[str]`
  - `history.find(entries, cal: Calendar, *, about: list[str] | None = None, from_: str | None = None, to: str | None = None, text: str | None = None, limit: int) -> tuple[list[Entry], int]`
  - `history.labels(entries, limit: int) -> list[tuple[str, int]]` — every line counts; most used first, ties by label
  - `history.label_occurs(label: str, text: str) -> bool`
  - `history.prefetch(entries, reads: dict[str, int], texts: list[str], recent_prompts: list[int], limits: Limits) -> list[Entry]`
  - `history.load_reads(world: Path) -> dict[str, int]`; `history.commit_reads(world: Path, local_dir: Path, ids: list[str]) -> None` (file counts + pending + `ids`, written sorted by id, pending file removed; writes nothing when all three are empty); `history.defer_reads(local_dir: Path, ids: list[str]) -> None`

Rules of `check_new` per entry: `about` has 1 to `history_about_max` labels, each `[a-z0-9]+(-[a-z0-9]+)*` and at most `label_chars`; `to` is a valid date of the calendar; `from` is `null` or a valid date not after `to`; `to` is not after `today`; `summary` is 1 to `history_summary_chars` characters on one line; `description` is at most `history_description_chars`; `replaces` is `null` or the id of an entry of `entries` that is not in `replaced(entries)` and is not named by an earlier entry of `raws`.

`find`: an entry passes `about` when it carries any of the labels; passes the range when `[from or −∞, to]` overlaps `[from_ or −∞, to or +∞]`; passes `text` when every whitespace-separated word occurs in summary or description, ignoring case. Replaced entries are left out. Order: `to` descending, then id descending. Returns the first `limit` and the number left out. At least one filter is the tool's rule (Task 9), not this function's.

`label_occurs`: the label's words (split at `-`) joined by `[- ]`, not preceded or followed by a word character, `re.IGNORECASE`.

`prefetch` fills up to `history_prefetch` in this order, each entry once, never a replaced one: (1) entries with a label that occurs in any of `texts`, `to` descending then id descending; (2) entries whose `prompt` is one of `recent_prompts` (`P-NNNN` form compared by number), id descending; (3) entries with a read count, count descending then id descending.

- [ ] **Step 1: Write the failing tests.** Use a helper `E(n, about, frm, to, prompt=1, replaces=None)` that builds an `Entry` with id `h-00000n`.

```python
def test_entry_json_key_order_and_unicode():
    e = E(1, ["karth"], None, "90-03-01"); e.summary = "Élan"
    assert e.to_json().startswith('{"id": "h-000001", "about": ["karth"], "from": null, "to": "90-03-01", "summary": "Élan"')
def test_append_numbers_after_the_last_line(world):
    ids = append(world, [RAW, RAW], "100-06-30", 2)
    assert ids == ["h-000002", "h-000003"] and load(world)[-1].prompt == "P-0002" and load(world)[-1].recorded == "100-06-30"
def test_check_new_good(): assert check_new([RAW], [], CAL, parse_date("100-01-01"), L) == []
@pytest.mark.parametrize("patch", [
    {"about": []}, {"about": ["a"] * 9}, {"about": ["Karth"]}, {"about": ["a" * 41]}, {"about": ["-a"]},
    {"to": "100-13-01"}, {"from": "95-01-01", "to": "94-01-01"}, {"to": "100-01-02"},
    {"summary": ""}, {"summary": "x" * 151}, {"summary": "a\nb"}, {"description": "x" * 1001}, {"replaces": "h-000099"}])
def test_check_new_bad(patch): assert check_new([{**RAW, **patch}], [], CAL, parse_date("100-01-01"), L)[0].startswith("entry 1: ")
def test_negative_from_is_valid(): assert check_new([{**RAW, "from": "-44-03-15"}], [], CAL, parse_date("100-01-01"), L) == []
def test_replaces_must_name_the_newest_of_a_chain():
    old, new = E(1, ["a"], None, "1-01-01"), E(2, ["a"], None, "1-01-01", replaces="h-000001")
    assert check_new([{**RAW, "replaces": "h-000001"}], [old, new], CAL, TODAY, L)
    assert check_new([{**RAW, "replaces": "h-000002"}], [old, new], CAL, TODAY, L) == []
    assert check_new([{**RAW, "replaces": "h-000002"}] * 2, [old, new], CAL, TODAY, L)[0].startswith("entry 2: ")
def test_find_filters_order_and_left_out():
    es = [E(1, ["karth"], "10-01-01", "20-01-01"), E(2, ["trade"], None, "15-01-01"), E(3, ["karth", "trade"], "30-01-01", "30-01-01")]
    assert [e.id for e in find(es, CAL, about=["karth"], limit=50)[0]] == ["h-000003", "h-000001"]
    assert [e.id for e in find(es, CAL, from_="21-01-01", limit=50)[0]] == ["h-000003"]
    assert [e.id for e in find(es, CAL, to="12-01-01", limit=50)[0]] == ["h-000002", "h-000001"]      # null from reaches back
    assert find(es, CAL, about=["karth", "trade"], limit=1) == ([es[2]], 2)
def test_find_text_all_words_any_case_and_skips_replaced(): ...
def test_labels_most_used_first(): assert labels([E(1, ["b", "a"], None, "1-01-01"), E(2, ["b"], None, "1-01-01")], 300) == [("b", 2), ("a", 1)]
def test_label_occurs_whole_words_hyphen_or_space():            # Review Focus 4
    assert all(label_occurs("grey-fever", t) for t in ["The Grey Fever spreads", "grey-fever", "GREY FEVER!"])
    assert not label_occurs("karth", "Karthage burns") and not label_occurs("grey-fever", "grey, fever")
    assert label_occurs("karth", "- Karth: besieged")
def test_prefetch_order_dedup_and_cap():
    es = [E(1, ["karth"], None, "5-01-01", prompt=1), E(2, ["trade"], None, "6-01-01", prompt=7),
          E(3, ["salt"], None, "7-01-01", prompt=2), E(4, ["karth"], None, "9-01-01", prompt=7)]
    got = prefetch(es, {"h-000003": 5, "h-000001": 9}, ["Karth is besieged"], [5, 6, 7], L)
    assert [e.id for e in got] == ["h-000004", "h-000001", "h-000002", "h-000003"]
    assert len(prefetch(es, {}, ["karth trade salt"], [], replace(L, history_prefetch=2))) == 2
def test_read_counts_commit_and_defer(world, tmp_path):
    local = tmp_path / "local"; local.mkdir()
    defer_reads(local, ["h-000001"]); defer_reads(local, ["h-000001", "h-000002"])
    commit_reads(world, local, ["h-000002"])
    assert load_reads(world) == {"h-000001": 2, "h-000002": 2} and not (local / PENDING).exists()
def test_commit_reads_writes_nothing_when_there_are_none(world, tmp_path): ...   # no history_reads.yaml appears
```

- [ ] **Step 2: Run** `python -m pytest tests/test_history.py -q` — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `history: entries, checks, search, labels, read counts and the rows handed to a call`.

---

### Task 8: Chronicle entries and the input of a call

§5.5, §6.

**Files:**
- Create: `src/chronicle.py`, `src/inputs.py`
- Test: `tests/test_chronicle.py`, `tests/test_inputs.py`

**Interfaces:**
- Consumes: `history.Entry.row`, `history.labels`, `knowledge.paths`, `calendar.period_dict`.
- Produces:
  - `chronicle.path_of(prompt: int, date: str) -> str` → `chronicle/P-0002-431-06-30.md`
  - `chronicle.write_entry(world: Path, prompt: int, period_from: str, period_to: str, headline: str, narrative: str) -> str` (returns the path; file named by `period_to`)
  - `chronicle.narrative_of(world: Path, prompt: int) -> str | None` (the body without frontmatter); `chronicle.last_texts(world: Path, n: int) -> list[str]` (whole files, oldest first)
  - `inputs.world_block(world: Path) -> str` — `world.yaml`, then every knowledge file in name order, each led by `=== <path> ===\n`
  - `inputs.call_input(kind: str, world: Path, limits: Limits, *, date: str, period: dict | None = None, register: int, user_text: str = "", rows: list[dict] | None = None, labels: list[tuple[str, int]] | None = None, settled: dict | None = None, genesis: dict | None = None) -> str`

`call_input` is sections in this fixed order, each `=== <title> ===\n<text>\n`, a section left out when it has nothing: `call` (YAML: `kind`, `date`, `period` with `from` and `to`, `register`), `world_notes.md`, `current.md`, `chronicle` (the last `chronicle_given` entries), `user text`, `history rows` (YAML list), `labels in use` (one `label (count)` per line), `settled` (YAML: `inquiries`, `clarification`), `genesis` (YAML: `description`, `questions`, `changes`, `sheet`). `history rows` and `labels in use` are left out when `rows` is `None` (Genesis) and written as `(none)` when the list is empty.

- [ ] **Step 1: Write the failing tests.**

```python
def test_entry_file(world):
    p = write_entry(world, 2, "100-01-02", "100-06-30", "The siege breaks: a hard year", "The League withdrew.\n")
    assert p == "chronicle/P-0002-100-06-30.md"
    fm = load_yaml(read_text(world / p).split("---\n")[1])
    assert fm == {"prompt": "P-0002", "period": {"from": "100-01-02", "to": "100-06-30"}, "headline": "The siege breaks: a hard year"}
    assert narrative_of(world, 2) == "The League withdrew.\n" and narrative_of(world, 9) is None
def test_last_texts_oldest_first(world): ...   # after writing P-0002 and P-0003: last_texts(world, 2) are those two, in order
def test_world_block_order(world):
    b = world_block(world)
    assert b.index("=== world.yaml ===") < b.index("=== knowledge/boundaries.md ===") < b.index("=== knowledge/lands.md ===")
def test_step_input_sections_in_order(world):
    t = call_input("step", world, L, date="100-01-01", period={"from": "100-01-02", "to": "100-06-30"}, register=70,
                   user_text="Karth falls.", rows=[{"id": "h-000001"}], labels=[("karth", 1)])
    order = ["=== call ===", "=== world_notes.md ===", "=== current.md ===", "=== chronicle ===", "=== user text ===", "=== history rows ===", "=== labels in use ==="]
    assert [t.index(s) for s in order] == sorted(t.index(s) for s in order)
    assert "register: 70" in t and "karth (1)" in t and "=== settled ===" not in t and "=== genesis ===" not in t
def test_genesis_input_has_no_history_sections(world): ...
def test_settled_section_carries_inquiries_and_clarification(world): ...
```

- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS. **Step 5: Commit** `chronicle entry files and the input of a call`.

---

### Task 9: The tools

§7, §8.4 step 1, §8.5 (`clarify`).

**Files:**
- Create: `src/tools.py`, `src/blocks.py` (replace the old content)
- Test: `tests/test_tools.py`, `tests/test_blocks.py`

**Interfaces:**
- Consumes: Tasks 6–8.
- Produces:
  - `blocks.ChoiceBlock(brief: str, options: list[str], boundary: str, kind: str = "inquiry", error: str = "")` with `to_dict()` / `from_dict(d)`; `blocks.Choice(option: int, text: str)` — option 1 is the user's own text, 2–4 are the generated options; `blocks.choice_error(c: Choice) -> str | None` (own text empty); `blocks.check_block(brief: str, options: list[str], limits: Limits) -> list[str]`; `blocks.result_of(c: Choice) -> dict` → `{"choice": "own" | "1" | "2" | "3", "text": ...}`
  - `tools.ToolError(Exception)`
  - `tools.WorldTools(world: Path, kind: str, limits: Limits, cal: Calendar, today: WorldDate, prompt: int, *, known_world: bool = False, ask_user: Callable[[ChoiceBlock], Choice] | None = None, clarify: Callable[[str], str] | None = None, settled: dict | None = None)` — `kind` is `step`, `explore` or `genesis-world`; `today` is the latest date a history entry may end on; `settled` is `{"inquiries": [{"boundary", "brief", "options", "choice", "text"}], "clarification": {"question", "reply"} | None}`
  - `WorldTools.schemas() -> list[dict]` — the strict tool schemas of the kind, per the table of §7
  - `WorldTools.call(name: str, args) -> str` — runs a tool and returns its result as JSON text; raises `ToolError` for a refusal
  - Records, read by the caller afterwards: `counts: dict[str, int]`, `written: list[str]` (paths written, replaced in or deleted, in first-touch order), `reads: list[str]` (history ids read, with repeats), `added: list[str]` (new history ids), `inquiries: list[dict]`, `clarification: dict | None`, and `settled_now() -> dict` (the `settled` this run started with plus its own inquiries and clarification)

Tool results: `read_files` → `{"files": {path: text}, "errors": {path: reason}}`; `list_files` → text, one line per file (`path | description` for knowledge, `path` for chronicle); `write_files` → `{"written": [paths]}`; `replace_in_files` → `{"succeeded": [paths], "failed": {path: reason}}`; `delete_files` → `{"deleted": [paths]}`; `history_find` → `{"rows": [...], "left_out": n}`; `history_read` → `{"entries": [...], "errors": {id: reason}}`; `history_add` → `{"ids": [...]}`; `ask_user` → `{"choice", "text"}`; `clarify` → `{"reply"}`.

Refusals (`ToolError`), beyond those in §7:
- A path is refused unless it is plain POSIX and relative: no `\`, no `..` or `.` segment, no leading `/`, no drive. Readable: knowledge paths, `current.md`, `chronicle/<file>.md`. Writable: `knowledge.is_path` paths and `current.md`. Deletable: knowledge paths except `boundaries.md`.
- `write_files`, `delete_files`, `history_add` check the whole batch first and name every bad entry in one error; nothing is done when any is bad. A path twice in one `write_files` batch is bad.
- `history_find` with no filter; `limit` above `history_find_max` is lowered to it, not refused.
- `history_add` in `genesis-world` when `known_world` is false: "A new world has no recorded past; its history is established later." In `genesis-world` the entries added by the call may not exceed `genesis_history`.
- `ask_user`: unknown boundary id; `check_block` errors (brief over `brief_sentences` sentences or not ending in `?`, not exactly `choice_options` options, an option empty or over `option_chars`); a boundary already asked in this run or in `settled`; `inquiries_per_step` reached. The last two say: "Do not ask again. Steer events away from this boundary."
- `clarify` a second time, or when `settled` already holds a clarification.
- A tool the kind does not have: `Unknown tool: <name>`.

`write_files` and `replace_in_files` store text with `\r\n` and `\r` turned into `\n` and exactly one trailing newline.

- [ ] **Step 1: Write the failing tests.** Fixture `tools(world)` builds `WorldTools(world, "step", L, CAL, parse_date("100-06-30"), 2)`; `call = lambda t, n, a: json.loads(t.call(n, a))`.

```python
def test_schemas_per_kind(world):
    names = lambda k, **kw: [s["name"] for s in WorldTools(world, k, L, CAL, TODAY, 2, **kw).schemas()]
    base = ["read_files", "list_files", "write_files", "replace_in_files"]
    assert names("step") == base + ["delete_files", "history_find", "history_read", "history_add", "ask_user"]
    assert names("explore") == base + ["delete_files", "history_find", "history_read", "history_add", "clarify"]
    assert names("genesis-world") == base + ["history_add"]
    assert all(s["strict"] is True for s in WorldTools(world, "step", L, CAL, TODAY, 2).schemas())
def test_read_files_mixes_found_and_errors(tools):
    r = call(tools, "read_files", {"paths": ["current.md", "knowledge/none.md", "world.yaml"]})
    assert set(r["files"]) == {"current.md"} and set(r["errors"]) == {"knowledge/none.md", "world.yaml"}
def test_list_files(tools):
    assert tools.call("list_files", {"folder": "knowledge"}).splitlines()[1] == "knowledge/lands.md | The regions of Testia and their nature."
    with pytest.raises(ToolError): tools.call("list_files", {"folder": "genesis"})
@pytest.mark.parametrize("path", ["knowledge/../world.yaml", "knowledge\\x.md", "/knowledge/x.md", "world.yaml", "state.yaml",
                                  "chronicle/P-0001-100-01-01.md", "knowledge/Bad.md", "history.jsonl", "C:/x.md"])
def test_write_refuses_paths_and_writes_nothing(tools, world, path):          # Review Focus 5
    with pytest.raises(ToolError) as e: tools.call("write_files", {"files": [{"path": "knowledge/ok.md", "content": "# Ok\nd\n"}, {"path": path, "content": "x"}]})
    assert path in str(e.value) and not (world / "knowledge/ok.md").exists()
def test_write_repairs_line_ends_and_final_newline(tools, world):             # Review Focus 5
    tools.call("write_files", {"files": [{"path": "knowledge/a.md", "content": "# A\r\ndesc\r\n\r\nbody"}]})
    assert (world / "knowledge/a.md").read_bytes() == b"# A\ndesc\n\nbody\n" and tools.written == ["knowledge/a.md"]
def test_replace_needs_exactly_one_match_and_is_all_or_nothing_per_file(tools, world): ...
    # edits: lands.md good + lands.md with old_text absent -> lands.md failed and unchanged; current.md good -> succeeded
def test_delete_refuses_boundaries(tools, world): ...
def test_history_find_needs_a_filter_and_is_not_a_read(tools):
    with pytest.raises(ToolError): tools.call("history_find", {})
    assert call(tools, "history_find", {"about": ["karth"]})["rows"][0]["id"] == "h-000001" and tools.reads == []
def test_history_read_counts_found_ids_each_time(tools):
    call(tools, "history_read", {"ids": ["h-000001", "h-000404"]}); call(tools, "history_read", {"ids": ["h-000001"]})
    assert tools.reads == ["h-000001", "h-000001"]
def test_history_add_all_or_nothing_names_every_bad_entry(tools, world):
    with pytest.raises(ToolError) as e: tools.call("history_add", {"entries": [GOOD, {**GOOD, "to": "100-07-01"}, {**GOOD, "summary": ""}]})
    assert "entry 2" in str(e.value) and "entry 3" in str(e.value) and len(history.load(world)) == 1
    assert call(tools, "history_add", {"entries": [GOOD]})["ids"] == ["h-000002"] and history.load(world)[1].prompt == "P-0002"
def test_history_add_at_genesis_only_for_a_known_world(world): ...
def test_batch_limits(tools): ...   # 41 paths, 21 ids, 51 entries are refused
def test_ask_user_returns_the_choice_and_records_it(world):
    asked = []
    t = WorldTools(world, "step", L, CAL, TODAY, 2, ask_user=lambda b: (asked.append(b), Choice(3, b.options[1]))[1])
    r = call(t, "ask_user", {"boundary": "b-01", "brief": "Ships sail west. What do they find?", "options": ["An empty ocean.", "A second continent.", "The fleet turns back and the west stays unknown."]})
    assert r == {"choice": "2", "text": "A second continent."} and asked[0].boundary == "b-01" and t.inquiries[0]["choice"] == "2"
def test_ask_user_refusals(world): ...   # unknown boundary; 4 sentences; 2 options; option of 201 chars; same boundary twice; third inquiry; boundary in settled
def test_clarify_once(world): ...
def test_unknown_tool_for_kind(world):
    with pytest.raises(ToolError): WorldTools(world, "explore", L, CAL, TODAY, 2).call("ask_user", {})
```

- [ ] **Step 2: Run** `python -m pytest tests/test_tools.py tests/test_blocks.py -q` — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS.
- [ ] **Step 5: Spec** (§7: line ends; per-item answers). **Commit** `the tools of the Chronicler model`.

---

### Task 10: Lint

§10.

**Files:**
- Create: `src/lint.py`
- Test: `tests/test_lint.py`

**Interfaces:**
- Consumes: `Repo.changed_paths`, `Repo.show`, Tasks 6–7.
- Produces: `lint.lint_tree(world: Path, repo: Repo, base: str, limits: Limits, cal: Calendar, *, current_date: str, today: str, notes_text: str) -> list[str]` — every message starts with `<path>: `. `base` is the ref the prompt started from; `current_date` is the date the header of `current.md` must carry; `today` is the latest `to` of a history entry; `notes_text` is what `world_notes.md` must hold (the app's notes of this prompt already in it).

Checks, in this order:
1. Protected: any path of `repo.changed_paths(base)` that is `world.yaml`, `state.yaml`, `history_reads.yaml`, or under `genesis/` or `chronicle/` → `<path>: this file is written by the application only`. `world_notes.md` differing from `notes_text` → the same message.
2. Any other changed path that is not a knowledge path, `current.md` or `history.jsonl` → `<path>: not a file of the world`.
3. Every changed text file is UTF-8, has no `\r`, ends with `\n`.
4. `knowledge.check_base` over all knowledge files on disk.
5. `current.check(text, current_date, limits)`.
6. `history.jsonl`: the text at `base` (empty when the file did not exist) is a prefix of the text now; each added line parses, ids continue in order, and the added entries pass `history.check_new` against the entries at `base` with `today`.

- [ ] **Step 1: Write the failing tests.** Each test edits the `repo` fixture's tree (base `P-0001`) and calls `lint(repo)` = `lint_tree(repo.main, repo, "P-0001", L, CAL, current_date="100-01-01", today="100-01-01", notes_text=<fixture notes>)`.

```python
def test_clean_tree(repo): assert lint(repo) == []
@pytest.mark.parametrize("path", ["world.yaml", "state.yaml", "history_reads.yaml", "genesis/premise.md", "chronicle/P-0001-100-01-01.md", "world_notes.md"])
def test_protected_files(repo, path): write_text(repo.main / path, "x\n"); assert any(e.startswith(path + ": ") for e in lint(repo))
def test_stray_file(repo): write_text(repo.main / "notes.txt", "x\n"); assert lint(repo) == ["notes.txt: not a file of the world"]
def test_missing_final_newline_and_cr(repo): ...
def test_knowledge_and_current_errors_are_reported_with_paths(repo): ...
def test_boundaries_deleted(repo): (repo.main / "knowledge/boundaries.md").unlink(); assert any("boundaries.md" in e for e in lint(repo))
def test_history_line_changed_or_removed(repo): ...     # rewrite line 1 -> "history.jsonl: earlier lines were changed"
def test_history_added_line_invalid(repo): ...          # bad JSON; id out of order; to after today; replaces unknown
def test_history_valid_append(repo): history.append(repo.main, [RAW], "100-01-01", 2); assert lint(repo) == []
```

- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS. **Step 5: Commit** `lint of the working tree`.

---

### Task 11: Conversation, calls without tools, and call logging

§6 (cache), §7 (limits enforced by the tools), §8.6, §13.1.

**Files:**
- Modify: `src/runner.py`, `src/chron.py`, `src/logs.py`
- Test: `tests/test_runner.py`, `tests/test_chron.py`, `tests/test_logs.py` (rewrite the parts about agents, reports and dossiers; keep the tests of file rotation and uncaught exceptions)
- Modify: `tests/conftest.py` (un-ignore the three files)

**Interfaces:**
- Consumes: `tools.WorldTools`, `tools.ToolError`, `schemas.api_schema`.
- Produces:
  - `runner.Usage`, `runner.CallFailed(reason, detail="")`, `runner.Stopped`, `runner.make_client()` — kept. Reasons used: `api`, `refusal`, `cut_off`, `turn_limit`, `invalid_answer`, `lint`.
  - `runner.Conversation(client, model: str, system: str, limits: Limits, *, tools: WorldTools | None = None, world_context: str = "", effort: str | None = None, stop: Callable[[], bool] | None = None, max_tokens: int | None = None, label: str = "", on_tool: Callable[[str, object], None] | None = None)`; `.ask(content: str | list[dict], schema: dict) -> str`; `.reply(text: str) -> str`; attributes `usage`, `turns`, `model_seconds`, `tool_counts`. It replaces `_Session`, `AgentSession` and `ChronSession`.
  - `chron.ChronEnv(client, models, effort, prompts_dir, limits, progress, stop, call_log, units)`; `chron.parse_answer(raw: str, schema: dict, check=None) -> tuple[dict | None, list[str]]`; `chron.ask(env: ChronEnv, kind: str, payload: dict, schema: dict, *, check: Callable[[dict], list[str]] | None = None, images: list[tuple[str, bytes]] = ()) -> dict`
  - `logs.call_lines(entry: dict) -> list[tuple[int, str]]`, `logs.log_call`, `logs.log_request`, `logs.log_invalid`, `logs.log_tool_error`, `logs.tool_label`, `logs.setup_logging`, `logs.log_path` — `call_sections` is removed.
  - The call entry (the dict in `call_log`, shown by the Debug view): `{"kind": <call kind>, "started", "seconds", "model_seconds", "usage": {"input", "output"}, "tools": {name: count}, "written": [paths], "history_read": [ids], "history_added": n, "errors": [str], "failed", "failed_detail"}`; the last five keys only for a call with tools or when they apply.

`Conversation` behaviour to keep from `_Session`: three cache breakpoints (system prompt and world context with `PROMPT_CACHE_TTL`, top-level `cache_control` for the conversation); streamed requests; `output_config.format` from the schema through `api_schema`; the stop check before every request; the cut-off rules (`CUT_OFF_TOOL`, `CUT_OFF_REPORT`, `CUT_OFF_STUB`, failure at the third cut-off); `turn_limit` after `max_turns`. From `AgentSession`: after a `write_files` call that succeeded, the `content` of each entry of the recorded tool call is replaced by `WRITTEN_STUB` with its length; a refused batch keeps its text. A `ToolError` becomes an `is_error` tool result and a `log_tool_error` line. `on_tool(name, args)` is called before a tool runs.

`chron.ask` behaviour: progress event `{"kind": "call", "call": kind}`; the payload as "Your input:" YAML, images as image blocks; up to `answer_corrections` corrections with the errors; on `CallFailed` the whole call is run again up to `call_retries` times (`Stopped` is never retried); one call entry per run.

`call_lines`: the call line (`call <kind> seconds=… tokens=in/out`, with `failed=<reason>: <detail>` at warning level), then indented `tools:`, `written:`, `history read:` (ids), `history added:` (number) and one `error:` line per entry of `errors`, each only when non-empty.

- [ ] **Step 1: Write the failing tests.**

```python
# tests/test_runner.py   (FakeClient records the kwargs of every request)
def test_request_has_three_cache_breakpoints(prompts_tools): ...
    # kwargs["system"] has 2 blocks, both cache_control {"type": "ephemeral", "ttl": "1h"}; kwargs["cache_control"] == {"type": "ephemeral"}
def test_tool_loop_returns_the_final_text(world): ...           # tool call then final -> ask() returns the JSON text; tool_counts == {"read_files": 1}
def test_written_content_leaves_the_conversation(world):
    # after a successful write_files the tool_use block in conv.messages has content == WRITTEN_STUB.format(chars=...) and its path kept
def test_refused_write_keeps_its_text_and_is_an_error_result(world): ...
def test_cut_off_tool_call_is_not_run_and_third_cut_off_fails(world): ...     # CallFailed.reason == "cut_off"
def test_turn_limit(world): ...                                                 # CallFailed.reason == "turn_limit"
def test_stop_flag_raises_stopped_before_a_request(world): ...
def test_on_tool_is_called_with_name_and_args(world): ...
# tests/test_chron.py
def test_invalid_answer_is_sent_back_then_accepted(env): ...                  # 2 requests; the second user message lists the errors
def test_three_invalid_answers_fail_and_the_call_runs_once_more(env):
    # FakeClient answers invalid JSON forever -> CallFailed("invalid_answer"); requests == 2 * (1 + answer_corrections); len(env.call_log) == 2
def test_stopped_is_not_retried(env): ...
def test_progress_event(env): assert events[0] == {"kind": "call", "call": "span"}
# tests/test_logs.py
def test_call_lines_of_a_call_with_tools():
    e = {"kind": "step", "seconds": 12.34, "usage": {"input": 900, "output": 80}, "tools": {"history_read": 2, "write_files": 1},
         "written": ["current.md"], "history_read": ["h-000001", "h-000004"], "history_added": 3, "errors": ["current.md: wrong date"]}
    assert [t for _, t in call_lines(e)] == ["call step seconds=12.3 tokens=900/80", "  tools: history_read=2; write_files=1", "  written: current.md",
                                              "  history read: h-000001; h-000004", "  history added: 3", "  error: current.md: wrong date"]
def test_failed_call_line_is_a_warning(): ...
def test_tool_label_lists_paths_of_writing_tools(): assert tool_label("delete_files", {"paths": ["knowledge/a.md"]}) == "delete_files[knowledge/a.md]"
```

- [ ] **Step 2: Run** the three files — FAIL. **Step 3: Implement.** Delete `RollTool`, `ROLL_TOOL_SCHEMA` uses, `guideline`, `context`, `chronicler_model_key`. **Step 4: Run** — PASS, then the whole suite.
- [ ] **Step 5: Commit** `one conversation class; calls without tools retry once; call lines of v11`.

---

### Task 12: A call with tools

§8.3 steps 3–4, §8.6. One driver for the step, Explore and the Genesis world call.

**Files:**
- Create: `src/engine.py`, `src/call.py`
- Test: `tests/test_call.py`
- Modify: `tests/conftest.py` (fixture `app`)

**Interfaces:**
- Consumes: `runner.Conversation`, `chron.parse_answer`, `inputs.world_block`, `prompts.compose_system`, `logs.log_call`, `logs.log_invalid`.
- Produces:
  - `engine.App(cfg: AppConfig, repo: Repo, client: object, progress: Callable[[dict], None] = <no-op>, stop: threading.Event, call_log: list[dict])` with properties `world -> Path` (`cfg.repo`), `local_dir -> Path` (`repo.local_dir`), `env -> ChronEnv`, `calendar -> Calendar` (from `world.yaml`), `limits -> Limits`
  - `call.run_world_call(app: App, kind: str, *, make_tools: Callable[[dict], WorldTools], make_input: Callable[[dict], str], schema: dict, check: Callable[[dict], list[str]], lint: Callable[[dict, WorldTools], list[str]], reset: Callable[[], None], images: list[tuple[str, bytes]] = ()) -> tuple[dict, WorldTools]`
  - Fixture `app(repo, prompts) -> App` with `client=None` (tests assign a `FakeClient`).

Behaviour of `run_world_call`, for `run` in `0 … call_retries`:
1. `settled` is `{"inquiries": [], "clarification": None}` on the first run and the failed run's `tools.settled_now()` afterwards. On a later run `reset()` is called first.
2. `tools = make_tools(settled)`; the conversation gets the system prompt of `kind`, `world_block(app.world)` as world context, `max_tokens=limits.world_max_tokens`, the model and effort of `kind`, and an `on_tool` that emits `{"kind": "tool", "tool": name, "paths": [...]}` (paths from `files`, `edits` or `paths` of the arguments). Progress `{"kind": "call", "call": kind}` is emitted when the run starts.
3. `raw = conversation.ask(content, schema)`, where `content` is the text of `make_input(settled)`, followed by one image block per entry of `images` when there are any.
4. Loop: emit `{"kind": "phase", "phase": "saving"}`; parse and check the answer; while it is invalid send the errors back, at most `answer_corrections` times in the whole run, else `CallFailed("invalid_answer")`. With a valid answer run `lint(answer, tools)`; no errors → done. Errors → emit `{"kind": "phase", "phase": "lint"}` and send them back ("The files have these problems. Fix them with your tools, then return the whole JSON answer again:"), at most `lint_revisions` times, else `CallFailed("lint")`.
5. A `CallFailed` in a run before the last starts the next run; in the last run it is raised. `Stopped` is raised at once.
6. Every run appends one call entry (Task 11 shape; `errors` collects every validation and lint error of the run) and logs it. History reads of a failed run are discarded with its `WorldTools`.

After `ask_user` or `clarify` returns, the tool emits nothing itself; `run_world_call`'s `on_tool` wrapper emits `{"kind": "phase", "phase": "answered"}` when one of these two tools has returned.

- [ ] **Step 1: Write the failing tests.** Helper `run(app, responses, lint=lambda a, t: [], reset=...)` calls `run_world_call(app, "step", make_tools=lambda s: WorldTools(app.world, "step", L, CAL, TODAY, 2, settled=s, ask_user=asker), make_input=lambda s: "INPUT " + json.dumps(s), schema=STEP_SCHEMA_STUB, check=lambda a: [], ...)`.

```python
def test_happy_path_returns_answer_and_tools(app): ...            # write_files then final -> answer dict; tools.written == ["current.md"]; one call entry with written and tools
def test_invalid_answer_twice_then_valid(app): ...                # 3 model answers; entry["errors"] has the two error texts
def test_lint_errors_continue_the_same_conversation(app): ...     # lint returns ["current.md: wrong date"] once -> next request's last user message contains it; requests share messages[0]
def test_fourth_lint_failure_fails_the_run_and_the_call_runs_again(app):
    # lint always fails -> reset called once, CallFailed("lint") raised, len(app.call_log) == 2, both entries failed == "lint"
def test_second_run_carries_settled_inquiries_and_refuses_the_boundary(app):
    # run 1: ask_user(b-01) answered, then turn_limit. run 2: make_input's argument has the inquiry with choice and text;
    # the model calling ask_user(b-01) again gets an is_error result; the asker was called once
def test_stopped_propagates_without_retry(app): ...
def test_progress_events_in_order(app): ...                       # call, tool(read_files), tool(write_files, paths), phase saving
def test_reads_of_a_failed_run_are_not_in_the_returned_tools(app): ...
```

- [ ] **Step 2: Run** `python -m pytest tests/test_call.py -q` — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS.
- [ ] **Step 5: Spec** (§8.6: reads of a failed call). **Commit** `the driver of a call with tools`.

---

### Task 13: Intake and span choice

§8.1 (span), §8.2.

**Files:**
- Create: `src/actions.py` (intake, span and note parts; Task 14 adds the two actions)
- Modify: `src/notes.py` only if a name below is missing
- Test: `tests/test_actions.py`

**Interfaces:**
- Consumes: `chron.ask`, `notes.parse_notes`, `notes.check_wishes(wishes, existing, limits)`, `notes.apply_notes(existing, wishes, prompt, limits) -> NoteChange(content, summary)`, `chronicle.last_texts`.
- Produces:
  - `actions.ZERO_SPAN = "Choose a span longer than zero."`, `actions.SPAN_TOO_LONG = "The time span is too long"`
  - `actions.check_span(limits: Limits, span: Span) -> str | None`
  - `actions.span_words(span: Span) -> str` (kept: "23 years", "1 year, 2 months")
  - `actions.Declined(Exception)` and `actions.InputRejected(Exception)`, each with `.message`
  - `actions.Intake(decree: str | None, notes: list[tuple[str, str | None]])` — notes as `(text, replaces)`
  - `actions.intake(app: App, text: str) -> Intake` — raises `Declined` or `InputRejected`
  - `actions.choose_span(app: App, decree: str | None) -> Span`
  - `actions.write_notes(app: App, notes: list[tuple[str, str | None]], prompt: int) -> list[str]` — writes `world_notes.md` into the tree and returns the confirmation lines, `Noted: <text>` or `Note n-NN replaced: <text>`

Intake schema: `{status: "accepted" | "declined" | "unclear", decree: string | null, notes: [{text: string, replaces: string | null}], reason: string}`. Payload: `world` (parsed `world.yaml`), `world_notes`, `boundaries`, `current`, `text`. Its `check` returns the `check_wishes` errors when the status is `accepted`. `declined` → `Declined(reason)`; `unclear`, or `accepted` with no decree and no notes → `InputRejected(reason)` (for the empty accepted case: "State what is true in the world, or a standing wish.").

Span schema: `{years, months, days, reason}` with non-negative integers. Payload: `world`, `world_notes`, `current`, `chronicle` (last `chronicle_given`), `decree`. A span of all zeros becomes `Span(days=span_min_days)`; a span above `span_max_years` years becomes `Span(years=span_max_years)`. After the choice `{"kind": "span", "years", "months", "days"}` is emitted.

`check_span`: all zeros → `ZERO_SPAN`; `years > span_max_years`, or `years == span_max_years` with any months or days → `SPAN_TOO_LONG`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_check_span():
    assert check_span(L, Span()) == ZERO_SPAN and check_span(L, Span(days=1)) is None
    assert check_span(L, Span(years=1_000_000)) is None and check_span(L, Span(years=1_000_000, days=1)) == SPAN_TOO_LONG
def test_intake_accepts_decree_and_notes(app):
    app.client = FakeClient([final({"status": "accepted", "decree": "Karth falls.", "notes": [{"text": "Dwell on trade.", "replaces": None}], "reason": ""})])
    assert intake(app, "Karth falls. Also dwell on trade.") == Intake("Karth falls.", [("Dwell on trade.", None)])
def test_intake_payload_has_the_five_inputs(app): ...            # the request text contains world, world_notes, boundaries, current, text
def test_declined_and_unclear(app): ...                          # Declined("No magic exists here."); InputRejected(reason)
def test_accepted_with_nothing_is_unclear(app): ...
def test_bad_note_is_sent_back(app): ...                         # replaces "n-99" -> a second request that names n-99; a good second answer is returned
def test_choose_span_clamps_and_emits(app): ...                  # zeros -> Span(days=1); 2_000_000 years -> Span(years=1_000_000); event {"kind": "span", ...}
def test_write_notes_new_and_replacing(app, world):
    lines = write_notes(app, [("Dwell on trade.", None), ("Name towns after hills.", "n-01")], 2)
    assert lines == ["Noted: Dwell on trade.", "Note n-01 replaced: Name towns after hills."]
    assert read_text(world / "world_notes.md") == "- [n-01] Name towns after hills. (source: P-0002)\n- [n-02] Dwell on trade. (source: P-0002)\n"
```

- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS. **Step 5: Spec** (§8.2: how often note errors are sent back). **Commit** `intake of an intervention and the choice of a span`.

---

### Task 14: The step, Observe and Intervene

§8.3, §8.4, §8.6.

**Files:**
- Create: `src/step.py`
- Modify: `src/actions.py`
- Test: `tests/test_step.py`, extend `tests/test_actions.py`

**Interfaces:**
- Consumes: Tasks 7–13; `state.load_state/save_state`; `Repo.next_prompt, head, live_prompts, reset_main, commit_main, tag_prompt, push_prompt`.
- Produces:
  - `step.StepError(Exception)` — the message is for the user
  - `step.StepResult(prompt: int, date: str, headline: str, narrative: str, notes: list[str])`
  - `step.STEP_SCHEMA` (`{headline: string, narrative: string}`) and `step.check_answer(answer: dict, limits: Limits) -> list[str]` (headline 1 to `headline_chars` characters, one line; narrative 1 to `narrative_words` words)
  - `step.run_step(app: App, span: Span, *, decree: str | None = None, notes: list[tuple[str, str | None]] = (), ask_user: Callable[[ChoiceBlock], Choice]) -> StepResult`
  - `actions.run_observe(app: App, span: Span | None, ask_user) -> StepResult`; `actions.run_intervene(app: App, text: str, span: Span | None, ask_user) -> StepResult`

`run_step`:
1. `prompt = repo.next_prompt()`, `base = repo.head()`, `state = load_state`, `end = cal.add(today, span)`, period = the day after today to `end`.
2. `prepare()`: `note_lines = write_notes(app, notes, prompt)` when there are notes. It is called now and again by `reset` (`repo.reset_main(base)`, then `prepare()`).
3. Rows: `history.prefetch(entries, load_reads(world), [decree or "", current.md text], repo.live_prompts()[-history_recent_prompts:], limits)`; labels: `history.labels(entries, labels_shown)`.
4. `run_world_call(app, "step", …)` with `WorldTools(world, "step", limits, cal, end, prompt, ask_user=ask_user, settled=settled)`, the input of Task 8 (`user_text=decree`), and `lint = lint_tree(world, repo, base, limits, cal, current_date=str(end), today=str(end), notes_text=<world_notes.md now>)`.
5. On `CallFailed`: `repo.reset_main(base)` and `StepError` with a sentence for the reason (`turn_limit`: "The Chronicler did not finish within its turns."; `invalid_answer`; `lint`; `cut_off`; `api` with the detail; `refusal`).
6. End: `history.commit_reads(world, app.local_dir, tools.reads)`, `chronicle.write_entry(world, prompt, first day, end, headline, narrative)`, `save_state(State(str(end), span as dict))`, `repo.commit_main(f"[{cfg.world}] P-{prompt:04d} {end} | {headline}")`, `repo.tag_prompt(prompt)`, `repo.push_prompt(prompt)`.

`run_observe`: `check_span` (raise `InputRejected`), or `choose_span(app, None)` when `span` is `None`; then `run_step`. `run_intervene`: `intake` first; then the span as for Observe (`choose_span(app, decree)`); then `run_step(decree=…, notes=…)`. Text that is only notes runs with `decree=None`.

- [ ] **Step 1: Write the failing tests.** `STEP = [response(tool("write_files", {"files": [{"path": "current.md", "content": CURRENT_100_06_30}]}, "t1")), final({"headline": "A quiet half year", "narrative": "Nothing stirred."})]`.

```python
def test_step_commits_tags_and_moves_the_date(app, repo, world):
    app.client = FakeClient(STEP)
    r = run_step(app, Span(months=6), ask_user=None)
    assert (r.prompt, r.date, r.headline) == (2, "100-06-30", "A quiet half year")
    assert repo.live_prompts() == [1, 2] and repo.is_clean()
    assert repo.last_subject() == "[testia] P-0002 100-06-30 | A quiet half year"
    assert load_state(world) == State("100-06-30", {"years": 0, "months": 6, "days": 0})
    assert narrative_of(world, 2) == "Nothing stirred.\n"
def test_period_in_the_input_starts_the_day_after_today(app): ...        # request text has from: 100-01-02 and to: 100-06-30
def test_input_carries_decree_rows_and_labels(app): ...                  # "Karth falls." under user text; h-000001 among the rows; "karth (1)"
def test_wrong_header_date_is_revised_in_the_same_conversation(app): ...
def test_history_reads_are_committed_with_the_step(app, world): ...      # history_read h-000001 -> history_reads.yaml == {"h-000001": 1} at P-0002
def test_pending_reads_join_the_commit(app, world): ...                  # defer_reads first -> counts added, pending file gone
def test_notes_are_in_the_step_commit_and_in_the_result(app, repo): ...  # r.notes == ["Noted: …"]; repo.show("P-0002", "world_notes.md") has n-02
def test_failed_step_leaves_the_world_at_its_date(app, repo, world):
    app.client = FakeClient(lambda **kw: final({"headline": "", "narrative": ""}))
    with pytest.raises(StepError): run_step(app, Span(days=1), notes=[("Dwell on trade.", None)], ask_user=None)
    assert repo.live_prompts() == [1] and repo.changed_paths("P-0001") == [] and load_state(world).date == "100-01-01"
def test_retry_run_sees_the_notes_again(app): ...                         # second run's input has n-02 in world_notes.md
def test_inquiry_answer_reaches_the_model_and_nothing_is_committed_for_it(app, repo): ...
def test_narrative_over_1500_words_is_sent_back(app): ...
# tests/test_actions.py
def test_observe_lets_the_chronicler_choose(app): ...                    # span call then step; result date matches the chosen span
def test_observe_zero_span_is_rejected_before_any_call(app): ...         # InputRejected(ZERO_SPAN); no request made
def test_intervene_only_notes_runs_as_observe(app): ...                  # no "user text" section in the step input
def test_intervene_declined_writes_nothing(app, repo): ...
```

- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS. **Step 5: Commit** `the step, Observe and Intervene`.

---

### Task 15: Explore

§8.5.

**Files:**
- Create: `src/explore.py`
- Test: `tests/test_explore.py`

**Interfaces:**
- Consumes: Tasks 7–12.
- Produces:
  - `explore.EXPLORE_SCHEMA` (`{reply: string, established: [string]}`); `explore.check_answer(answer, limits) -> list[str]` (reply 1 to `reply_words` words; each established item one non-empty line)
  - `explore.ExploreResult(reply: str, established: list[str], prompt: int | None)`; `ExploreResult.text() -> str` — the reply, then, when the list is not empty, a blank line, `Newly established:` and one `- <item>` per line
  - `explore.run_explore(app: App, text: str, clarify: Callable[[str], str]) -> ExploreResult` — raises `step.StepError` on failure

Flow: `prompt = repo.next_prompt()`, `base = repo.head()`, `date = state.date`. Rows from `prefetch` with `[text, current.md]`. `WorldTools(world, "explore", limits, cal, parse_date(date), prompt, clarify=clarify, settled=settled)`. Lint: `lint_tree(…, current_date=date, today=date, notes_text=<file as is>)`, plus the store rule: with `changed = any path of repo.changed_paths(base)` (they can only be knowledge paths, `current.md` or `history.jsonl` once the tree lint passed), `established` non-empty and not `changed` → `"established: you listed details but wrote none of them; write each into the knowledge base, current.md or the history, or return an empty list"`; `changed` and `established` empty → `"established: you changed the world's files; list each detail you newly wrote"`. Reset: `repo.reset_main(base)`.

After the call: changed → `commit_reads`, `commit_main(f"[{cfg.world}] P-{prompt:04d} {date} | Explore")`, tag, push, `prompt` in the result. Not changed → `history.defer_reads(app.local_dir, tools.reads)`, `prompt=None`, nothing committed.

- [ ] **Step 1: Write the failing tests.**

```python
def test_answer_from_the_record_commits_nothing(app, repo):
    app.client = FakeClient([response(tool("history_read", {"ids": ["h-000001"]}, "t1")), final({"reply": "Karth was founded in 90.", "established": []})])
    r = run_explore(app, "When was Karth founded?", clarify=None)
    assert r.prompt is None and repo.live_prompts() == [1] and repo.is_clean()
    assert load_yaml(read_text(app.local_dir / "pending_reads.yaml")) == {"h-000001": 1}
def test_established_detail_is_committed_and_tagged(app, repo):
    # replace_in_files on knowledge/lands.md, final with established ["Karth has four gates."]
    assert r.prompt == 2 and repo.last_subject() == "[testia] P-0002 100-01-01 | Explore" and "four gates" in repo.show("P-0002", "knowledge/lands.md")
    assert r.text().endswith("\n\nNewly established:\n- Karth has four gates.")
def test_established_without_a_write_is_sent_back(app): ...            # Review Focus 3: second request names the error; a corrected empty list passes
def test_write_without_established_is_sent_back(app): ...              # Review Focus 3
def test_changing_the_header_date_is_a_lint_error(app): ...
def test_history_entry_after_today_is_refused_by_the_tool(app): ...
def test_clarify_reply_reaches_the_model_once(app): ...
def test_failure_resets_and_raises_step_error(app, repo): ...
```

- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS.
- [ ] **Step 5: Spec** (§8.5: commit subject; the `established` rule). **Commit** `Explore as one call with tools`.

---

### Task 16: Genesis

§5.7, §8.8.

**Files:**
- Modify: `src/world.py`, `src/genesis.py`
- Test: `tests/test_genesis.py` (rewrite), `tests/test_world.py` (new)
- Modify: `tests/conftest.py` (un-ignore `test_genesis.py`; `repo_backend` also patches `src.genesis.Repo`)

**Interfaces:**
- Consumes: Tasks 5–12, `chron.ask`, `worlds.world_id`, `worlds.GENESIS_MARKER`, `worlds.remove_tree`.
- Produces:
  - `world.MAGIC_LEVELS`; `world.SHEET_SCHEMA` — fields `known_world: boolean`, `magic`, `magic_notes`, `prolog`, `world_notes: [string]`, `imagined: [string]`, `calendar` (the shape the old schema has: months with `name` and `days`, seasons with `name` and `months`, and the start date). The sheet has no `name`.
  - `world.check_sheet(sheet: dict, limits: Limits) -> list[str]` — calendar valid, start date valid and not negative, at most `notes_max` notes of `note_chars`, at most `imagined_items` one-line items, `imagined` empty when `known_world`, prolog not empty
  - `world.world_yaml(sheet: dict, name: str) -> dict` — keys `name, known_world, magic, magic_notes, start_date, calendar` in this order
  - `genesis.Premise(name, description, image=None)`, `genesis.Question(text)`, `genesis.Sheet(data)`, `genesis.GenesisFailed` — kept
  - `genesis.GenesisFlow(settings, client, progress, stop)` with `start(premise) -> Question | Sheet`, `answer(text) -> Question | Sheet`, `deny(changes, premise=None) -> Question | Sheet`, `confirm() -> str` (the world id), `set_units(units)`, `set_register(value)`; `set_tone` is removed. `flow.premise` and `flow.call_log` stay readable.

Sheet turns: kind `genesis-sheet`, schema `{question: string | null, sheet: SHEET | null}` (exactly one non-null), payload `description`, `questions` (asked so far with answers), `changes` (every "Things to change"), `questions_left`; the image goes with every turn. At most `genesis_questions` questions before the first sheet and after each denial; with none left a question is a check error. The name is in no payload.

`confirm()`:
1. `wid = world_id(name)`; the folder must not exist (else `GenesisFailed("A world with this name already exists.")`). `Repo.init`, write the marker.
2. Written in code: `world.yaml` (`world_yaml`), `world_notes.md` (each sheet note as `- [n-NN] text (source: P-0001)`), `state.yaml` (start date, `last_span: null`), `genesis/premise.md`, `genesis/map.<ext>` when there is an image, `genesis/questions.md`, `genesis/sheet.yaml`, an empty `history.jsonl`, `knowledge/boundaries.md` = `EMPTY_BOUNDARIES`. Commit `genesis: world sheet`; `base` is this commit.
3. `run_world_call(app, "genesis-world", …)`: `WorldTools(world, "genesis-world", limits, cal, start, 1, known_world=sheet["known_world"])`; input with `genesis={description, questions, changes, sheet}` and the register, the image attached; schema `{headline: string}` checked like a step headline; lint `lint_tree(…, base, current_date=start, today=start, notes_text=<file>)`; reset `repo.reset_main(base)`.
4. Failure after the retry: delete the folder, raise `GenesisFailed(<reason sentence>)`; the flow still holds the confirmed sheet.
5. End: `chronicle.write_entry(world, 1, start, start, headline, prolog)`, commit `[<wid>] P-0001 <start> | <headline>`, tag, push; write the call log to `.git/chronicler/genesis-debug.json`; remove the marker.

Delete from `genesis.py`: `TECH_FILES`, `WORLD_PATHS`, `GENERAL_CANON`, `_FILES_SCHEMA`, `_check_file(s)`, `_check_world_files`, `_check_call`, `_write`, `_ask_files`, `_with_name`, `_shown`, `_observations_of`, `_fix`, `_problems`, `_lint_and_fix`, `_domain_roles`, `_build`, `_audit`, `_write_record`.

- [ ] **Step 1: Write the failing tests.**

```python
# tests/test_world.py
def test_world_yaml_from_sheet(): assert list(world_yaml(SHEET, "Valdoria")) == ["name", "known_world", "magic", "magic_notes", "start_date", "calendar"]
def test_check_sheet_rules(): ...          # imagined with known_world; 41 imagined; bad calendar; negative start date; empty prolog
# tests/test_genesis.py
def test_question_then_sheet(flow): ...                           # start -> Question; answer -> Sheet
def test_fourth_question_is_an_invalid_answer(flow): ...
def test_name_is_in_no_request(flow): ...                         # "Valdoria" appears in no request of the whole Genesis
def test_nothing_on_disk_before_confirm(flow, settings): assert not settings.worlds_home.exists() or not any(settings.worlds_home.iterdir())
def test_confirm_builds_the_world(flow, settings):
    wid = flow.confirm(); w = settings.worlds_home / wid
    assert wid == "valdoria" and Repo(w).live_prompts() == [1]
    assert load_yaml(read_text(w / "world.yaml"))["name"] == "Valdoria"
    assert read_text(w / "world_notes.md") == "- [n-01] Keep the tone dry. (source: P-0001)\n"
    assert narrative_of(w, 1).strip() == SHEET["prolog"] and (w / "knowledge/boundaries.md").exists() and (w / "genesis/sheet.yaml").exists()
    assert not (w / ".git/chronicler" / GENESIS_MARKER).exists() and (w / ".git/chronicler/genesis-debug.json").exists()
def test_history_add_refused_in_a_new_world_and_allowed_in_a_known_one(flow): ...
def test_world_call_lint_error_is_revised(flow): ...              # current.md dated wrongly -> revision -> success
def test_failed_world_call_deletes_the_repository_and_keeps_the_sheet(flow, settings):
    with pytest.raises(GenesisFailed): flow.confirm()
    assert not (settings.worlds_home / "valdoria").exists()
    # a second confirm() with a good client succeeds
def test_taken_world_id(flow, settings): ...
def test_deny_gives_three_more_questions_and_keeps_changes(flow): ...
```

- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS. **Step 5: Commit** `Genesis: sheet in code, one world call`.

---

### Task 17: Messages and the world session

§8.1, §8.7, §13.4, §13.7.

**Files:**
- Modify: `src/messages.py`, `src/session.py`
- Test: `tests/test_messages.py` (adapt), `tests/test_session.py` (rewrite)
- Modify: `tests/conftest.py` (un-ignore `test_session.py`; `repo_backend` also patches `src.session.Repo`)

**Interfaces:**
- Consumes: Tasks 13–16.
- Produces:
  - `messages.Part(type, prompt=None, text="", block=None, chosen=None, reply=None)` — types `note`, `narrative`, `text`, `error`, `failure`, `block`, `question`
  - `messages.Message(id, kind, text, prompts, after, state, parts, debug)` — states `running`, `done`, `failed`, `abandoned`; `paused` is gone
  - `messages.MessageLog` — `prune(live)` drops the first message whose prompt is no longer live and every later one; `abandon_running()` unchanged
  - `session.Status(line: str, ongoing: list[str], can_undo: bool, busy: bool)`; `session.Rejected(error, text)`; `session.UndoNotice(text)`; `session.SessionError`; `session.status_line(name, date, last_span)` (kept)
  - `session.WorldSession.open(settings, world_id, client, progress) -> WorldSession`; `close()`; `stop()`; `set_units(units)`; `set_register(value)`; `check_span(span) -> str | None`; `status() -> Status`; `observe(span: Span | None, ask) -> Message`; `intervene(text, span, ask) -> Message | Rejected`; `explore(text, ask_question) -> Message`; `undo() -> UndoNotice`. `answer_inquiry` and `set_tone` are removed.

Behaviour:
- `open`: lock (a held lock → `SessionError`), guard (blocked → `SessionError` with the reason), prune, `abandon_running`, and the Genesis message when the log is empty (kind `genesis`, prompt 1, one `narrative` part with `chronicle.narrative_of(world, 1)`, `debug` from `genesis-debug.json`).
- Every action starts with `repo.guard()`; a blocked guard fails the message with the reason.
- `status().ongoing` is the first `ongoing_shown` rows of `current.ongoing(current.md)` as `<subject>: <what>`.
- The `ask` wrapper appends a `block` part (`ChoiceBlock.to_dict()`), saves, asks, and on the answer sets `chosen = {"option", "text"}`; a `choice_error` is put into the block's `error` and the block is asked again.
- Observe and Intervene end with: one `note` part per confirmation line, then a `narrative` part, state `done`, the prompt in `prompts`. `InputRejected` removes the message and returns `Rejected` (Observe cannot be rejected: the UI checks the span first). `Declined` → `error` part, state `failed`. `StepError`, `CallFailed` → the same.
- Explore: question and reply as a `question` part; the result as one `text` part with `ExploreResult.text()`; the prompt only when the result has one.
- `undo()`: as today, minus the Inquiry case: `UndoNotice(f"Undone: {message text}. The world is back at {date}")`.
- `Stopped` propagates; the message stays `running` and becomes `abandoned` at the next open.

- [ ] **Step 1: Write the failing tests.**

```python
def test_open_creates_the_genesis_message(settings_with_world): ...
def test_status_shows_date_and_first_seven_ongoing(session): assert session.status().ongoing == ["Karth: besieged by the League since spring"]
def test_observe_message_has_narrative_and_prompt(session): ...
def test_intervene_notes_come_before_the_narrative(session): ...      # [p.type for p in m.parts] == ["note", "narrative"]
def test_intervene_unclear_returns_rejected_and_leaves_no_message(session): ...
def test_declined_and_failed_steps_end_as_failed_with_one_error_part(session): ...
def test_inquiry_block_is_recorded_with_the_choice(session): ...      # block part: block["boundary"] == "b-01", chosen == {"option": 3, "text": ...}
def test_empty_own_text_asks_the_block_again_with_an_error(session): ...
def test_explore_without_change_takes_no_prompt_and_with_change_takes_one(session): ...
def test_undo_removes_the_message_and_reports(session):
    session.observe(Span(years=23), ask=None)
    assert session.undo().text == "Undone: Observe: 23 years. The world is back at 100-01-01" and len(session.messages.items) == 1
def test_undo_of_an_explore_that_established_a_detail(session): ...
def test_undo_with_only_genesis_raises(session): ...
def test_foreign_commit_blocks_the_action_and_names_it(session, tamper): ...
def test_closed_while_an_inquiry_waits(settings_with_world, client):                 # Review Focus 2
    # the ask callback raises Stopped after the model wrote current.md; close the session; open it again
    m = reopened.messages.items[-1]
    assert m.state == "abandoned" and [p.text for p in m.parts] == [ABANDONED]
    assert reopened.app.repo.changed_paths("P-0001") == [] and reopened.status().line.endswith("Year 100")
def test_second_open_of_a_locked_world_fails(settings_with_world): ...
```

- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS, then the whole suite. **Step 5: Commit** `the world session on the v11 engine`.

---

### Task 18: The desktop application

§9 (register), §13. The screens keep their layout; only what §13 marks **(changed)** and what the removed features leave behind is touched.

**Files:**
- Modify: `src/ui/texts.py`, `src/ui/menu.py`, `src/ui/app.py`, `src/ui/world_view.py`, `src/ui/actions_view.py`, `src/ui/genesis_view.py`, `src/ui/debug_view.py`, `src/__main__.py` (already correct after Task 1)
- Test: `tests/ui/*` (adapt), `tests/ui/fake_session.py`, `tests/ui/fake_flow.py`, `tests/ui/conftest.py`
- Modify: `tests/conftest.py` (remove `"ui"`; `collect_ignore` is now empty: delete the variable)

**Interfaces:**
- Consumes: `session.WorldSession` (Task 17), `genesis.GenesisFlow` (Task 16), `prefs.save_register`, `worlds.WorldEntry.blocked`, the progress events of Tasks 11–14, the call entry of Task 11.
- Produces: `texts.waiting_text(event: dict | None, action: str) -> str`; `texts.header_text(span: Span | None) -> str` (kept); `MenuOverlay.open(units: str, register: int)`; `MainWindow.set_register(value: int)`.

`waiting_text` (`action` is `observe`, `intervene`, `explore`, `undo` or `genesis`; `event` is the last progress event of kind `call`, `tool` or `phase`):

| Event | Text |
|---|---|
| `call` `intake` | The Chronicler weighs your words... |
| `call` `span` | The Chronicler measures the time ahead... |
| `call` `step`; `tool` `read_files` / `list_files` in a step | The Chronicler watches the world turn... |
| `tool` `history_find`, `history_read` | The Chronicler consults the histories... |
| `tool` `history_add` | The Chronicler commits the past to the histories... |
| `tool` `write_files` / `replace_in_files` / `delete_files` with a knowledge path | The Chronicler revises what is known of the world... |
| the same tools with only `current.md` | The Chronicler records the present... |
| `phase` `answered` | The Chronicler weighs your answer... |
| `phase` `saving` in a step | The Chronicler sets down the chronicle... |
| `call` `explore`; reads in Explore | The Chronicler ponders over your question... |
| `action == "undo"` | The time turns back... |
| anything else | The Chronicler thinks... |

Genesis (`action == "genesis"`): `call` `genesis-sheet` → "Imagining the world..."; `call` `genesis-world` and reads → "The world is being created"; a knowledge write → "Writing what is known of the world..."; a `current.md` write → "Writing the present day..."; `history_add` → "Writing the history of the world..."; `phase` `lint` → "Adding finishing touches to the world".

- [ ] **Step 1: Write or adapt the failing tests.**

```python
# tests/ui/test_texts.py
@pytest.mark.parametrize("event, action, text", [
    ({"kind": "call", "call": "intake"}, "intervene", "The Chronicler weighs your words..."),
    ({"kind": "tool", "tool": "history_read", "paths": []}, "explore", "The Chronicler consults the histories..."),
    ({"kind": "tool", "tool": "replace_in_files", "paths": ["current.md", "knowledge/lands.md"]}, "observe", "The Chronicler revises what is known of the world..."),
    ({"kind": "tool", "tool": "write_files", "paths": ["current.md"]}, "observe", "The Chronicler records the present..."),
    ({"kind": "tool", "tool": "read_files", "paths": []}, "explore", "The Chronicler ponders over your question..."),
    ({"kind": "phase", "phase": "saving"}, "observe", "The Chronicler sets down the chronicle..."),
    ({"kind": "phase", "phase": "answered"}, "observe", "The Chronicler weighs your answer..."),
    (None, "undo", "The time turns back..."), (None, "observe", "The Chronicler thinks..."),
    ({"kind": "tool", "tool": "history_add", "paths": []}, "genesis", "Writing the history of the world..."),
    ({"kind": "phase", "phase": "lint"}, "genesis", "Adding finishing touches to the world")])
def test_waiting_text(event, action, text): assert waiting_text(event, action) == text
# tests/ui/test_menu.py
def test_settings_hold_units_and_the_register_slider(window, qtbot):
    # the overlay has no tone widgets; the slider runs 0..100 in steps of 10 with "Realistic" left and "Mythic" right;
    # moving it to 80 saves {"register": 80} at once and calls session.set_register(80)
# tests/ui/test_world_view.py
def test_status_shows_ongoing_lines_from_the_session(world_view): ...
def test_while_an_inquiry_block_waits_next_actions_are_hidden(world_view): ...
def test_no_waiting_text_while_a_block_waits(world_view): ...
def test_undo_disabled_when_only_genesis_is_live(world_view): ...
# tests/ui/test_actions_view.py
def test_proceed_reads_let_the_chronicler_decide_until_years_is_clicked(actions): ...      # kept
def test_inquiry_block_has_own_text_and_three_options_and_refuses_empty_own_text(qtbot): ...
def test_explore_with_empty_text_does_not_start(actions): ...
# tests/ui/test_genesis_view.py
def test_sheet_shows_known_world_yes_no_and_the_premise_name(genesis_view): ...
def test_failed_confirm_returns_to_the_sheet_with_the_reason(genesis_view): ...
# tests/ui/test_app.py
def test_missing_prompt_file_stops_the_start(tmp_path): ...                                   # verify_prompts raises; no tone check
def test_load_world_row_shows_blocked_reason_and_stays(window): ...                           # locked world; and a world whose open raised SessionError
# tests/ui/test_debug_view.py
def test_debug_lines_per_call(): ...   # kind, start, duration, model seconds, tokens, tools, written, history read ids, history added, errors
```

- [ ] **Step 2: Run** `python -m pytest tests/ui -q` — FAIL.
- [ ] **Step 3: Implement.**
  - `texts.py`: the table above; delete the per-domain texts and `GENESIS_DOMAIN_NAMES`.
  - `menu.py`, `app.py`: remove tone (`TONES`, `_tone_changed`, `set_tone`, `verify_tones`, `clean_tone_note`); add the slider (`QSlider`, range `register_min`–`register_max`, single and page step `register_step`) and `set_register`, which saves the preference and passes it to the open session or Genesis flow.
  - `world_view.py`: `Status` has no `paused`; the status area lists `status.ongoing`; the action kind and the last event go to `waiting_text`; while a block or a question waits the waiting text and the Next actions block are hidden.
  - `actions_view.py`: Observe and Intervene pass the runner's `ask` to the session; delete the `answer_inquiry` path and the confirmation and cap blocks; the Undo button is disabled when `status.can_undo` is false.
  - `genesis_view.py`: `SHEET_ROWS` gains `("known_world", "Known world")` shown as `yes`/`no`; the name row shows the premise's name.
  - `debug_view.py`: `debug_lines` draws from `logs.call_lines` plus one head line per call with `started` and `model_seconds`.
  - `FakeSession`, `FakeFlow`: the new method sets (`set_register`, `observe(span, ask)`, no `answer_inquiry`, no `set_tone`).
- [ ] **Step 4: Run** `python -m pytest tests -q` — PASS. Start the app once without an API key (`python -m src`): the start menu shows "Set ANTHROPIC_API_KEY to start." and both world buttons are disabled.
- [ ] **Step 5: Spec** (§13.2: when the lock and the guard are checked). **Commit** `desktop app: register, waiting texts, inquiry inside the call`.

---

### Task 19: The six prompts

§12, with the rules each prompt must carry from §4, §5, §7, §8, §9.

**Files:**
- Create: `prompts/Chronicler-step-prompt.md`, `prompts/Chronicler-explore-prompt.md`, `prompts/Chronicler-genesis-sheet-prompt.md`, `prompts/Chronicler-genesis-world-prompt.md`, `prompts/Chronicler-intake-prompt.md`, `prompts/Chronicler-span-prompt.md`
- Modify: `prompts/Units-SI.md`, `prompts/Units-US.md` only if they mention agents or domains
- Test: `tests/test_shipped_prompts.py`

**Interfaces:**
- Consumes: the tool names and result shapes of Task 9, the input sections of Task 8, the answer schemas of Tasks 13–16, `Limits`.

Each prompt stands alone (it never mentions another prompt, the spec, "v10", agents, domains, canon, ticks or Continuity), states its answer as one JSON object with the exact keys, and gives every cap as the number in `Limits`.

What each must say:
- **step:** the role and the one-writer rule; the three stores and the test for each (§4), with "no moving figure in the knowledge base"; what the input sections are; that the files in the system block are as they were at the start and a file already changed in this call must be read again before it is edited; the work list of §8.3 step 2; a quiet period is valid; the decree is a fixed fact and wins over the knowledge base, with a history entry for what used to be true; formats and caps of knowledge files, `boundaries.md`, `current.md` (header dated the last day of the period, Ongoing section) and history entries (`replaces`, reuse of labels in use); every tool with when to use it; the Inquiry (§8.4: when to ask, the brief, the three options, what to do with each answer, the refusal); the register scale (§9) and that it never overrides `world.yaml`; the narrative rules (§9); world notes never override `world.yaml`, the knowledge base or a decree; the answer `{headline, narrative}`.
- **explore:** no time passes and the header of `current.md` stays; answer from the three stores; when a detail may be established and where it is written; the Unknown and the future answers (§8.5); `clarify` once; the register; the answer `{reply, established}` and that `established` lists exactly what was newly written.
- **genesis-sheet:** up to three questions, one at a time, only for the two reasons of §8.8.2; the sheet fields; Imagined details for a new world only; the standard calendar unless specified; the world's name is not known to it; the answer `{question, sheet}` with exactly one of them null.
- **genesis-world:** what to write (§8.8.6) and in which store; boundaries of the Unknown; `current.md` dated the start date; history only for a known world, most consequential first; invent nothing for a known world; the answer `{headline}`.
- **intake:** the three statuses with their conditions, decree versus standing wish, note replacement by id, the reason; never judge a decree against the knowledge base.
- **span:** short while much is happening, long in quiet times; the limits; the answer `{years, months, days, reason}`.

- [ ] **Step 1: Write the failing tests.**

```python
L = Limits(); P = Path(config.PROMPTS_DIR); read = lambda k: (P / prompt_name(k)).read_text(encoding="utf-8")
def test_prompts_folder_holds_exactly_the_eight_files(): assert sorted(p.name for p in P.iterdir()) == sorted(required_prompt_names())
@pytest.mark.parametrize("kind", CALL_KINDS)
def test_no_trace_of_earlier_designs(kind):
    assert not re.search(r"\b(sub-?agents?|domain agents?|Continuity|canon|dossier|ticks?|inbox|observations file|tone guideline|v10)\b", read(kind), re.I)
@pytest.mark.parametrize("kind, tools", [("step", STEP_TOOLS), ("explore", EXPLORE_TOOLS), ("genesis-world", GENESIS_TOOLS)])
def test_every_tool_of_the_kind_is_named_and_no_other(kind, tools):
    text = read(kind); assert all(f"`{t}`" in text for t in tools) and not any(f"`{t}`" in text for t in ALL_TOOLS - set(tools))
@pytest.mark.parametrize("kind, keys", [("step", ["headline", "narrative"]), ("explore", ["reply", "established"]), ("genesis-world", ["headline"]),
    ("genesis-sheet", ["question", "sheet", "known_world", "magic_notes", "prolog", "world_notes", "imagined", "calendar"]),
    ("intake", ["status", "decree", "notes", "reason", "accepted", "declined", "unclear"]), ("span", ["years", "months", "days", "reason"])])
def test_answer_keys(kind, keys): assert all(f"`{k}`" in read(kind) for k in keys)
@pytest.mark.parametrize("kind, values", [
    ("step", [L.kb_files, L.kb_description_chars, L.boundaries_max, L.ongoing_max, L.ongoing_chars, L.history_summary_chars, L.history_description_chars,
              L.history_about_max, L.label_chars, L.headline_chars, L.narrative_words, L.inquiries_per_step, L.option_chars]),
    ("explore", [L.reply_words, L.history_summary_chars]), ("genesis-world", [L.genesis_history, L.kb_files, L.boundaries_max]),
    ("genesis-sheet", [L.genesis_questions, L.imagined_items, L.notes_max, L.note_chars]), ("intake", [L.notes_max, L.note_chars])])
def test_caps_equal_limits(kind, values):
    text = read(kind).replace(",", ""); assert all(re.search(rf"\b{v}\b", text) for v in values)
def test_step_prompt_names_the_register_ends_and_the_reread_rule():
    t = read("step"); assert "Realistic" in t and "Mythic" in t and "read" in t.lower() and "again" in t.lower()
```

`STEP_TOOLS`, `EXPLORE_TOOLS`, `GENESIS_TOOLS` come from `WorldTools(...).schemas()` on the fixture world, so the test cannot drift from the code.

- [ ] **Step 2: Run** `python -m pytest tests/test_shipped_prompts.py -q` — FAIL. **Step 3: Write the six files.** **Step 4: Run** — PASS; `python -c "from src.prompts import verify_prompts; from src.config import PROMPTS_DIR; verify_prompts(PROMPTS_DIR)"` prints nothing.
- [ ] **Step 5: Commit** `the six prompts of the Chronicler`.

---

### Task 20: Documents and the final sweep

**Files:**
- Modify: `README.md`, `CLAUDE.md`, `.serena/memories/core.md`, `.serena/memories/tech_stack.md`, `.serena/memories/suggested_commands.md`, `.serena/memories/task_completion.md`, `.gitignore` (add `chronicler.toml`)

- [ ] **Step 1: README.** Configuration: the file beside the application, `[models]` and `[effort]` keyed by call kind, no tone. How to play: Intervene states a fact or a standing wish; Explore may establish a missing detail and can then be undone; an Inquiry is answered inside the running step and nothing else is offered while it waits; Settings holds the measuring system and the Realistic–Mythic slider. Remove the sentences about agents, the old layout and worlds made by older versions.
- [ ] **Step 2: `CLAUDE.md` and the Serena memories.** The source map of `core.md` becomes the file structure at the top of this plan; "prompts of the in-app agents" becomes "the six prompts of the Chronicler model"; the config path in `tech_stack.md` is updated.
- [ ] **Step 3: Sweep for leftovers.** Each search must find nothing in `src/` and `tests/`:

```
\b(tick|ticks|dossier|canon|inbox|verdict|preflight|continuity|observations|technology|entity|entities|tone|roll_rnd|agent_world|setup_agent_folder|call_branches|paused)\b     (case-insensitive)
from chronicler|import chronicler
collect_ignore
```

  A hit in ordinary prose ("the entity of…") is reworded; a hit in code is dead code and is deleted with its test.
- [ ] **Step 4: Dead-code check.** For every public function of `src/` (Serena `find_referencing_symbols`), a function referenced only by its own tests is deleted with those tests. Likely candidates: `calendar.parse_span`, `calendar.within_limits`, `Repo.history_text`, `Repo.commit_diff`, `Repo.commit_count`, `notes.validate_notes`.
- [ ] **Step 5: Final runs.**

Run: `python -m pytest tests -q` — PASS.
Run: `python -m pytest tests -q --real-git` — PASS.
Run: `python -c "import src.ui.app"` — no output.
Check `src/`: exactly the files of "File structure after the plan"; `prompts/`: eight files; no `tone/` folder; no `__pycache__` tracked.

- [ ] **Step 6: Commit** `documents for v11; remove leftovers`.
