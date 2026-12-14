# Chronicler

A Python app that simulates an imaginary world through time with language models and stores it in a git repository.

## Where things are
- `docs/specs/chronicler-v11.md`: the specification. It is the source of truth; read the sections a task touches before changing anything.
- `docs/plans/`: implementation plans. Follow the current plan's interfaces and names.
- `prompts/`: system prompts of the in-app agents.
- `src/`: the app. `tests/`: its tests.

## Rules
- The application does in code whatever code can do; it calls an agent only for judgment.
- Every numeric limit lives in `chronicler/config.py` (`Limits`). No literal caps elsewhere.
- Only `chronicler/gitops.py` runs git.
- Dates are `Y-MM-DD`, for example `431-06-12`.
- Paths inside a world are POSIX-style and relative to the world folder, on every platform.
- Text files are UTF-8, use `\n` and end with a newline.
- A change of behavior edits the spec section it touches in the same commit.
- Run the tests with `python -m pytest tests -q`; git is faked there. `python -m pytest tests -q --real-git` checks real git and must pass before merging changes to `chronicler/gitops.py` or `tests/fake_repo.py`. UI tests run offscreen and need no display.
- A change to a public `Repo` method changes `FakeRepo` and the contract test in the same commit.
- Read, search and edit code only with Serena tools. Never use Read, Grep or Edit on code files. Markdown (spec, prompts, plans) is read with Read and edited with Edit.
- Serena takes the folder the session was started in as its project and cannot change it later. So at the start of every session that touches code, check that Serena's active project is the folder you will work in.
- Work in a git worktree only in a session that was started inside that worktree's folder. If a task asks for a new worktree, create it under `.worktrees/`, then stop and ask the user to start a new session from that folder; do not switch into it and do not dispatch subagents into it. Subagents share the session's Serena, so they work only in the folder the session was started in.
- If Serena cannot be used on the code you are working on, stop. This covers Serena not being activated and Serena not seeing the files, for example in a git worktree that its project ignores. Do not read or change the code by any other means; escalate to the user immediately and wait.
- Write a new text in CLAUDE.md only if it is useful for the majority of tasks in the project.
