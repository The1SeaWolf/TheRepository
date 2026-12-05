"""Google Sheet ledger. One row per (Month, Payee). Columns the app never touches (e.g. Paid) are preserved."""
from decimal import Decimal, InvalidOperation

# App-owned columns. The sheet may contain extra columns (like "Paid"); they are left alone.
HEADERS = ["Payee", "Amount Due", "Date Due", "Month", "Minimum Due", "Status", "Confidence", "Notes", "File", "Paid"]
APP_COLUMNS = HEADERS[:-1]


def _num(s: str) -> Decimal | None:
    try:
        return Decimal(s.replace("$", "").replace(",", "").strip())
    except InvalidOperation:
        return None


class Sheet:
    def __init__(self, ws):
        self.ws = ws
        vals = ws.get_all_values()
        if not vals or not any(vals[0]):
            ws.update(range_name="A1", values=[HEADERS])
            self.headers = list(HEADERS)
        else:
            self.headers = vals[0]
            missing = [h for h in APP_COLUMNS if h not in self.headers]
            if missing:
                raise ValueError(f"Sheet tab is missing columns {missing}. Use a new empty tab so headers can be created.")

    def _rows(self):
        for i, row in enumerate(self.ws.get_all_values()[1:], start=2):
            row = row + [""] * (len(self.headers) - len(row))
            yield i, dict(zip(self.headers, row))

    def get(self, month: str, payee: str) -> dict | None:
        for _, r in self._rows():
            if r["Month"] == month and r["Payee"] == payee:
                return r
        return None

    def previous_amount(self, payee: str, month: str) -> Decimal | None:
        prev = [r for _, r in self._rows() if r["Payee"] == payee and r["Month"] < month and _num(r["Amount Due"]) is not None]
        return _num(max(prev, key=lambda r: r["Month"])["Amount Due"]) if prev else None

    def upsert(self, rec: dict) -> None:
        """rec keys are APP_COLUMNS; Month and Payee identify the row."""
        out = {k: ("" if rec.get(k) is None else rec[k]) for k in APP_COLUMNS}
        out["Month"] = "'" + out["Month"]  # keep "2026-12" as text, not a date
        for i, r in self._rows():
            if r["Month"] == rec["Month"] and r["Payee"] == rec["Payee"]:
                row = [r[h] for h in self.headers]
                for k, v in out.items():
                    row[self.headers.index(k)] = float(v) if k in ("Amount Due", "Minimum Due") and v != "" else v
                self.ws.update(range_name=f"A{i}", values=[row], value_input_option="USER_ENTERED")
                return
        row = [""] * len(self.headers)
        for k, v in out.items():
            row[self.headers.index(k)] = float(v) if k in ("Amount Due", "Minimum Due") and v != "" else v
        self.ws.append_row(row, value_input_option="USER_ENTERED")


def open_sheet(settings) -> Sheet:
    import gspread

    gc = gspread.service_account(filename=str(settings.google_credentials))
    sh = gc.open_by_key(settings.sheet_id)
    try:
        ws = sh.worksheet(settings.sheet_tab)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(settings.sheet_tab, rows=200, cols=len(HEADERS))
    return Sheet(ws)
