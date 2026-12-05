import datetime as dt
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from billpay import extract as ex_mod
from billpay.billers import Fetched, NeedsLogin
from billpay.config import Settings, load_billers
from billpay.runner import review_flags, run_inbox, run_portals
from billpay.sheet import HEADERS, Sheet
from billpay.store import save_pdf


class FakeWS:
    def __init__(self, rows=None):
        self.rows = rows or []

    def get_all_values(self):
        # like real Sheets: a leading ' only marks text and is not returned; numbers come back as strings
        return [[str(c).lstrip("'") if isinstance(c, str) else ("" if c is None else str(c)) for c in r] for r in self.rows]

    def update(self, range_name, values, value_input_option=None):
        n = int("".join(c for c in range_name if c.isdigit()))
        while len(self.rows) < n:
            self.rows.append([])
        self.rows[n - 1] = list(values[0])

    def append_row(self, row, value_input_option=None):
        self.rows.append(list(row))


def make_ctx(tmp_path, amount="100.00", due="2099-01-01", conf="high", notes="", rows=None):
    s = Settings(tmp_path / "bills", tmp_path / "state", "x", "Bills", Path("g.json"), "m", "", 1, Path("b.yaml"))
    tool = SimpleNamespace(type="tool_use", input={"amount_due": float(amount), "due_date": due, "confidence": conf, "notes": notes})
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: SimpleNamespace(content=[tool])))
    return SimpleNamespace(settings=s, sheet=Sheet(FakeWS(rows)), client=client)


BILLERS = {
    "dte": {"key": "dte", "payee": "DTE Energy", "mode": "portal"},
    "township_water": {"key": "township_water", "payee": "Township Water", "mode": "inbox", "months": [1]},
    "township": {"key": "township", "payee": "Township", "mode": "inbox"},
}


def pdf(tmp_path, name="a.pdf", data=b"%PDF-1"):
    p = tmp_path / name
    p.write_bytes(data)
    return p


def test_parse_is_defensive():
    e = ex_mod.parse({"amount_due": "12.5", "due_date": "13/45/2026", "confidence": "sure", "notes": " hi "})
    assert (e.amount_due, e.due_date, e.confidence, e.notes) == (Decimal("12.50"), None, "low", "hi")


def test_sheet_creates_headers_and_upserts_preserving_paid(tmp_path):
    ctx = make_ctx(tmp_path)
    ws = ctx.sheet.ws
    assert ws.rows[0] == HEADERS
    rec = {"Payee": "DTE Energy", "Amount Due": Decimal("10.00"), "Date Due": "2026-12-20", "Month": "2026-12", "Status": "OK"}
    ctx.sheet.upsert(rec)
    ws.rows[1][HEADERS.index("Paid")] = "TRUE"  # user ticks it
    ctx.sheet.upsert({**rec, "Amount Due": Decimal("12.34")})
    assert len(ws.rows) == 2
    assert ws.rows[1][1] == 12.34 and ws.get_all_values()[1][3] == "2026-12" and ws.rows[1][-1] == "TRUE"


def test_sheet_rejects_foreign_tab():
    with pytest.raises(ValueError):
        Sheet(FakeWS([["Payee", "Amount Due", "Date Due"]]))


def test_previous_amount(tmp_path):
    ctx = make_ctx(tmp_path)
    for m, a in [("2026-10", "50"), ("2026-11", "$1,000.00")]:
        ctx.sheet.ws.rows.append(["DTE Energy", a, "", m] + [""] * 6)
    assert ctx.sheet.previous_amount("DTE Energy", "2026-12") == Decimal("1000.00")


def test_flags():
    e = ex_mod.Extracted(Decimal("200"), "2020-01-01", None, None, "medium", "past due balance")
    f = review_flags(e, Decimal("100"), dt.date(2026, 12, 1))
    assert any("passed" in x for x in f) and any("medium" in x for x in f) and any("last bill" in x for x in f)
    ok = ex_mod.Extracted(Decimal("105"), "2026-12-20", None, None, "high", "")
    assert review_flags(ok, Decimal("100"), dt.date(2026, 12, 1)) == []


def test_inbox_flow_files_and_writes(tmp_path):
    ctx = make_ctx(tmp_path)
    inbox = ctx.settings.bills_dir / "inbox"
    inbox.mkdir(parents=True)
    (inbox / "township_water-oct.pdf").write_bytes(b"%PDF-water")
    (inbox / "mystery.pdf").write_bytes(b"%PDF-x")
    res = {r.key: r for r in run_inbox(BILLERS, "2026-12", ctx)}
    assert res["township_water"].status == "OK"  # longest-prefix match beat "township"
    assert res["mystery.pdf"].status == "NEEDS ATTENTION"
    assert (ctx.settings.bills_dir / "2026/2026-12/township_water_2026-12.pdf").exists()
    assert not (inbox / "township_water-oct.pdf").exists() and (inbox / "mystery.pdf").exists()
    assert ctx.sheet.get("2026-12", "Township Water")["Status"] == "OK"


def test_store_never_overwrites_different_file(tmp_path):
    a, b = pdf(tmp_path, "a.pdf", b"1"), pdf(tmp_path, "b.pdf", b"2")
    p1 = save_pdf(a, "k", "2026-12", tmp_path / "out")
    assert save_pdf(a, "k", "2026-12", tmp_path / "out") == p1
    assert save_pdf(b, "k", "2026-12", tmp_path / "out").name == "k_2026-12_v2.pdf"


def test_portal_failure_isolated_and_months_filter(tmp_path, monkeypatch):
    ctx = make_ctx(tmp_path)
    billers = {
        "dte": {**BILLERS["dte"], "logged_in": "x", "download": "y", "start_url": "u"},
        "water": {"key": "water", "payee": "W", "mode": "portal", "months": [1], "logged_in": "x", "download": "y"},
        "citi": {"key": "citi", "payee": "Citi", "mode": "portal"},
    }

    class Boom:
        def __enter__(self): raise NeedsLogin("expired")
        def __exit__(self, *a): return False

    res = {r.key: r for r in run_portals(billers, "2026-12", ctx, session=lambda *a, **k: Boom())}
    assert res["dte"].status == "NEEDS ATTENTION"
    assert res["water"].status == "SKIPPED" and "billing month" in res["water"].detail
    assert res["citi"].status == "SKIPPED" and "not filled" in res["citi"].detail
    assert ctx.sheet.get("2026-12", "DTE Energy")["Status"] == "NEEDS ATTENTION"


def test_failure_does_not_clobber_good_row(tmp_path):
    ctx = make_ctx(tmp_path)
    from billpay.runner import _failure, process
    process(BILLERS["dte"], Fetched(pdf=pdf(tmp_path)), "2026-12", ctx)
    _failure(BILLERS["dte"], "2026-12", ctx, "NEEDS ATTENTION", "boom")
    assert ctx.sheet.get("2026-12", "DTE Energy")["Status"] == "OK"


def test_shipped_billers_yaml_loads():
    b = load_billers(Path(__file__).parents[1] / "billers.yaml")
    assert {"consumers", "dte", "citi", "chase", "amex", "township_water", "township_tax"} <= set(b)
