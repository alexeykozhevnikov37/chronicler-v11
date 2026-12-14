# Chronicler

A desktop app that simulates an imaginary world through time with language models and tells its history as narrative.

You describe a world. Each time you act, the Chronicler moves the world forward by a span of time. The app does in code whatever code can do and calls a model only for judgment. Each world is its own git repository, so the full history is on disk, and nothing is told to you that is not recorded there.

## Requirements

- Python 3.11 or newer
- git
- An Anthropic API key

## Install

```
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -e .                # add ".[dev]" to run the tests
```

## Launch

```
set ANTHROPIC_API_KEY=sk-ant-...        # Linux/macOS: export ANTHROPIC_API_KEY=...
chronicler                              # or: python -m chronicler
```

Without the key, the start menu says so and New world and Load world are disabled.

### Configuration (optional)

Settings are read from `~/.chronicler/chronicler.toml`. Set `CHRONICLER_CONFIG` to use another path.

```toml
[app]
worlds_home = "D:/Chronicler/worlds"   # default: ~/Chronicler/worlds
logs_dir = "D:/Chronicler/logs"         # default: logs/ in the application folder, one folder per world;
                                        # the environment variable CHRONICLER_LOG_DIR overrides it

[models]                                # model per role; "chronicler" is the default for its calls
# environment = "..."
# chronicler_chronicle = "..."          # per kind of Chronicler call; intake, span and recall default to Haiku

[limits]                                # any numeric limit from chronicler/config.py (Limits)
```

## How to play

**1. Create a world.** Choose **New world**.
- Fill in the world name and a description. You can also add a map picture.
- Answer up to three questions from the Chronicler.
- Read the world sheet (magic level, calendar, prolog). **Confirm** it, or **Deny** it and say what to change.
- **Load world** reopens an existing world.

**2. Act.** On the world screen, pick one of the **Next actions**:

| Action | What it does |
|---|---|
| **Observe** | Let time pass. Give a span in years, months and days, or let the Chronicler decide. |
| **Intervene** | Describe a decree or an event, then choose the span. The world responds to it. |
| **Explore** | Ask a question about the world. It reads the records and may ask you one clarifying question. It changes nothing in the world's timeline. |
| **Undo** | Erase the previous step. |

The chronicle of each step appears in the main area. The left panel lists your earlier messages, and you can select one to reread it. The status line shows the date and the ongoing events.

**3. Answer Inquiries.** Sometimes a step pauses because an agent needs a fact only you can give. Pick one of the three suggested answers or write your own. The step then continues. While a step is paused, only Explore and Undo are available.

## Where things are

- `src/`: the app. `src/ui/`: the desktop UI.
- `prompts/`: system prompts of the in-app agents.
- `docs/specs/`: the specification. `docs/plans/`: implementation plans.
- `<worlds home>/<world>/`: one git repository per world; the world's files sit at its root. Worlds made with an older version (files under `worlds/<world>/`) are not found by Load world. Only the app writes to it.

## Tests

```
pip install -e ".[dev]"
python -m pytest
```

The suite never touches the network. By default it fakes git. `python -m pytest --real-git` runs the same tests on real git; run it before merging changes to `src/gitops.py` or `tests/fake_repo.py`.
