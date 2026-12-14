from chronicler.state import *
from chronicler.calendar import Period, WorldDate
from chronicler.config import Limits

def test_counters_and_roundtrip(world):
    s = load_state(world)
    assert s.date == "100-01-01" and s.take("tick") == 1 and s.take("tick") == 2
    s.open_threads = "the comet question"
    save_state(world, s)
    s2 = load_state(world)
    assert s2.counters["tick"] == 3 and s2.open_threads == "the comet question"

def test_schedule_due(world):
    s = load_state(world)
    s.add_schedule([{"date": "105-03-01", "about": ["karth"], "what": "comet"},
                    {"date": "130-01-01", "about": [], "what": "later"}], by="environment")
    due = s.pop_due(Period(WorldDate(100, 1, 1), WorldDate(110, 1, 1)))
    assert [d["what"] for d in due] == ["comet"] and due[0]["by"] == "environment"
    assert [e["what"] for e in s.schedule] == ["later"]

def test_texture(world):
    s = load_state(world)
    s.texture_pool = [{"id": f"tx-T{i}-1", "text": "t", "added_tick": i} for i in range(1, 15)]
    s.age_texture(tick=14, limits=Limits())
    assert len(s.texture_pool) == 10 and s.texture_pool[0]["added_tick"] == 5
    s.use_texture(["tx-T14-1"])
    assert all(t["id"] != "tx-T14-1" for t in s.texture_pool)

def test_last_span_and_ongoing_shown_roundtrip(world):
    s = load_state(world)
    assert s.last_span is None and s.ongoing_shown == []
    s.last_span = {"years": 2, "months": 0, "days": 5}
    s.ongoing_shown = [{"entity": "karth", "what": "fighting"}]
    save_state(world, s)
    s2 = load_state(world)
    assert s2.last_span == s.last_span and s2.ongoing_shown == s.ongoing_shown
