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


def parse_title_fields(title: str) -> dict[str, str]:
    m_sex = re.match(r"^\s*([男女])", title)
    sex_code = {"男": "1", "女": "2"}.get(m_sex.group(1), "") if m_sex else ""
    m_birth = re.search(r"生日:(\d{6,7})", title)
    birth = m_birth.group(1) if m_birth else ""
    return {"sex_code": sex_code, "birth": birth}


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
            return {"status": "confirmed", "reason": "fastpath", "cid": self._last_cid}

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
        candidate_ids = set()
        toolbar_chunks = []
        for text, words in lines:
            for word, rect in words:
                x_orig = rect.x / scale
                y_orig = (rect.y / scale) - y_offset
                y_ratio = y_orig / full_h if full_h else 0.0
                x_ratio = x_orig / full_w if full_w else 0.0
                if 0.02 <= y_ratio <= 0.12:
                    if x_ratio < 0.45:
                        toolbar_chunks.append(word)
                    if x_ratio < 0.18:
                        for m in re.findall(r"(?<!\d)\d{2,7}(?!\d)", word):
                            cid = clean_id(m)
                            if cid:
                                candidate_ids.add(cid)
            if words:
                wx = min(r.x for _, r in words) / scale
                wy = (min(r.y for _, r in words) / scale) - y_offset
                if 0.02 <= (wy / full_h) <= 0.12 and (wx / full_w) < 0.45:
                    toolbar_chunks.append(text)
                    if (wx / full_w) < 0.18:
                        for m in re.findall(r"(?<![A-Za-z0-9])\d{2,7}(?![A-Za-z0-9])", text):
                            cid = clean_id(m)
                            if cid:
                                candidate_ids.add(cid)

        toolbar_text = "\n".join(toolbar_chunks)
        title_fields = parse_title_fields(win["title"])
        master = self.store.get_master()

        verified_cids = []
        for cid in sorted(candidate_ids & master.keys()):
            rec = master[cid]
            name_ok = any(len(n) >= 2 and n in toolbar_text for n in rec["names"])
            sex_ok = bool(title_fields["sex_code"]) and title_fields["sex_code"] in rec["sex"]
            if rec["birth"]:
                birth_ok = bool(title_fields["birth"]) and title_fields["birth"] in rec["birth"]
            else:
                birth_ok = True
            if name_ok and sex_ok and birth_ok:
                verified_cids.append(cid)

        if len(verified_cids) != 1:
            self._clear_fastpath()
            reason = "no_verified_patient" if len(verified_cids) == 0 else "ambiguous_multiple_patients"
            return {"status": "no_chart", "reason": reason, "cid": None}

        confirmed_cid = verified_cids[0]
        self._last_fingerprint = fp
        self._last_cid = confirmed_cid
        return {"status": "confirmed", "reason": "ocr_verified", "cid": confirmed_cid}
