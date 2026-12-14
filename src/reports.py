"""Report files: the latest report of each domain agent, kept by the app (spec §7.11)."""
from dataclasses import dataclass, field
from pathlib import Path

from .report import Report
from .roles import DOMAIN_ROLES
from .textio import dump_yaml, load_yaml, read_text, write_text

_CORRECTION = "## Correction"


def report_path(role: str) -> str:
    return f"reports/{role}.md"


@dataclass
class ReportFile:
    role: str
    tick: int
    period: dict | None
    headline: str
    entities: list[str]
    text: str
    corrections: list[str] = field(default_factory=list)


def _render(rf: ReportFile) -> str:
    fm = {"role": rf.role, "tick": rf.tick, "period": rf.period, "headline": rf.headline,
          "entities": list(rf.entities)}
    out = "---\n" + dump_yaml(fm) + "---\n" + rf.text.strip() + "\n"
    for c in rf.corrections:
        out += f"\n{_CORRECTION}\n\n{c.strip()}\n"
    return out


def _parse(path: Path) -> ReportFile:
    raw = read_text(path)
    if not raw.startswith("---\n"):
        raise ValueError(f"{path}: missing frontmatter")
    end = raw.find("\n---\n", 3)
    if end < 0:
        raise ValueError(f"{path}: unterminated frontmatter")
    fm = load_yaml(raw[4:end + 1])
    parts = raw[end + 5:].split(f"\n{_CORRECTION}\n")
    return ReportFile(role=fm["role"], tick=int(fm["tick"]), period=fm.get("period"),
                      headline=fm.get("headline") or "", entities=list(fm.get("entities") or []),
                      text=parts[0].strip(), corrections=[p.strip() for p in parts[1:]])


def write_report(world: Path, role: str, tick: int, period: dict | None, report: Report) -> None:
    rf = ReportFile(role, tick, period, report.headline, list(dict.fromkeys(report.entities)), report.report)
    write_text(Path(world) / report_path(role), _render(rf))


def append_correction(world: Path, role: str, tick: int, period: dict | None, report: Report) -> None:
    rf = load_report(world, role)
    if rf is None or rf.tick != tick:
        write_report(world, role, tick, period, report)
        return
    rf.corrections.append(report.report)
    rf.entities = list(dict.fromkeys([*rf.entities, *report.entities]))
    write_text(Path(world) / report_path(role), _render(rf))


def write_verdict_report(world: Path, tick: int, period: dict | None, verdict: dict) -> None:
    """The Continuity audit as a file in `reports/`, for debugging only: no agent reads it, and it is not one
    of the reports of the domain agents."""
    n = len(verdict.get("violations") or [])
    headline = f"Audit {verdict.get('result')}: {n} violation{'' if n == 1 else 's'}"
    rf = ReportFile("continuity", tick, period, headline, [], dump_yaml(verdict))
    write_text(Path(world) / report_path("continuity"), _render(rf))


def load_report(world: Path, role: str) -> ReportFile | None:
    path = Path(world) / report_path(role)
    return _parse(path) if path.is_file() else None


def latest_reports(world: Path) -> list[ReportFile]:
    found = (load_report(world, r) for r in DOMAIN_ROLES)
    return [rf for rf in found if rf is not None]


def reports_of_tick(world: Path, tick: int) -> list[ReportFile]:
    return [rf for rf in latest_reports(world) if rf.tick == tick]
