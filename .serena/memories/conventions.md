# Conventions
Project rules live in `CLAUDE.md` (code vs model judgment, `Limits` for all numeric caps, git only in `gitops.py`, date format `Y-MM-DD`, POSIX world paths, UTF-8/`\\n`/trailing newline, spec edited in same commit as behavior change).
Additional:
- Behavior is defined by `docs/specs/chronicler-v11.md`; read the touched sections first. Plans in `docs/plans/` fix interface names; follow them.
- Changing the model's behavior usually means editing the call kind's file in `prompts/` as well as the spec.
- Commit messages: short imperative, `fix:`-style prefixes appear in history.
