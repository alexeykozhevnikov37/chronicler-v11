"""What every engine function is handed: the world, its repository, the model client and the run's channels."""
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .calendar import Calendar
from .chron import ChronEnv
from .config import AppConfig, Limits
from .gitops import Repo
from .textio import load_yaml, read_text


@dataclass
class App:
    cfg: AppConfig
    repo: Repo
    client: object
    progress: Callable[[dict], None] = lambda event: None
    stop: threading.Event = field(default_factory=threading.Event)
    call_log: list[dict] = field(default_factory=list)

    @property
    def world(self) -> Path:
        return self.cfg.repo

    @property
    def local_dir(self) -> Path:
        return self.repo.local_dir

    @property
    def env(self) -> ChronEnv:
        """What a call without tools is given."""
        return ChronEnv(self.client, self.cfg.models, self.cfg.effort, self.cfg.prompts_dir, self.cfg.limits,
                        self.progress, self.stop.is_set, self.call_log, self.cfg.units)

    @property
    def calendar(self) -> Calendar:
        return Calendar.from_world(load_yaml(read_text(self.world / "world.yaml")))

    @property
    def limits(self) -> Limits:
        return self.cfg.limits
