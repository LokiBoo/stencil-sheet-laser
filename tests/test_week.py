"""The shipped week, end to end. It guards against accidents; it does not show that the answers are right."""

import shutil
from collections import Counter

import pytest

from shopfloor import decide, report, trace, walkthrough


@pytest.fixture
def week(tmp_path):
    shutil.copytree(report.DATA, tmp_path / "data")
    return tmp_path / "data"


def statuses(data):
    return {r["order"]: r["status"] for r in report.build(*report.load(data))}


def test_the_week():
    found = statuses(report.DATA)
    assert Counter(found.values()) == {"finished": 17, "needs a person": 6, "ready for packing": 8}
    people = {order for order, status in found.items() if status == "needs a person"}
    assert people == {"2600434", "2600439", "2600441", "2600444", "2600449", "2600457"}


@pytest.mark.parametrize("order", ["2600457", "2600449"])
def test_the_committed_trace_is_current(order):
    committed = report.DATA.parent / "walkthrough" / f"trace-{order}.txt"
    assert trace.render(*report.load(report.DATA), order) == committed.read_text(encoding="utf-8").rstrip("\n")


def test_the_walkthrough_ends_with_five_finished_orders(tmp_path, capsys):
    walkthrough.run(tmp_path / "kept")
    out = capsys.readouterr().out
    assert "1 needs recut, 4 ready for packing" in out and "5 orders. 5 finished." in out
    assert "bad: Jana" in out and "cut 1 on PL2600901" in out


def test_a_cancelled_order_asks_what_to_do_with_its_stencil(week):
    assert decide.main(["2600470", "cancelled", "ok", "--by", "Hana", "--data", str(week)]) == 0
    assert statuses(week)["2600470"] == "needs a person"
    assert decide.main(["2600470", "cancelled-cut", "ok", "--by", "Hana", "--data", str(week)]) == 0
    assert statuses(week)["2600470"] == "cancelled"


def test_judging_the_first_cut_settles_which_one_was_packed(week):
    answer = ["2600449-01", "first-cut", "bad", "--cut", "PL2600121", "--by", "Radek", "--data", str(week)]
    assert decide.main(answer) == 0
    assert statuses(week)["2600449"] == "finished"


def test_an_answer_to_a_question_nobody_asked_is_refused(week, capsys):
    before = (week / "events.jsonl").read_bytes()
    assert decide.main(["2600431", "foil", "ok", "--by", "Hana", "--data", str(week)]) == 1
    assert "no foil question" in capsys.readouterr().err
    assert (week / "events.jsonl").read_bytes() == before
