import shutil

import pytest

from shopfloor import laser, report
from shopfloor.events import EventLog

START = "01.12.2026;07:00:00;obsluha;JOB_START;pl2600901 - kopie.nst;;SS_0130_STD;0,13;;;;"
DONE = "01.12.2026;07:10:00;obsluha;PART_DONE;pl2600901 - kopie.nst;2600901_01;SS_0130_STD;0,13;1777;322,9;W102;Focus"


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "laser").mkdir()
    return tmp_path / "laser"


def write(folder, name, *lines, tail=""):
    text = "".join(line + "\r\n" for line in (";".join(laser.COLUMNS), *lines)) + tail
    (folder / name).write_bytes(text.encode(laser.ENCODING))


def add(folder, log):
    """What the production command does, on this log."""
    return [log.append(**row) for row in laser.new_rows(log, folder)]


def test_a_line_becomes_an_event_that_names_its_source(folder, log):
    write(folder, "a.csv", START, DONE)
    e = add(folder, log)[1]
    assert (e.event_status, e.traveller_id, e.sheet_id) == (laser.PART_DONE, "2600901-01", "PL2600901")
    assert e.created_at.isoformat() == "2026-12-01T07:10:00+01:00"
    assert (e.payload["foil_um"], e.payload["code"], e.payload["file"], e.payload["line"]) == (130, "W102", "a.csv", 3)


def test_a_later_copy_adds_only_its_new_lines(folder, log):
    write(folder, "a.csv", START, tail=DONE[:40])
    assert len(add(folder, log)) == 1
    assert add(folder, log) == []
    write(folder, "later copy.csv", START, DONE)
    assert [e.event_status for e in add(folder, log)] == [laser.PART_DONE]
    assert add(folder, log) == []


def test_an_unfinished_line_is_kept_as_unread_once_a_later_day_exists(folder, log):
    write(folder, "a.csv", START, tail=DONE[:40])
    add(folder, log)
    write(folder, "b.csv", START.replace("01.12.", "02.12."))
    assert [e.event_status for e in add(folder, log)] == [laser.UNREAD, laser.JOB_STARTED]


@pytest.mark.parametrize(
    "line",
    [
        DONE.replace("PART_DONE", "PART_LOST"),
        DONE.replace("2600901_01", "logo"),
        DONE.replace("0,13", "thin"),
        DONE + ";extra",
        "nonsense",
    ],
)
def test_a_line_that_cannot_be_read_is_kept(folder, log, line):
    write(folder, "a.csv", START, line)
    e = add(folder, log)[1]
    assert e.event_status == laser.UNREAD
    assert e.payload["raw"] == line and e.payload["error"]


def test_calibration_is_ignored(folder, log):
    write(folder, "a.csv", DONE.replace("pl2600901 - kopie", "KALIBRACE").replace("2600901_01", "TESTPATTERN"))
    assert add(folder, log) == []


def test_a_wrong_clock_is_corrected_only_before_its_change(folder, log):
    change = "01.12.2026;07:08:00;obsluha;SYS_TIME;;;;;;;;Time changed from 01.12.2026 07:12:00 to 01.12.2026 07:08:00"
    write(folder, "a.csv", START, DONE, change, DONE.replace("07:10", "07:09"))
    stored = add(folder, log)
    assert [f"{e.created_at:%H:%M}" for e in stored] == ["07:00", "07:10", "07:08", "07:09"]
    assert [f"{e.created_at:%H:%M}" for e in laser.on_shop_time(stored)] == ["06:56", "07:06", "07:08", "07:09"]


def test_a_missing_share_adds_nothing(tmp_path, capsys):
    assert laser.main(["--data", str(tmp_path)]) == 1
    assert "Nothing was added" in capsys.readouterr().err
    assert not (tmp_path / "events.jsonl").exists()


def test_the_week_reads_the_same_before_and_after_the_laser_is_added(tmp_path):
    data = tmp_path / "data"
    shutil.copytree(report.DATA, data)
    before = (data / "events.jsonl").read_bytes()
    rows = report.build(*report.load(data))
    assert (data / "events.jsonl").read_bytes() == before
    assert laser.main(["--data", str(data)]) == 0
    assert report.build(*report.load(data)) == rows
    added = [e for e in EventLog(data / "events.jsonl") if e.station_id == laser.MACHINE]
    assert sum(e.event_status == laser.PART_DONE for e in added) == 44
    assert not any(e.event_status == laser.UNREAD for e in added)
