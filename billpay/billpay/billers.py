"""Config-driven portal biller: log in (if needed), walk to the bill, download the PDF or scrape text."""
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


class NeedsLogin(Exception):
    """Session expired / MFA required: run `python -m billpay login <key>`."""


class NotConfigured(Exception):
    pass


@dataclass
class Fetched:
    pdf: Path | None = None
    text: str | None = None


class PortalBiller:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.key = cfg["key"]

    def _logged_in(self, page) -> bool:
        try:
            page.locator(self.cfg["logged_in"]).first.wait_for(timeout=15000)
            return True
        except Exception:
            return False

    def _auto_login(self, page) -> None:
        c, k = self.cfg.get("login") or {}, self.key.upper()
        user, pw = os.environ.get(f"{k}_USER"), os.environ.get(f"{k}_PASS")
        if not (self.cfg.get("auto_login") and user and pw and all(c.get(f) for f in ("user", "password", "submit"))):
            raise NeedsLogin("saved session expired; run `python -m billpay login " + self.key + "`")
        page.fill(c["user"], user)
        page.fill(c["password"], pw)
        page.click(c["submit"])
        if not self._logged_in(page):
            raise NeedsLogin("auto-login did not reach the account page (MFA prompt or changed login form?)")

    def check_configured(self) -> None:
        c = self.cfg
        if not c.get("logged_in") or not (c.get("download") or c.get("scrape")):
            raise NotConfigured("selectors not filled in yet in billers.yaml")

    def fetch(self, page) -> Fetched:
        self.check_configured()
        c = self.cfg
        page.goto(c["start_url"])
        if not self._logged_in(page):
            self._auto_login(page)
        for step in c.get("steps") or []:
            ((action, arg),) = step.items()
            if action == "goto":
                page.goto(arg)
            elif action == "click":
                page.click(arg)
            elif action == "wait":
                page.locator(arg).first.wait_for()
            elif action == "fill":
                page.fill(arg["selector"], arg["value"])
            else:
                raise ValueError(f"unknown step {action!r}")
        if c.get("download"):
            with page.expect_download(timeout=60000) as dl:
                page.click(c["download"])
            path = Path(tempfile.mkdtemp()) / (dl.value.suggested_filename or f"{self.key}.pdf")
            dl.value.save_as(path)
            return Fetched(pdf=path)
        return Fetched(text=page.inner_text(c["scrape"]))
