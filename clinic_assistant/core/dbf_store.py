from collections import OrderedDict
import mmap
import re
import threading
import time
from pathlib import Path


def parse_dbf_header(path: Path):
    """Parse DBF header and field definitions (read-only)."""
    with path.open("rb") as f:
        hdr = f.read(32)
        if len(hdr) < 32:
            return 0, 0, 0, {}
        count = int.from_bytes(hdr[4:8], "little")
        start = int.from_bytes(hdr[8:10], "little")
        size = int.from_bytes(hdr[10:12], "little")
        cols = {}
        offset = 1
        while True:
            col = f.read(32)
            if not col or col[:1] == b"\r" or len(col) < 32:
                break
            name = col[:11].split(b"\0")[0].decode("ascii", errors="replace")
            width = col[16]
            cols[name] = (offset, offset + width)
            offset += width
        return count, start, size, cols


def normalize_text(s: str) -> str:
    return re.sub(r"\s", "", s).translate(str.maketrans("０１２３４５６７８９‐－：．", "0123456789--:."))


def clean_id(s: str) -> str:
    s = s.strip()
    return str(int(s)) if s.isascii() and s.isdigit() and 0 < int(s) < 10000000 else ""


class DbfStore:
    """Strictly read-only DBF reader with mmap per-patient scans and mtime-aware caching."""

    def __init__(self, visw_dir: Path, cache_max: int = 32):
        self.visw_dir = Path(visw_dir)
        self.cache_max = cache_max
        self._lock = threading.Lock()
        self._co01m_sig = None
        self._co01m_by_cid = {}
        self._co09d_sig = None
        self._co09d_by_kdrug = {}
        self._scan_cache: OrderedDict[tuple, list[dict]] = OrderedDict()

    def _open_with_retry(self, path: Path):
        try:
            return path.open("rb")
        except PermissionError:
            time.sleep(0.1)
            return path.open("rb")

    def _file_sig(self, path: Path):
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)

    def get_master(self) -> dict[str, dict]:
        """Return CO01M map keyed by normalized cid, reloading only on file change."""
        path = self.visw_dir / "CO01M.DBF"
        sig = self._file_sig(path)
        with self._lock:
            if self._co01m_sig == sig and self._co01m_by_cid:
                return self._co01m_by_cid

        count, start, size, cols = parse_dbf_header(path)
        fields = ["KCSTMR", "MNAME", "MSEX", "MBIRTHDT", "MTELH", "MTELO"]
        idx = {k: cols[k] for k in fields if k in cols}
        master: dict[str, dict] = {}
        with self._open_with_retry(path) as f:
            f.seek(start)
            for _ in range(count):
                rec = f.read(size)
                if len(rec) != size:
                    break
                if rec[:1] != b" ":
                    continue
                row = {
                    k: rec[l:r].decode("cp950", errors="replace").strip(" \x00")
                    for k, (l, r) in idx.items()
                }
                cid = clean_id(row.get("KCSTMR", ""))
                if not cid:
                    continue
                k7 = row["KCSTMR"].strip()
                if k7.isdigit():
                    k7 = k7.zfill(7)
                entry = master.get(cid)
                nm = normalize_text(row.get("MNAME", ""))
                sex = row.get("MSEX", "").strip()
                birth = row.get("MBIRTHDT", "").strip()
                tels = {
                    t for t in (
                        re.sub(r"\D", "", row.get("MTELH", "")),
                        re.sub(r"\D", "", row.get("MTELO", "")),
                    )
                    if t
                }
                if entry is None:
                    master[cid] = {
                        "cid": cid,
                        "k7": k7,
                        "names": {nm} if nm else set(),
                        "sex": {sex} if sex else set(),
                        "birth": {birth} if birth else set(),
                        "tel": tels,
                        "primary_sex": sex,
                        "primary_birth": birth,
                    }
                else:
                    if nm:
                        entry["names"].add(nm)
                    if sex:
                        entry["sex"].add(sex)
                    if birth:
                        entry["birth"].add(birth)
                    entry["tel"].update(tels)

        with self._lock:
            self._co01m_sig = sig
            self._co01m_by_cid = master
        return master

    def get_drug_master(self) -> dict[str, dict]:
        """Return CO09D map keyed by KDRUG, reloading only on file change."""
        path = self.visw_dir / "CO09D.DBF"
        sig = self._file_sig(path)
        with self._lock:
            if self._co09d_sig == sig and self._co09d_by_kdrug:
                return self._co09d_by_kdrug

        count, start, size, cols = parse_dbf_header(path)
        fields = ["KDRUG", "DNO", "DDESC", "DDESC2", "DATC"]
        idx = {k: cols[k] for k in fields if k in cols}
        drugs: dict[str, dict] = {}
        with self._open_with_retry(path) as f:
            f.seek(start)
            for _ in range(count):
                rec = f.read(size)
                if len(rec) != size:
                    break
                if rec[:1] != b" ":
                    continue
                row = {
                    k: rec[l:r].decode("cp950", errors="replace").strip(" \x00")
                    for k, (l, r) in idx.items()
                }
                kd = row.get("KDRUG", "").strip()
                if not kd:
                    continue
                desc1 = row.get("DDESC", "")
                desc2 = row.get("DDESC2", "")
                drugs[kd] = {
                    "kdrug": kd,
                    "dno": row.get("DNO", ""),
                    "desc1": desc1,
                    "desc2": desc2,
                    "datc": row.get("DATC", ""),
                    "display_name": desc1 or desc2 or kd,
                }

        with self._lock:
            self._co09d_sig = sig
            self._co09d_by_kdrug = drugs
        return drugs

    def scan_by_kcstmr(self, filename: str, k7: str, field_names: list[str]) -> list[dict[str, str]]:
        """Fast read-only scan of all active records matching k7 using mmap.find."""
        k_clean = (k7 or "").strip()
        if not k_clean or not k_clean.isdigit():
            return []
        k_padded = k_clean.zfill(7)

        path = self.visw_dir / filename
        if not path.exists():
            return []
        sig = self._file_sig(path)
        cache_key = (filename, k_padded, tuple(field_names), sig)
        with self._lock:
            cached = self._scan_cache.get(cache_key)
            if cached is not None:
                self._scan_cache.move_to_end(cache_key)
                return cached

        count, start, size, cols = parse_dbf_header(path)
        if count <= 0 or size <= 0 or "KCSTMR" not in cols:
            return []

        k_start, k_end = cols["KCSTMR"]
        k_len = k_end - k_start
        selected = [(name, cols[name]) for name in field_names if name in cols]
        rows: list[dict[str, str]] = []

        with self._open_with_retry(path) as f:
            file_len = path.stat().st_size
            if file_len <= start:
                return []
            mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                if k_start == 1 and k_len == 7:
                    needle = b" " + k_padded.encode("ascii")
                    pos = start
                    while True:
                        idx = mm.find(needle, pos)
                        if idx == -1 or idx + size > file_len:
                            break
                        if (idx - start) % size == 0:
                            rec = mm[idx : idx + size]
                            rows.append({
                                name: rec[l:r].decode("cp950", errors="replace").strip(" \x00")
                                for name, (l, r) in selected
                            })
                            pos = idx + size
                        else:
                            pos = idx + 1
                else:
                    target_b = k_padded.encode("ascii")
                    for i in range(count):
                        off = start + i * size
                        if off + size > file_len:
                            break
                        if mm[off : off + 1] != b" ":
                            continue
                        if mm[off + k_start : off + k_end].strip() == target_b:
                            rec = mm[off : off + size]
                            rows.append({
                                name: rec[l:r].decode("cp950", errors="replace").strip(" \x00")
                                for name, (l, r) in selected
                            })
            finally:
                mm.close()

        with self._lock:
            self._scan_cache[cache_key] = rows
            self._scan_cache.move_to_end(cache_key)
            while len(self._scan_cache) > self.cache_max:
                self._scan_cache.popitem(last=False)
        return rows
