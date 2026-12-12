import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
UI_DIR = BASE_DIR / "ui"

TARGET_WHT_EXE = os.path.normcase(r"C:\VVIS\T520\BIN\WHT.EXE")
VISDIR_FILE = Path(r"C:\VVIS\VISDIR")
DEFAULT_VISW_DIR = Path(r"D:\visw")

POLL_INTERVAL_SEC = 1.0
CONTINUING_RX_DAYS = 180
CKD_PERSIST_DAYS = 90


def resolve_visw_dir() -> Path:
    """Resolve the clinic visw directory from C:\\VVIS\\VISDIR with safe fallback."""
    try:
        if VISDIR_FILE.exists():
            raw = VISDIR_FILE.read_text(encoding="cp950", errors="replace").strip()
            if raw:
                candidate = Path(raw)
                if candidate.is_dir():
                    return candidate
    except OSError:
        pass
    return DEFAULT_VISW_DIR
