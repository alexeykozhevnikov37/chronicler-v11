"""Which prompt file each call uses, and the check that every one of them exists."""
from pathlib import Path

from .prefs import TONES
from .roles import DOMAIN_ROLES, ROLES

CHRONICLER_KINDS = ("intake", "span", "inquiry_block", "confirm_block", "end_of_tick", "chronicle",
                    "followups", "explore_route", "explore_answer", "genesis-turn", "genesis-fix",
                    "genesis-world", "genesis-environment", "genesis-arcana", "genesis-population",
                    "genesis-economy", "genesis-culture", "genesis-factions", "genesis-conflict",
                    "genesis-general-canon")
EXPLORE_PROMPT = "Domain-explore-prompt.md"
PREFLIGHT_PROMPT = "Continuity-preflight-prompt.md"


def role_prompt_name(role: str, mode: str = "tick") -> str:
    if mode == "explore" and role in DOMAIN_ROLES:
        return EXPLORE_PROMPT
    if role == "continuity":
        return PREFLIGHT_PROMPT if mode == "preflight" else "Continuity-audit-prompt.md"
    return f"{role.capitalize()}-system-prompt.md"


def genesis_kind(role: str) -> str:
    """The kind of the Genesis call that writes the files of one domain."""
    return f"genesis-{role}"


def chronicler_prompt_name(kind: str) -> str:
    return f"Chronicler-{kind}-prompt.md"


def compose_system(prompts_dir: Path, name: str, units: str) -> str:
    """A system prompt: the text about the measuring system, then the prompt itself."""
    return read_prompt(prompts_dir, f"Units-{units}.md") + "\n" + read_prompt(prompts_dir, name)


TONE_FILES = tuple(t for t in TONES if t != "other")     # `other` has no guideline file: its note is the guideline


def tone_guideline(tone_dir: Path | None, tone: str | None, note: str = "") -> str:
    """The text of `<tone_dir>/Tone-<tone>.md`, or the user's note for `other`; empty when there is no text:
    no file, a missing file or a blank one."""
    if tone == "other":
        return note.strip()
    if tone not in TONE_FILES or tone_dir is None:
        return ""
    path = Path(tone_dir) / f"Tone-{tone}.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    return text if text.strip() else ""


def required_prompt_names() -> list[str]:
    names = [role_prompt_name(r) for r in ROLES]
    names += [EXPLORE_PROMPT, PREFLIGHT_PROMPT]
    names += [chronicler_prompt_name(k) for k in CHRONICLER_KINDS]
    names += ["Units-SI.md", "Units-US.md"]
    return names


def required_tone_names() -> list[str]:
    return [f"Tone-{t}.md" for t in TONE_FILES]


def verify_prompts(prompts_dir: Path) -> None:
    """Fail fast: raise FileNotFoundError naming every prompt file that is missing."""
    missing = [n for n in required_prompt_names() if not (Path(prompts_dir) / n).is_file()]
    if missing:
        raise FileNotFoundError(f"missing system prompts in {prompts_dir}: {', '.join(missing)}")


def verify_tones(tone_dir: Path) -> None:
    """Fail fast: raise FileNotFoundError naming every tone file that is missing."""
    missing = [n for n in required_tone_names() if not (Path(tone_dir) / n).is_file()]
    if missing:
        raise FileNotFoundError(f"missing tone files in {tone_dir}: {', '.join(missing)}")


def read_prompt(prompts_dir: Path, name: str) -> str:
    path = Path(prompts_dir) / name
    if not path.is_file():
        raise FileNotFoundError(f"system prompt not found: {path}")
    return path.read_text(encoding="utf-8")
