import pytest

from shopfloor.stock import Ledger, StockError


def issue(ledger, clock, sheet_id="PL1", item="sheet-130"):
    return ledger.move(
        created_at=clock(),
        item=item,
        from_location="stores",
        to_location="wip",
        quantity=1,
        reason="issue",
        sheet_id=sheet_id,
    )


def test_move_and_balances(ledger, clock):
    issue(ledger, clock)
    assert ledger.balances() == {("sheet-130", "stores"): -1, ("sheet-130", "wip"): 1}
    assert ledger.held("wip", "PL1") == {"sheet-130": 1}
    assert ledger.held("wip", "PL2") == {}


def test_reverse_swaps_from_and_to(ledger, clock):
    row = issue(ledger, clock)
    back = ledger.reverse(row, created_at=clock(), note="wrong sheet")
    assert (back.from_location, back.to_location, back.reason, back.reverses_id) == ("wip", "stores", "reversal", row.id)
    assert ledger.balances() == {}


def test_a_movement_is_reversed_once(ledger, clock):
    row = issue(ledger, clock)
    back = ledger.reverse(row, created_at=clock())
    with pytest.raises(StockError) as again:
        ledger.reverse(row, created_at=clock())
    assert again.value.status == 409
    with pytest.raises(StockError) as of_reversal:
        ledger.reverse(back, created_at=clock())
    assert of_reversal.value.status == 409


@pytest.mark.parametrize(
    "change",
    [{"item": "sheet-999"}, {"to_location": "shelf"}, {"to_location": "stores"}, {"quantity": 0}],
)
def test_bad_movements_are_refused(ledger, clock, change):
    movement = dict(
        created_at=clock(), item="sheet-130", from_location="stores", to_location="wip", quantity=1, reason="issue"
    )
    with pytest.raises(StockError) as refused:
        ledger.move(**{**movement, **change})
    assert refused.value.status == 422


def test_ledger_reloads_from_its_file(ledger, clock):
    issue(ledger, clock)
    assert list(Ledger(ledger.path)) == list(ledger)
