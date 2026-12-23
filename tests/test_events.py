from shopfloor.events import VOID, EventLog, live


def test_append_assigns_increasing_ids(log, clock):
    a = log.append(created_at=clock(), station_id="laser", event_status="laser.start", sheet_id="PL1")
    b = log.append(created_at=clock(), station_id="laser", event_status="laser.complete", sheet_id="PL1")
    assert (a.id, b.id) == (1, 2)
    assert [e.id for e in log] == [1, 2]


def test_log_reloads_from_its_file(log, clock):
    log.append(
        created_at=clock(),
        station_id="laser",
        event_status="laser.scan",
        traveller_id="2600001-01",
        sheet_id="PL1",
        operator_id="Jana",
        payload={"note": "á"},
    )
    again = EventLog(log.path)
    assert list(again) == list(log)


def test_live_leaves_out_voids_and_what_they_void(log, clock):
    kept = log.append(created_at=clock(), station_id="laser", event_status="laser.start", sheet_id="PL1")
    wrong = log.append(created_at=clock(), station_id="laser", event_status="laser.start", sheet_id="PL2")
    log.append(created_at=clock(), station_id="laser", event_status=VOID, sheet_id="PL2", voids_id=wrong.id)
    assert live(log) == [kept]


def test_two_writers_never_give_the_same_id(tmp_path, clock):
    first, second = EventLog(tmp_path / "events.jsonl"), EventLog(tmp_path / "events.jsonl")
    for log in (first, second, first):
        log.append(created_at=clock(), station_id="laser", event_status="laser.problem")
    assert [e.id for e in EventLog(tmp_path / "events.jsonl")] == [1, 2, 3]
