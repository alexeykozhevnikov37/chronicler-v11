# Chronicler core
Python desktop app (PySide6): simulates an imaginary world with one language model, the Chronicler; each world is its own git repo. Authoritative rules are in `CLAUDE.md` (read it; not repeated here).

## Source map
```
src/
  __main__.py      entry: python -m src
  textio.py        UTF-8 text and YAML files
  calendar.py      dates (also before year 1), spans
  schemas.py       strict-object helpers, the schema that goes to the API
  config.py        Limits (spec §11), Settings, AppConfig, models and efforts per call kind
  prefs.py         units and register
  prompts.py       the six prompt names, compose_system, verify_prompts
  gitops.py        one working tree per world; only module that runs git
  worlds.py        worlds home, world id, list of worlds
  world.py         world sheet schema and checks, world.yaml from the sheet
  state.py         state.yaml: date, last_span
  notes.py         world_notes.md
  knowledge.py     knowledge files and boundaries: parse and check
  current.py       current.md: parse and check
  history.py       history.jsonl, find, labels, read counts, prefetch
  chronicle.py     chronicle entry files
  inputs.py        the second system block and the input message (§6)
  tools.py         WorldTools: the ten tools of §7
  lint.py          lint of the working tree (§10)
  runner.py        Conversation: request loop, cache, cut-offs
  chron.py         a call without tools: structured, corrected, retried
  engine.py        App: what every engine function is handed
  call.py          a call with tools: corrections, lint revisions, retry
  blocks.py        ChoiceBlock and Choice of the Inquiry
  actions.py       intake, span choice, Observe and Intervene
  step.py          one step (§8.3)
  explore.py       Explore (§8.5)
  genesis.py       GenesisFlow (§8.8)
  messages.py      message log
  session.py       WorldSession: what the UI talks to
  logs.py          log files and call lines
  ui/              app, menu, runner, texts, world_view, actions_view, genesis_view, debug_view
prompts/           six Chronicler-*-prompt.md, Units-SI.md, Units-US.md
```
- `docs/specs/chronicler-v11.md`: spec. `docs/plans/`: implementation plans.
- `tests/`: `fakes.py`, `fake_repo.py` and `conftest.py` provide fake model and git; tests never touch the network.

## Layout notes
- `.worktrees/` holds git worktrees (a full copy of the repo each); Serena ignores it, and it is excluded from searches and edits.
- Entry: `chronicler` gui-script or `python -m src`.

Commands: `mem:suggested_commands`. Style: `mem:conventions`. Done-checklist: `mem:task_completion`. Stack: `mem:tech_stack`.
