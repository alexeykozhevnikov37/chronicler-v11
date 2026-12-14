"""A stand-in for GenesisFlow that plays scripted steps; records every call."""
import threading

from src.genesis import Sheet

SHEET = {
    "known_world": False, "magic": "low", "magic_notes": "Rare wells of light.",
    "prolog": "Grain fills the valleys of Valdoria.",
    "world_notes": ["Keep the telling gentle.", "Few wars."],
    "imagined": ["The Reach has three river-kingdoms.", "Salt is traded by weight."],
    "calendar": {
        "months": [{"name": "Sowing", "days": 30}, {"name": "Reaping", "days": 31}],
        "seasons": [{"name": "Spring", "months": ["Sowing"]}, {"name": "Autumn", "months": ["Reaping"]}],
        "start_date": "431-01-01",
    },
}


class FakeFlow:
    def __init__(self):
        self.steps: list = [Sheet(SHEET)]
        self.calls: list[tuple] = []
        self.block: threading.Event | None = None
        self.confirm_error: Exception | None = None
        self.units = "SI"
        self.register = 50
        self.warning = ""   # set by a test: the push of confirm() failed

    def _next(self):
        if self.block is not None:
            self.block.wait(5)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    def start(self, premise):
        self.calls.append(("start", premise.name))
        return self._next()

    def answer(self, text):
        self.calls.append(("answer", text))
        return self._next()

    def set_units(self, units):
        self.units = units
        self.calls.append(("set_units", units))

    def set_register(self, value):
        self.register = value
        self.calls.append(("set_register", value))

    def deny(self, changes, premise=None):
        self.calls.append(("deny", changes, premise))
        return self._next()

    def confirm(self):
        self.calls.append(("confirm",))
        if self.confirm_error is not None:
            raise self.confirm_error
        return "valdoria"
