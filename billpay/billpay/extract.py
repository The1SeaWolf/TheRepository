"""Read amount due / due date from a bill (PDF or page text) with Claude."""
import base64
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

TOOL = {
    "name": "record_bill",
    "description": "Record the payment details found on the bill.",
    "input_schema": {
        "type": "object",
        "properties": {
            "amount_due": {"type": ["number", "null"],
                           "description": "Total to pay by the due date. Cards: the statement/new balance. "
                                          "Utilities: total amount due including any past-due balance."},
            "minimum_due": {"type": ["number", "null"], "description": "Minimum payment (cards), else null."},
            "due_date": {"type": ["string", "null"], "description": "YYYY-MM-DD, or null if not shown."},
            "statement_date": {"type": ["string", "null"], "description": "YYYY-MM-DD, or null."},
            "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
            "notes": {"type": "string",
                      "description": "Anything unusual: past-due balance, autopay notice, credit balance, "
                                     "several amounts that could be 'due', illegible text. Empty if none."},
        },
        "required": ["amount_due", "due_date", "confidence", "notes"],
    },
}

PROMPT = (
    "This is a bill/statement from {payee}. Call record_bill with the payment details. "
    "Never guess: use null when a value is not clearly shown, and lower the confidence if there is any "
    "ambiguity about which number is the amount due. Dates must be YYYY-MM-DD."
)


@dataclass
class Extracted:
    amount_due: Decimal | None
    due_date: str | None
    minimum_due: Decimal | None
    statement_date: str | None
    confidence: str
    notes: str


def _money(v) -> Decimal | None:
    if v is None:
        return None
    try:
        return Decimal(str(v)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _date(v) -> str | None:
    try:
        return dt.date.fromisoformat(v).isoformat() if v else None
    except (ValueError, TypeError):
        return None


def parse(d: dict) -> Extracted:
    conf = d.get("confidence") if d.get("confidence") in ("high", "medium", "low") else "low"
    return Extracted(_money(d.get("amount_due")), _date(d.get("due_date")), _money(d.get("minimum_due")),
                     _date(d.get("statement_date")), conf, (d.get("notes") or "").strip())


def extract(client, model: str, payee: str, pdf: Path | None = None, text: str | None = None) -> Extracted:
    content = []
    if pdf:
        data = base64.standard_b64encode(Path(pdf).read_bytes()).decode()
        content.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": data}})
    if text:
        content.append({"type": "text", "text": "Text copied from the biller's page:\n" + text[:20000]})
    if not content:
        raise ValueError("nothing to extract from")
    content.append({"type": "text", "text": PROMPT.format(payee=payee)})
    resp = client.messages.create(
        model=model, max_tokens=1024, tools=[TOOL], tool_choice={"type": "tool", "name": "record_bill"},
        messages=[{"role": "user", "content": content}],
    )
    block = next(b for b in resp.content if b.type == "tool_use")
    return parse(block.input)
