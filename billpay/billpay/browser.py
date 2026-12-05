"""Playwright sessions with cookies saved per biller (so MFA "remember this device" survives between runs)."""
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def session(key: str, state_dir: Path, headless: bool = True):
    from playwright.sync_api import sync_playwright

    state = Path(state_dir) / f"{key}.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        ctx = browser.new_context(storage_state=str(state) if state.exists() else None,
                                  accept_downloads=True, viewport={"width": 1366, "height": 900})
        page = ctx.new_page()
        page.set_default_timeout(30000)
        try:
            yield page
        finally:
            ctx.storage_state(path=str(state))
            state.chmod(0o600)
            browser.close()
