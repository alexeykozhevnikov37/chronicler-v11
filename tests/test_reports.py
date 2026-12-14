from chronicler.report import Report
from chronicler.reports import (append_correction, latest_reports, load_report, report_path,
                                reports_of_tick, write_report)

PERIOD = {"from": "100-01-02", "to": "110-01-01"}


def rep(headline="Grain is short.", text="Grain fell by 3 percent.", entities=("karth",)):
    return Report(headline=headline, report=text, entities=list(entities))


def test_write_and_load(tmp_path):
    assert report_path("economy") == "reports/economy.md"
    assert load_report(tmp_path, "economy") is None
    write_report(tmp_path, "economy", 4, PERIOD, rep())
    write_report(tmp_path, "environment", 4, None, rep("Dry.", "No rain.", []))
    rf = load_report(tmp_path, "economy")
    assert (rf.role, rf.tick, rf.period, rf.headline) == ("economy", 4, PERIOD, "Grain is short.")
    assert rf.entities == ["karth"] and rf.text == "Grain fell by 3 percent." and rf.corrections == []
    assert [r.role for r in latest_reports(tmp_path)] == ["environment", "economy"]
    assert (tmp_path / "reports" / "economy.md").read_text(encoding="utf-8").endswith("\n")
    assert load_report(tmp_path, "culture") is None


def test_correction_is_appended(tmp_path):
    write_report(tmp_path, "economy", 4, PERIOD, rep(entities=["karth", "velm"]))
    append_correction(tmp_path, "economy", 4, PERIOD, rep("", "It was 4 percent.", ["velm", "oran"]))
    append_correction(tmp_path, "economy", 4, PERIOD, rep("", "And the price held.", []))
    rf = load_report(tmp_path, "economy")
    assert rf.text == "Grain fell by 3 percent." and rf.headline == "Grain is short."
    assert rf.corrections == ["It was 4 percent.", "And the price held."]
    assert rf.entities == ["karth", "velm", "oran"]


def test_correction_without_a_file_of_this_tick_writes_one(tmp_path):
    append_correction(tmp_path, "economy", 5, PERIOD, rep("", "Fix.", ["karth"]))
    rf = load_report(tmp_path, "economy")
    assert rf.tick == 5 and rf.text == "Fix." and rf.corrections == []
    write_report(tmp_path, "economy", 4, PERIOD, rep())
    append_correction(tmp_path, "economy", 5, PERIOD, rep("", "Fix again.", []))
    assert load_report(tmp_path, "economy").text == "Fix again."


def test_reports_of_tick_skips_older_files(tmp_path):
    write_report(tmp_path, "environment", 3, PERIOD, rep())
    write_report(tmp_path, "economy", 4, PERIOD, rep())
    write_report(tmp_path, "culture", 4, PERIOD, rep())
    assert [r.role for r in reports_of_tick(tmp_path, 4)] == ["economy", "culture"]
    assert reports_of_tick(tmp_path, 9) == []
