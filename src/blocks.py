"""The choice block of an Inquiry (§8.4, §13.5)."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from .config import Limits

_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")


@dataclass
class ChoiceBlock:
    brief: str
    options: list[str]
    boundary: str
    kind: str = "inquiry"
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ChoiceBlock":
        return cls(d["brief"], list(d["options"]), d.get("boundary") or "", d.get("kind") or "inquiry",
                   d.get("error") or "")


@dataclass
class Choice:
    option: int   # 1 is the user's own text, 2-4 are the generated options
    text: str


def choice_error(c: Choice) -> str | None:
    if c.option == 1 and not c.text.strip():
        return "Write your answer, or pick another option."
    return None


def result_of(c: Choice) -> dict:
    return {"choice": "own" if c.option == 1 else str(c.option - 1), "text": c.text}


def check_block(brief: str, options: list[str], limits: Limits) -> list[str]:
    errors = []
    brief = brief.strip()
    n = len(_SENTENCE_END.findall(brief))
    if n > limits.brief_sentences:
        errors.append(f"the brief has {n} sentences; at most {limits.brief_sentences}")
    if not brief.endswith("?"):
        errors.append("the brief must end with a question mark")
    if len(options) != limits.choice_options:
        errors.append(f"there must be exactly {limits.choice_options} options")
    for i, o in enumerate(options, 1):
        if not (o.strip() and len(o) <= limits.option_chars):
            errors.append(f"option {i} must be 1 to {limits.option_chars} characters")
    if len(set(options)) != len(options):
        errors.append("the options must all be different")
    return errors
