from conftest import cut_sheet
from shopfloor import status
from shopfloor.status import CUT, CUTTING, PACKED, PACKED_EARLIER, RELEASED, SCRAPPED, order_state, stencil_states

T = "2600001-01"


def state(log, traveller_id=T):
    return stencil_states(log)[traveller_id].state


def test_scanned_onto_a_sheet_is_cutting(laser, log, clock):
    laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    laser.record("laser.scan", sheet_id="PL1", traveller_id=T, at=clock())
    assert state(log) == CUTTING


def test_a_completed_sheet_cuts_its_stencil(laser, log, clock):
    cut_sheet(laser, clock, "PL1", [T])
    s = stencil_states(log)[T]
    assert (s.state, s.sheet_id, s.order_id) == (CUT, "PL1", "2600001")


def test_packed_after_cut(laser, packing, log, clock):
    cut_sheet(laser, clock, "PL1", [T])
    packing.record("packing.pack", traveller_id=T, at=clock(300))
    assert state(log) == PACKED


def test_scrapped_stencil_stays_scrapped_when_the_sheet_completes(laser, log, clock):
    laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    laser.record("laser.scan", sheet_id="PL1", traveller_id=T, at=clock())
    laser.record("laser.stencils-scanned", sheet_id="PL1", at=clock())
    laser.record("laser.scrap", sheet_id="PL1", traveller_id=T, payload={"reason": "Bad cut"}, at=clock(20))
    laser.record("laser.complete", sheet_id="PL1", at=clock(20))
    assert state(log) == SCRAPPED


def test_recut_after_scrap(laser, log, clock):
    laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    laser.record("laser.scan", sheet_id="PL1", traveller_id=T, at=clock())
    laser.record("laser.stencils-scanned", sheet_id="PL1", at=clock())
    laser.record("laser.scrap", sheet_id="PL1", traveller_id=T, payload={"reason": "Bad cut"}, at=clock(20))
    laser.record("laser.complete", sheet_id="PL1", at=clock(20))
    cut_sheet(laser, clock, "PL2", [T])
    s = stencil_states(log)[T]
    assert (s.state, s.sheet_id) == (CUT, "PL2")


def test_restart_after_complete_then_recut(laser, packing, log, clock):
    cut_sheet(laser, clock, "PL1", [T])
    packing.record("packing.pack", traveller_id=T, at=clock(300))
    laser.record("laser.restart", traveller_id=T, payload={"previous": "scrap", "reason": "Customer change"}, at=clock())
    assert state(log) == SCRAPPED
    cut_sheet(laser, clock, "PL2", [T])
    assert state(log) == CUT


def test_a_voided_scrap_does_not_count(laser, log, clock):
    laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    laser.record("laser.scan", sheet_id="PL1", traveller_id=T, at=clock())
    scrap = laser.record("laser.scrap", sheet_id="PL1", traveller_id=T, payload={"reason": "Bad cut"}, at=clock())
    laser.void(scrap.id, reason="Wrong traveller", at=clock())
    laser.record("laser.stencils-scanned", sheet_id="PL1", at=clock())
    laser.record("laser.complete", sheet_id="PL1", at=clock(20))
    assert state(log) == CUT


def test_order_state():
    assert order_state([PACKED, PACKED]) == status.FINISHED
    assert order_state([CUT, PACKED]) == status.READY_FOR_PACKING
    assert order_state([CUT, SCRAPPED]) == status.NEEDS_RECUT
    assert order_state([CUTTING]) == status.IN_PROGRESS
    assert order_state([RELEASED]) == status.NOT_STARTED
    assert order_state([PACKED_EARLIER, PACKED]) == status.PACKED_EARLIER
    assert order_state([PACKED_EARLIER, CUT]) == status.READY_FOR_PACKING
