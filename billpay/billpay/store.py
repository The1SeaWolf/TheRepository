import shutil
from pathlib import Path


def save_pdf(src: Path, key: str, month: str, bills_dir: Path) -> Path:
    """Copy a bill into <bills_dir>/<YYYY>/<YYYY-MM>/<key>_<YYYY-MM>.pdf (never overwrites a different file)."""
    dest_dir = Path(bills_dir) / month[:4] / month
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{key}_{month}.pdf"
    n = 1
    while dest.exists():
        if dest.read_bytes() == Path(src).read_bytes():
            return dest
        n += 1
        dest = dest_dir / f"{key}_{month}_v{n}.pdf"
    shutil.copyfile(src, dest)
    return dest
