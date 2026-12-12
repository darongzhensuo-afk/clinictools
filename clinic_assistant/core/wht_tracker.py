import asyncio
import ctypes
import hashlib
import os
import re
from ctypes import wintypes

import win32gui
import win32process
import win32ui
from PIL import Image, ImageGrab
from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import (
    BitmapAlphaMode,
    BitmapPixelFormat,
    SoftwareBitmap,
)
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import Buffer

from core.config import TARGET_WHT_EXE
from core.dbf_store import DbfStore, clean_id, normalize_text

UI_ANCHORS = (
    "拷貝", "存檔", "組入", "組合", "變更",
    "中斷", "影像", "門診", "健保", "自費",
)

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL


def ensure_dpi_aware():
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(-4)
    except Exception:
        pass


def get_process_path(pid: int) -> str | None:
    proc = _kernel32.OpenProcess(0x1000, False, pid)
    if not proc:
        return None
    try:
        buf = ctypes.create_unicode_buffer(4096)
        n = wintypes.DWORD(len(buf))
        if _kernel32.QueryFullProcessImageNameW(proc, 0, buf, ctypes.byref(n)):
            return buf.value
        return None
    finally:
        _kernel32.CloseHandle(proc)


def classify_wht_window(title: str) -> str:
    if "版本日期:" in title:
        return "shell"
    if "年齡:" in title and "生日:" in title:
        return "chart"
    return "other"


def get_wht_windows() -> list[dict]:
    windows = []

    def inspect(hw, _):
        if not win32gui.IsWindowVisible(hw) or win32gui.IsIconic(hw):
            return
        if not win32gui.GetClassName(hw).upper().startswith("WHT"):
            return
        _, pid = win32process.GetWindowThreadProcessId(hw)
        exe_path = get_process_path(pid)
        if not exe_path or os.path.normcase(exe_path) != TARGET_WHT_EXE:
            return
        l, t, r, b = win32gui.GetWindowRect(hw)
        w, h = r - l, b - t
        if w <= 0 or h <= 0:
            return
        windows.append({
            "hwnd": hw,
            "title": win32gui.GetWindowText(hw),
            "kind": classify_wht_window(win32gui.GetWindowText(hw)),
            "rect_size": (w, h),
        })

    win32gui.EnumWindows(inspect, None)
    return windows


def grab_printwindow(hw: int) -> Image.Image | None:
    l, t, r, b = win32gui.GetWindowRect(hw)
    w, h = r - l, b - t
    if w <= 0 or h <= 0:
        return None
    hdc = win32gui.GetWindowDC(hw)
    mfc = win32ui.CreateDCFromHandle(hdc)
    save = mfc.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    try:
        bmp.CreateCompatibleBitmap(mfc, w, h)
        save.SelectObject(bmp)
        ok = ctypes.windll.user32.PrintWindow(hw, save.GetSafeHdc(), 2)
        if not ok:
            return None
        info = bmp.GetInfo()
        bits = bmp.GetBitmapBits(True)
        return Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]), bits, "raw", "BGRX", 0, 1)
    finally:
        win32gui.DeleteObject(bmp.GetHandle())
        save.DeleteDC()
        mfc.DeleteDC()
        win32gui.ReleaseDC(hw, hdc)


def capture_window(hw: int):
    try:
        img = ImageGrab.grab(window=hw).convert("RGB")
        if img and img.size[0] > 0 and img.size[1] > 0:
            return img, "ImageGrab"
    except Exception:
        pass
    img = grab_printwindow(hw)
    if img and img.size[0] > 0 and img.size[1] > 0:
        return img, "PrintWindow"
    return None, None


def parse_title_fields(title: str) -> dict:
    prefix = title.split("年齡:", 1)[0] if "年齡:" in title else title[:24]
    m_sex = re.search(r"([男女])\s*$", prefix) or re.search(r"([男女])", prefix)
    gender_label = m_sex.group(1) if m_sex else ""
    sex_codes = {"男": {"1"}, "女": {"0", "2"}}.get(gender_label, set())
    m_birth = re.search(r"生日:(\d{6,7})", title)
    birth = m_birth.group(1) if m_birth else ""
    m_tel = re.search(r"電話:([\d\-]+)", title)
    tel = re.sub(r"\D", "", m_tel.group(1)) if m_tel else ""
    return {
        "gender_label": gender_label,
        "sex_codes": sex_codes,
        "birth": birth,
        "tel": tel,
    }


_OCR_DIGIT_TRANS = str.maketrans("OoDQIl|i", "00001111")


def _rect_xy(rect) -> tuple[float, float]:
    if isinstance(rect, tuple):
        return float(rect[0]), float(rect[1])
    return float(rect.x), float(rect.y)


def _extract_candidate_ids(
    lines: list[tuple[str, list]],
    full_w: int,
    full_h: int,
    y_offset: float = 0.0,
    scale: float = 2.0,
) -> tuple[set[str], str]:
    candidate_ids: set[str] = set()
    toolbar_chunks: list[str] = []

    def add_digits_from(s: str, allow_ocr_fix: bool = False):
        for m in re.findall(r"(?<![A-Za-z0-9])\d{2,7}(?![A-Za-z0-9])", s):
            cid = clean_id(m)
            if cid:
                candidate_ids.add(cid)
        if allow_ocr_fix and s.isascii() and 2 <= len(s) <= 8:
            fixed = s.translate(_OCR_DIGIT_TRANS)
            for m in re.findall(r"(?<![A-Za-z0-9])\d{2,7}(?![A-Za-z0-9])", fixed):
                cid = clean_id(m)
                if cid:
                    candidate_ids.add(cid)

    for text, words in lines:
        id_zone_tokens: list[str] = []
        for word, rect in words:
            rx, ry = _rect_xy(rect)
            x_ratio = (rx / scale) / full_w if full_w else 0.0
            y_ratio = ((ry / scale) - y_offset) / full_h if full_h else 0.0
            if 0.02 <= y_ratio <= 0.13:
                if x_ratio < 0.48:
                    toolbar_chunks.append(word)
                if x_ratio < 0.24:
                    add_digits_from(word, allow_ocr_fix=(x_ratio < 0.22))
                    if x_ratio < 0.22 and word.isascii() and len(word) <= 7:
                        id_zone_tokens.append(word)
        if len(id_zone_tokens) >= 2:
            joined = "".join(id_zone_tokens)
            add_digits_from(joined, allow_ocr_fix=True)
        if words:
            wx = min(_rect_xy(r)[0] for _, r in words) / scale
            wy = (min(_rect_xy(r)[1] for _, r in words) / scale) - y_offset
            x_ratio = wx / full_w if full_w else 0.0
            y_ratio = wy / full_h if full_h else 0.0
            if 0.02 <= y_ratio <= 0.13 and x_ratio < 0.48:
                toolbar_chunks.append(text)
                if x_ratio < 0.24:
                    add_digits_from(text, allow_ocr_fix=False)

    return candidate_ids, "\n".join(toolbar_chunks)


async def recognize_lines(img: Image.Image, engine) -> list[tuple[str, list]]:
    w, h = img.size
    raw = img.tobytes("raw", "BGRX")
    buf = Buffer(len(raw))
    buf.length = len(raw)
    view = memoryview(buf)
    view[:] = raw
    del view
    bmp = SoftwareBitmap(BitmapPixelFormat.BGRA8, w, h, BitmapAlphaMode.IGNORE)
    try:
        bmp.copy_from_buffer(buf)
        res = await engine.recognize_async(bmp)
        return [
            (normalize_text(line.text), [(normalize_text(word.text), word.bounding_rect) for word in line.words])
            for line in res.lines
        ]
    finally:
        bmp.close()


class WhtTracker:
    """In-memory 3-way verified tracker for the currently open WHT.EXE patient chart."""

    def __init__(self, store: DbfStore):
        self.store = store
        self._engine = None
        self._loop = None
        self._last_fingerprint = None
        self._last_cid = None

    def _ensure_ocr(self):
        if self._engine is None:
            ensure_dpi_aware()
            self._engine = OcrEngine.try_create_from_language(Language("zh-Hant-TW"))
        if self._loop is None:
            self._loop = asyncio.new_event_loop()

    def close(self):
        if self._loop is not None:
            try:
                self._loop.close()
            except Exception:
                pass
            self._loop = None

    def _clear_fastpath(self):
        self._last_fingerprint = None
        self._last_cid = None
        self._last_title_gender = None

    def poll(self) -> dict:
        """Poll current WHT.EXE state. Never writes PII to disk or logs."""
        ensure_dpi_aware()
        windows = get_wht_windows()
        charts = [w for w in windows if w["kind"] == "chart"]

        if len(charts) == 0:
            self._clear_fastpath()
            return {"status": "no_chart", "reason": "no_chart_window_visible", "cid": None}
        if len(charts) > 1:
            self._clear_fastpath()
            return {"status": "no_chart", "reason": "multiple_chart_windows_visible", "cid": None}

        win = charts[0]
        img, capture_mode = capture_window(win["hwnd"])
        if img is None:
            self._clear_fastpath()
            return {"status": "no_chart", "reason": "capture_failed", "cid": None}

        full_w, full_h = img.size
        top_y = 30 if capture_mode == "PrintWindow" else 0
        crop_h = min(full_h, top_y + max(165, int(full_h * 0.16)))
        header_crop = img.crop((0, 0, full_w, crop_h))

        # Fast-path fingerprint: window handle + title + top-left ID/name strip pixel digest
        id_strip = header_crop.crop((0, top_y, min(full_w, int(full_w * 0.40)), min(crop_h, top_y + 120)))
        strip_hash = hashlib.blake2b(id_strip.resize((80, 24)).tobytes(), digest_size=12).hexdigest()
        fp = (win["hwnd"], win["title"], strip_hash)
        if fp == self._last_fingerprint and self._last_cid:
            return {
                "status": "confirmed",
                "reason": "fastpath",
                "cid": self._last_cid,
                "title_gender": self._last_title_gender,
            }

        self._ensure_ocr()
        if self._engine is None:
            self._clear_fastpath()
            return {"status": "no_chart", "reason": "ocr_engine_unavailable", "cid": None}

        scale = 2.0
        header_up = header_crop.resize(
            (int(header_crop.size[0] * scale), int(header_crop.size[1] * scale)),
            Image.Resampling.LANCZOS,
        )
        lines = self._loop.run_until_complete(recognize_lines(header_up, self._engine))

        header_text = "\n".join(t for t, _ in lines)
        anchor_hits = sum(1 for kw in UI_ANCHORS if kw in header_text)
        if anchor_hits < 2:
            self._clear_fastpath()
            return {"status": "no_chart", "reason": "insufficient_ui_anchors", "cid": None}

        y_offset = 30.0 if capture_mode == "PrintWindow" else 0.0
        candidate_ids, toolbar_text = _extract_candidate_ids(lines, full_w, full_h, y_offset=y_offset, scale=scale)
        title_fields = parse_title_fields(win["title"])
        title_gender = (
            "female" if title_fields["gender_label"] == "女"
            else ("male" if title_fields["gender_label"] == "男" else None)
        )
        master = self.store.get_master()

        def _matches_title_and_name(rec: dict) -> bool:
            name_ok = any(len(n) >= 2 and n in toolbar_text for n in rec["names"])
            sex_ok = True if (not rec["sex"] or not title_fields["sex_codes"]) else bool(title_fields["sex_codes"] & rec["sex"])
            if rec["birth"]:
                birth_ok = bool(title_fields["birth"]) and title_fields["birth"] in rec["birth"]
            else:
                birth_ok = True
            return name_ok and sex_ok and birth_ok

        verified_cids = [cid for cid in sorted(candidate_ids & master.keys()) if _matches_title_and_name(master[cid])]

        # Strict unique 3-way fallback if OCR garbled a digit in the chart ID
        if len(verified_cids) == 0 and title_fields["sex_codes"] and len(title_fields["birth"]) >= 6:
            fallback = [
                cid for cid, rec in master.items()
                if rec["birth"]
                and title_fields["birth"] in rec["birth"]
                and _matches_title_and_name(rec)
            ]
            if len(fallback) > 1 and title_fields["tel"]:
                t_tel = title_fields["tel"]
                tel_filtered = [
                    cid for cid in fallback
                    if any(t and (t == t_tel or t_tel.endswith(t) or t.endswith(t_tel)) for t in master[cid]["tel"])
                ]
                if len(tel_filtered) == 1:
                    fallback = tel_filtered
            if len(fallback) == 1:
                verified_cids = fallback

        if len(verified_cids) != 1:
            self._clear_fastpath()
            reason = "no_verified_patient" if len(verified_cids) == 0 else "ambiguous_multiple_patients"
            return {"status": "no_chart", "reason": reason, "cid": None}

        confirmed_cid = verified_cids[0]
        self._last_fingerprint = fp
        self._last_cid = confirmed_cid
        self._last_title_gender = title_gender
        return {
            "status": "confirmed",
            "reason": "ocr_verified",
            "cid": confirmed_cid,
            "title_gender": title_gender,
        }
