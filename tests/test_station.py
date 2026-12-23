import pytest

from conftest import cut_sheet
from shopfloor.station import Station, StationError


def refused(call, status):
    with pytest.raises(StationError) as err:
        call()
    assert err.value.status == status
    return err.value


def test_nothing_is_recorded_before_login(log, ledger, clock):
    laser = Station("laser", log, ledger)
    refused(lambda: laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock()), 401)
    assert len(log) == 0


def test_a_traveller_scanned_at_login_is_refused_and_recorded(log, ledger, clock):
    laser = Station("laser", log, ledger)
    refused(lambda: laser.login("2600001-01", at=clock()), 401)
    assert [e.event_status for e in log] == ["station.login-refused"]
    assert laser.operator() is None


def test_another_badge_takes_the_station_over(laser, clock, log):
    laser.login("opPetr", at=clock())
    assert laser.operator() == "Petr"
    assert [e.payload.get("reason") for e in log if e.event_status == "station.logout"] == ["takeover"]


def test_idle_logout(laser, clock):
    laser.logout(at=clock(5), reason="idle")
    assert laser.operator() is None
    refused(lambda: laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock()), 401)


def test_start_takes_one_sheet_of_the_picked_type(laser, ledger, clock):
    event = laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    assert event.payload == {"item": "sheet-130", "quantity": 1}
    assert event.operator_id == "Jana"
    assert ledger.held("wip", "PL1") == {"sheet-130": 1}
    assert [m.source_event_id for m in ledger] == [event.id]


def test_start_needs_a_sheet_type(laser, clock):
    refused(lambda: laser.record("laser.start", sheet_id="PL1", at=clock()), 422)


def test_complete_before_start_is_refused(laser, clock):
    refused(lambda: laser.record("laser.complete", sheet_id="PL1", at=clock()), 409)


def test_a_stencil_is_scanned_onto_a_started_sheet(laser, clock):
    refused(lambda: laser.record("laser.scan", sheet_id="PL1", traveller_id="2600001-01", at=clock()), 409)


def test_complete_waits_for_done_when_every_stencil_is_scanned(scanning_laser, clock):
    assert scanning_laser.config["scan_every_stencil"]
    scanning_laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    scanning_laser.record("laser.scan", sheet_id="PL1", traveller_id="2600001-01", at=clock())
    refused(lambda: scanning_laser.record("laser.complete", sheet_id="PL1", at=clock()), 409)
    done = scanning_laser.record("laser.stencils-scanned", sheet_id="PL1", at=clock())
    assert done.payload == {"scanned": 1}
    scanning_laser.record("laser.complete", sheet_id="PL1", at=clock())


def test_complete_straight_after_start(laser, clock):
    assert not laser.config["scan_every_stencil"]
    laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    laser.record("laser.complete", sheet_id="PL1", at=clock())


def test_complete_consumes_the_sheet(laser, ledger, clock):
    done = cut_sheet(laser, clock, "PL1", ["2600001-01"])
    assert done.payload == {"item": "sheet-130", "quantity": 1}
    assert ledger.held("wip", "PL1") == {}
    assert ledger.balances(include_virtual=True)[("sheet-130", "consumed")] == 1


def test_scrapped_sheet_goes_to_scrap_and_can_start_again(laser, ledger, clock):
    laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    laser.record("laser.scrap-sheet", sheet_id="PL1", payload={"reason": "Machine error"}, at=clock())
    assert ledger.balances()[("sheet-130", "scrap")] == 1
    laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    assert ledger.held("wip", "PL1") == {"sheet-130": 1}


def test_void_the_latest_step_and_its_stock(laser, ledger, clock):
    wrong = laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-120"}, at=clock())
    void = laser.void(wrong.id, reason="Wrong sheet type picked", at=clock())
    assert void.voids_id == wrong.id
    assert ledger.held("wip", "PL1") == {}
    assert laser.position(sheet_id="PL1") == "start"
    laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())


def test_only_the_latest_step_can_be_voided(laser, clock):
    start = laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    laser.record("laser.stencils-scanned", sheet_id="PL1", at=clock())
    refused(lambda: laser.void(start.id, reason="mistake", at=clock()), 409)


def test_a_void_cannot_be_voided_or_repeated(laser, clock):
    start = laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    void = laser.void(start.id, reason="mistake", at=clock())
    refused(lambda: laser.void(start.id, reason="again", at=clock()), 409)
    refused(lambda: laser.void(void.id, reason="undo", at=clock()), 409)


def test_restart_says_what_happened_to_the_first_stencil(laser, clock):
    cut_sheet(laser, clock, "PL1", ["2600001-01"])
    refused(lambda: laser.record("laser.restart", traveller_id="2600001-01", at=clock()), 422)
    laser.record("laser.restart", traveller_id="2600001-01", payload={"previous": "scrap"}, at=clock())


def test_restart_waits_for_the_sheet_to_be_complete(scanning_laser, clock):
    scanning_laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    scanning_laser.record("laser.scan", sheet_id="PL1", traveller_id="2600001-01", at=clock())
    refused(
        lambda: scanning_laser.record(
            "laser.restart", traveller_id="2600001-01", payload={"previous": "scrap"}, at=clock()
        ),
        409,
    )


def test_a_traveller_is_cut_from_one_sheet_type(laser, clock):
    laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    laser.record("laser.scan", sheet_id="PL1", traveller_id="2600001-01", at=clock())
    laser.record("laser.scrap", sheet_id="PL1", traveller_id="2600001-01", payload={"reason": "Sheet flex"}, at=clock())
    laser.record("laser.stencils-scanned", sheet_id="PL1", at=clock())
    laser.record("laser.complete", sheet_id="PL1", at=clock())
    laser.record("laser.start", sheet_id="PL2", payload={"item": "sheet-150"}, at=clock())
    err = refused(lambda: laser.record("laser.scan", sheet_id="PL2", traveller_id="2600001-01", at=clock()), 422)
    assert "sheet-130" in err.detail and "sheet-150" in err.detail


def test_a_stencil_is_scrapped_twice_and_restarted_without_a_scan(laser, clock):
    for sheet_id in ("PL1", "PL2"):
        laser.record(
            "laser.scrap", sheet_id=sheet_id, traveller_id="2600001-01", payload={"reason": "Bad cut"}, at=clock()
        )
    laser.record("laser.restart", traveller_id="2600001-01", payload={"previous": "scrap"}, at=clock())


def test_a_scrap_names_the_sheet(laser, clock):
    refused(lambda: laser.record("laser.scrap", traveller_id="2600001-01", at=clock()), 422)


def test_a_problem_is_open_until_the_sheet_starts_again(laser, clock):
    laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    assert laser.open_problem("PL1") is None
    problem = laser.record("laser.problem", sheet_id="PL1", payload={"reason": "Program error"}, at=clock())
    assert laser.open_problem("PL1") == problem
    laser.record("laser.scrap-sheet", sheet_id="PL1", payload={"reason": "Program error"}, at=clock())
    laser.record("laser.start", sheet_id="PL1", payload={"item": "sheet-130"}, at=clock())
    assert laser.open_problem("PL1") is None
