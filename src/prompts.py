"""Which prompt file each call kind uses, and the check that every one of them exists."""
from pathlib import Path

# The closed list of model calls (§12).
CALL_KINDS = ("step", "explore", "genesis-sheet", "genesis-world", "intake", "span")


def prompt_name(kind: str) -> str:
    return f"Chronicler-{kind}-prompt.md"


def required_prompt_names() -> list[str]:
    return [prompt_name(k) for k in CALL_KINDS] + ["Units-SI.md", "Units-US.md"]


def verify_prompts(prompts_dir: Path) -> None:
    """Fail fast: raise FileNotFoundError naming every prompt file that is missing."""
    missing = [n for n in required_prompt_names() if not (Path(prompts_dir) / n).is_file()]
    if missing:
        raise FileNotFoundError(f"missing system prompts in {prompts_dir}: {', '.join(missing)}")


def read_prompt(prompts_dir: Path, name: str) -> str:
    path = Path(prompts_dir) / name
    if not path.is_file():
        raise FileNotFoundError(f"system prompt not found: {path}")
    return path.read_text(encoding="utf-8")


def compose_system(prompts_dir: Path, kind: str, units: str) -> str:
    """A system prompt: the text about the measuring system, then the prompt of the call kind."""
    return read_prompt(prompts_dir, f"Units-{units}.md") + "\n" + read_prompt(prompts_dir, prompt_name(kind))
