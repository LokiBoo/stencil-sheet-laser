"""The status rule on the laser's cuts. Each case is a short list of what happened, in minutes."""

from datetime import date, datetime, timedelta

import pytest

from shopfloor.events import Event
from shopfloor.laser import TIMEZONE
from shopfloor.orders import OrderLine
from shopfloor.status import orders, stencil_state

T0 = datetime(2026, 12, 1, 7, tzinfo=TIMEZONE)
A, B = "2600001-01", "2600001-02"


def start(minute, sheet="PL1", item="sheet-130"):
    return minute, "laser.start", None, sheet, {"item": item}


def complete(minute, sheet="PL1", **payload):
    return minute, "laser.complete", None, sheet, payload


def machine(minute, status, traveller=None, sheet="PL1", **payload):
    return minute, f"machine.{status}", traveller, sheet, {"job": sheet, "foil_um": 130, **payload}


def run(minute, *travellers, sheet="PL1", **payload):
    """A run of ten minutes that cuts its stencils after five."""
    return [
        machine(minute, "job-started", sheet=sheet),
        *[machine(minute + 5, "part-done", t, sheet, **payload) for t in travellers],
        machine(minute + 10, "job-ended", sheet=sheet),
    ]


def scrap(minute, sheet="PL1"):
    return minute, "laser.scrap", A, sheet, {"reason": "Bad cut"}


def pack(minute, traveller=A):
    return minute, "packing.pack", traveller, None, {}


def problem(minute):
    return minute, "laser.problem", None, "PL1", {"reason": "Program error"}


def restart(minute, previous, reason):
    return minute, "laser.restart", A, None, {"previous": previous, "reason": reason}


def order(*records, sheets=("PL1",)):
    """The order's status, its stencils' states and the names of its open questions."""
    lines = {
        t: OrderLine(t, "2600001", "Test Customer", 130, date(2026, 12, 4), T0 - timedelta(days=1), sheet)
        for t, sheet in zip((A, B), sheets)
    }
    events = []
    for n, (minute, status, traveller, sheet, payload) in enumerate(records, start=1):
        if status.startswith("machine."):
            payload = {"file": "a.csv", "line": n, "raw": "", "occurrence": 1, **payload}
        events.append(Event(n, T0 + timedelta(minutes=minute), "x", status, traveller, sheet, "Jana", payload))
    found = orders(events, lines)["2600001"]
    return found.status, [stencil_state(s) for s in found.stencils if s.known], [q.name for q in found.questions]


def test_cut_and_packed_without_a_scan_at_the_laser():
    assert order(start(0), *run(1, A), complete(12)) == ("ready for packing", ["cut"], [])
    assert order(start(0), *run(1, A), complete(12), pack(20)) == ("finished", ["packed"], [])


def test_an_order_with_no_events_is_still_there():
    assert order() == ("not cut in this log", ["not cut in this log"], [])


def test_one_scrap_does_not_condemn_the_sheet():
    result = order(start(0), *run(1, A, B), scrap(11), complete(12), sheets=("PL1", "PL1"))
    assert result == ("needs recut", ["needs recut", "cut"], [])


def test_a_scrap_during_the_run_counts_when_the_laser_reports_the_cut_later():
    assert order(start(0), *run(1, A), scrap(3), complete(12))[0] == "needs recut"


def test_a_scrap_during_a_recut_is_not_taken_for_the_first_cut():
    first = [start(0), *run(1, A), scrap(12), complete(13)]
    assert order(*first, start(20), *run(21, A), scrap(23), complete(32))[0] == "needs recut"


def test_a_recut_is_packed():
    first = [start(0), *run(1, A), scrap(12), complete(13)]
    assert order(*first, start(20, "PL2"), *run(21, A, sheet="PL2"), pack(40)) == ("finished", ["packed"], [])


def test_a_scrapped_sheet_scraps_what_was_cut_on_it():
    scrapped = (12, "laser.scrap-sheet", None, "PL1", {"reason": "Machine error"})
    assert order(start(0), *run(1, A), scrapped)[0] == "needs recut"
    assert order(start(0), *run(1, A), scrapped, start(20), *run(21, A), complete(32), pack(40))[0] == "finished"


def test_a_second_pack_scan_is_a_duplicate():
    assert order(start(0), *run(1, A), complete(12), pack(20), pack(21)) == ("finished", ["packed"], [])


def test_packed_after_a_scrap_goes_to_a_person():
    assert order(start(0), *run(1, A), scrap(11), pack(20))[2] == ["unclear"]


def test_two_cuts_nobody_judged_go_to_a_person():
    status, _, questions = order(start(0), *run(1, A), start(20, "PL2"), *run(21, A, sheet="PL2"), pack(40))
    assert (status, questions) == ("needs a person", ["first-cut"])


def test_a_customer_change_asks_for_a_recut_and_then_about_it():
    first = [start(0), *run(1, A), complete(12), pack(15), restart(20, "kept", "Customer change")]
    assert order(*first)[0] == "needs recut"
    recut = [start(30, "PL2"), *run(31, A, sheet="PL2"), pack(50)]
    assert order(*first, *recut) == ("needs a person", ["packed"], ["bill", "revision"])


@pytest.mark.parametrize("answer, expected", [({}, "needs a person"), ({"problem_solved": True}, "finished")])
def test_a_sheet_problem_is_open_until_the_operator_says_solved(answer, expected):
    assert order(start(0), problem(1), *run(1, A), complete(12, **answer), pack(20))[0] == expected


def test_wrong_foil_and_a_laser_warning_go_to_a_person():
    assert order(start(0, item="sheet-150"), *run(1, A), complete(12))[2] == ["foil"]
    assert order(start(0), *run(1, A, foil_um=150), complete(12))[2] == ["foil"]
    assert order(start(0), *run(1, A, code="W102"), complete(12))[2] == ["warning"]


def test_a_number_that_is_not_in_the_order_book_goes_to_a_person():
    status, _, questions = order(start(0), *run(1, A), complete(12), pack(20), pack(21, "2600001-06"))
    assert (status, questions) == ("needs a person", ["number"])


def test_a_stencil_cut_before_this_log_raises_no_question():
    assert order(pack(0)) == ("packed, cut not in this log", ["packed, cut not in this log"], [])
    damaged = (0, "packing.problem", A, None, {"reason": "Damaged"})
    assert order(damaged) == ("needs recut", ["needs recut"], [])


def test_one_line_cut_before_this_log_and_one_cut_in_it():
    today = [pack(0), start(1), *run(2, B), complete(13)]
    assert order(*today, sheets=("PL0", "PL1"))[0] == "ready for packing"
    assert order(*today, pack(20, B), sheets=("PL0", "PL1"))[0] == "packed, cut not in this log"


def test_a_stencil_its_sheet_ran_without_goes_to_a_person():
    assert order(start(0), *run(1, B), complete(12), sheets=("PL1", "PL1"))[2] == ["unclear"]
