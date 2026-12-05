import os
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass
class Settings:
    bills_dir: Path
    state_dir: Path
    sheet_id: str
    sheet_tab: str
    google_credentials: Path
    model: str
    ntfy_url: str
    run_day: int
    billers_file: Path

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ.get
        return cls(
            bills_dir=Path(e("BILLS_DIR", "./bills")),
            state_dir=Path(e("STATE_DIR", "./state")),
            sheet_id=e("SHEET_ID", ""),
            sheet_tab=e("SHEET_TAB", "Bills"),
            google_credentials=Path(e("GOOGLE_CREDENTIALS", "/secrets/google.json")),
            model=e("CLAUDE_MODEL", "claude-sonnet-5-5"),
            ntfy_url=e("NTFY_URL", ""),
            run_day=int(e("RUN_DAY", "1")),
            billers_file=Path(e("BILLERS_FILE", "billers.yaml")),
        )


def load_billers(path: Path) -> dict[str, dict]:
    data = yaml.safe_load(Path(path).read_text())["billers"]
    for key, cfg in data.items():
        cfg.setdefault("mode", "portal")
        cfg["key"] = key
    return data
