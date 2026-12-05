import argparse
import datetime as dt
import logging
import time
from types import SimpleNamespace

from .config import Settings, load_billers
from .runner import run_inbox, run_portals, summary


def _ctx(settings: Settings):
    import anthropic

    from .sheet import open_sheet

    return SimpleNamespace(settings=settings, sheet=open_sheet(settings), client=anthropic.Anthropic())


def _notify(settings: Settings, text: str) -> None:
    print(text)
    if settings.ntfy_url:
        import httpx

        httpx.post(settings.ntfy_url, content=text.encode(), headers={"Title": "Monthly bills"}, timeout=15)


def collect(settings: Settings, billers, month: str, only=None, force=False) -> str:
    ctx = _ctx(settings)
    results = run_inbox(billers, month, ctx) + run_portals(billers, month, ctx, only=only, force=force)
    text = summary(results, month)
    _notify(settings, text)
    return text


def serve(settings: Settings, billers) -> None:
    """Tiny scheduler: once a month, on RUN_DAY, collect everything. Review the Sheet afterwards."""
    marker_dir = settings.state_dir
    marker_dir.mkdir(parents=True, exist_ok=True)
    while True:
        today = dt.date.today()
        month = today.strftime("%Y-%m")
        marker = marker_dir / f"ran-{month}"
        if today.day >= settings.run_day and not marker.exists():
            try:
                collect(settings, billers, month)
            finally:
                marker.touch()
        time.sleep(3600)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="billpay")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="collect all bills now (portals + inbox)")
    r.add_argument("--only", nargs="*", help="biller keys")
    r.add_argument("--month", default=dt.date.today().strftime("%Y-%m"))
    r.add_argument("--force", action="store_true", help="ignore the 'months' filter")
    sub.add_parser("inbox", help="process only PDFs dropped in <BILLS_DIR>/inbox")
    sub.add_parser("serve", help="monthly scheduler loop (container default)")
    lg = sub.add_parser("login", help="open a visible browser, log in (incl. MFA), save the session")
    lg.add_argument("key")
    sub.add_parser("check", help="verify config, Google Sheet access and Claude key")
    a = p.parse_args()

    settings = Settings.from_env()
    billers = load_billers(settings.billers_file)
    month = getattr(a, "month", dt.date.today().strftime("%Y-%m"))

    if a.cmd == "run":
        collect(settings, billers, a.month, only=a.only, force=a.force)
    elif a.cmd == "inbox":
        print(summary(run_inbox(billers, month, _ctx(settings)), month))
    elif a.cmd == "serve":
        serve(settings, billers)
    elif a.cmd == "login":
        from .browser import session

        with session(a.key, settings.state_dir, headless=False) as page:
            page.goto(billers[a.key]["start_url"])
            input(f"Log in to {billers[a.key]['payee']} (including MFA), then press Enter here to save the session... ")
        print(f"Saved {settings.state_dir}/{a.key}.json. Copy it to the server's state folder if you ran this on another machine.")
    elif a.cmd == "check":
        ctx = _ctx(settings)
        print(f"OK: sheet tab '{settings.sheet_tab}' reachable, {len(billers)} billers configured.")
