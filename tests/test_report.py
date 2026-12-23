import json

from conftest import cut_sheet
from shopfloor import report
from shopfloor.orders import load_order_lines

ORDERS = """order,line,traveller,customer,foil_um,due,released,sheet
2600001,01,2600001-01,Test Customer,130,2026-11-04,2026-11-02T06:00:00+01:00,PL1
"""


def write_orders(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(ORDERS, encoding="utf-8")
    return path


def test_a_packed_order_is_finished(laser, packing, log, clock, tmp_path):
    cut_sheet(laser, clock, "PL1", ["2600001-01"])
    packing.record("packing.pack", traveller_id="2600001-01", at=clock(300))
    rows = report.build(log, load_order_lines(write_orders(tmp_path)))
    assert len(rows) == 1
    row = rows[0]
    assert (row["order"], row["customer"], row["due"], row["status"]) == (
        "2600001",
        "Test Customer",
        "2026-11-04",
        "finished",
    )
    assert [(s["traveller"], s["sheet"], s["state"]) for s in row["stencils"]] == [("2600001-01", "PL1", "packed")]


def test_render_shows_one_line_per_order(laser, log, clock, tmp_path):
    cut_sheet(laser, clock, "PL1", ["2600001-01"])
    text = report.render(report.build(log, load_order_lines(write_orders(tmp_path))))
    assert "2600001" in text and "ready for packing" in text and "-01 cut" in text
    assert text.splitlines()[-1] == "1 orders. 1 ready for packing."


def test_main_prints_json_for_a_data_folder(laser, log, clock, tmp_path, capsys):
    cut_sheet(laser, clock, "PL1", ["2600001-01"])
    write_orders(tmp_path)
    assert report.main(["--data", str(tmp_path), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["orders"][0]["status"] == "ready for packing"
