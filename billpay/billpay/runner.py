import datetime as dt
import logging
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from .billers import Fetched, NeedsLogin, NotConfigured, PortalBiller
from .extract import extract
from .store import save_pdf

log = logging.getLogger("billpay")
CHANGE_LIMIT = Decimal("0.40")  # flag a bill that moved more than 40% vs last month


@dataclass
class Result:
    key: str
    payee: str
    status: str  # OK | REVIEW | NEEDS ATTENTION | SKIPPED
    detail: str = ""


def review_flags(ex, prev: Decimal | None, today: dt.date) -> list[str]:
    flags = []
    if ex.amount_due is None:
        flags.append("no amount found")
    if ex.due_date is None:
        flags.append("no due date found")
    elif dt.date.fromisoformat(ex.due_date) < today:
        flags.append("due date already passed")
    if ex.confidence != "high":
        flags.append(f"{ex.confidence} confidence")
    if prev and ex.amount_due is not None and prev > 0 and abs(ex.amount_due - prev) / prev > CHANGE_LIMIT:
        flags.append(f"differs from last bill (${prev})")
    if ex.notes:
        flags.append(ex.notes)
    return flags


def process(cfg: dict, fetched: Fetched, month: str, ctx, today: dt.date | None = None) -> Result:
    """Extract -> file the PDF -> write the sheet row. ctx has .settings .sheet .client."""
    today = today or dt.date.today()
    key, payee = cfg["key"], cfg["payee"]
    ex = extract(ctx.client, ctx.settings.model, payee, pdf=fetched.pdf, text=fetched.text)
    saved = save_pdf(fetched.pdf, key, month, ctx.settings.bills_dir) if fetched.pdf else None
    flags = review_flags(ex, ctx.sheet.previous_amount(payee, month), today)
    status = "REVIEW" if flags else "OK"
    ctx.sheet.upsert({
        "Payee": payee, "Amount Due": ex.amount_due, "Date Due": ex.due_date, "Month": month,
        "Minimum Due": ex.minimum_due, "Status": status, "Confidence": ex.confidence,
        "Notes": "; ".join(flags), "File": str(saved.relative_to(ctx.settings.bills_dir)) if saved else "",
    })
    return Result(key, payee, status, f"${ex.amount_due} due {ex.due_date}" + (f" ({'; '.join(flags)})" if flags else ""))


def _failure(cfg, month, ctx, status, why) -> Result:
    """Record a visible placeholder row, but never clobber a good row for the same month."""
    existing = ctx.sheet.get(month, cfg["payee"])
    if not (existing and existing["Amount Due"]):
        ctx.sheet.upsert({"Payee": cfg["payee"], "Month": month, "Status": status, "Notes": why})
    return Result(cfg["key"], cfg["payee"], status, why)


def run_portals(billers: dict, month: str, ctx, only=None, force=False, headless=True, session=None) -> list[Result]:
    from .browser import session as default_session

    session = session or default_session
    results = []
    for key, cfg in billers.items():
        if only and key not in only:
            continue
        if cfg["mode"] != "portal":
            results.append(Result(key, cfg["payee"], "SKIPPED", f"inbox biller: drop PDF in {ctx.settings.bills_dir}/inbox"))
            continue
        if cfg.get("months") and int(month[5:]) not in cfg["months"] and not force:
            results.append(Result(key, cfg["payee"], "SKIPPED", "not a billing month"))
            continue
        biller = PortalBiller(cfg)
        try:
            biller.check_configured()
            with session(key, ctx.settings.state_dir, headless=headless) as page:
                fetched = biller.fetch(page)
            results.append(process(cfg, fetched, month, ctx))
        except NotConfigured as e:
            results.append(Result(key, cfg["payee"], "SKIPPED", str(e)))
        except NeedsLogin as e:
            results.append(_failure(cfg, month, ctx, "NEEDS ATTENTION", f"login needed: {e}"))
        except Exception as e:  # one broken site must not stop the others
            log.exception("%s failed", key)
            results.append(_failure(cfg, month, ctx, "NEEDS ATTENTION", f"{type(e).__name__}: {e}"[:300]))
    return results


def run_inbox(billers: dict, month: str, ctx) -> list[Result]:
    """Files named '<key>-anything.pdf' in <bills_dir>/inbox are processed, filed, then removed from the inbox."""
    inbox = Path(ctx.settings.bills_dir) / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    results = []
    for f in sorted(inbox.glob("*.pdf")):
        key = next((k for k in sorted(billers, key=len, reverse=True) if f.name.lower().startswith(k.lower())), None)
        if not key:
            results.append(Result(f.name, "?", "NEEDS ATTENTION", f"filename must start with one of: {', '.join(billers)}"))
            continue
        try:
            results.append(process(billers[key], Fetched(pdf=f), month, ctx))
            f.unlink()
        except Exception as e:
            log.exception("inbox %s failed", f)
            results.append(Result(key, billers[key]["payee"], "NEEDS ATTENTION", f"{type(e).__name__}: {e}"[:300]))
    return results


def summary(results: list[Result], month: str) -> str:
    lines = [f"Bills for {month}:"] + [f"[{r.status}] {r.payee}: {r.detail}" for r in results]
    return "\n".join(lines)
