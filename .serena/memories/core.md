# Chronicler core
Python desktop app (PySide6): simulates an imaginary world with LLM agents; each world is its own git repo. Authoritative rules are in `CLAUDE.md` (read it; not repeated here).

## Source map
- `src/`: app. `src/ui/`: PySide6 UI (`app.py` entry, `*_view.py`, `runner.py`, `texts.py`).
- `src/config.py`: `Limits` (all numeric caps), model/config loading. `gitops.py`: only module that runs git.
- Step pipeline modules: `step.py`, `tick.py`, `call.py`, `runner.py`, `actions.py`, `genesis.py`, `explore.py`, `decree.py`, `inbox.py`, `narrate.py`, `report.py`, `reports.py` (the latest report of each agent as a file), `lint.py`, `verdict.py`.
- World data/model modules: `world.py`, `worlds.py`, `entity.py`, `canon.py`, `dossier.py`, `calendar.py`, `record.py`, `state.py`, `notes.py`, `index.py`, `observations.py` (the observations files of each domain).
- `policy.py` (access rules: which role may read or write which path), `tools.py` (the tools of the agents, bound by those rules).
- Others: `brief.py`, `packet.py`, `chron.py`, `blocks.py`, `session.py`, `technology.py`, `textio.py`, `logs.py`, `messages.py`, `prefs.py`, `schemas.py`.
- `roles.py`, `prompts.py`: agent roles and prompt loading from `prompts/`.
- `docs/specs/chronicler-v11.md`: spec (v8/v9 are superseded). `docs/plans/`: numbered plans (1-9); `docs/problems.txt`: user's run notes.
- `tests/`: `fakes.py` and `conftest.py` provide fake model/call infrastructure; tests never touch the network.

## Layout notes
- `.worktrees/` holds git worktrees (a full copy of the repo each); Serena ignores it, and it is excluded from searches and edits.
- Entry: `chronicler` gui-script or `python -m chronicler`.

Commands: `mem:suggested_commands`. Style: `mem:conventions`. Done-checklist: `mem:task_completion`. Stack: `mem:tech_stack`.
