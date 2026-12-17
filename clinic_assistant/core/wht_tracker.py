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
from core.patient_context import empty_three_highs, match_current_visit_three_highs
from modules.lipid_nhi_261 import match_unsaved_lipid_drugs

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
    m_birth = re.search(r"生日:(-?\d{5,7})", title)
    birth = m_birth.group(1) if m_birth else ""
    m_tel = re.search(r"電話:([\d\-]+)", title)
    tel = re.sub(r"\D", "", m_tel.group(1)) if m_tel else ""
    return {
        "gender_label": gender_label,
        "sex_codes": sex_codes,
        "birth": birth,
        "tel": tel,
    }


def _birth_matches(title_birth: str, rec_births: set[str]) -> bool:
    if not title_birth or not rec_births:
        return False
    if title_birth in rec_births:
        return True
    if title_birth.isdigit():
        norm_t = title_birth.lstrip("0")
        if len(norm_t) >= 5:
            return any(b.isdigit() and b.lstrip("0") == norm_t for b in rec_births)
    return False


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
        if allow_ocr_fix:
            for tok in re.findall(r"[A-Za-z0-9|]{2,8}", s):
                if not any(ch.isdigit() for ch in tok):
                    continue
                fixed = tok.translate(_OCR_DIGIT_TRANS)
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
                    add_digits_from(text, allow_ocr_fix=(x_ratio < 0.22))

    return candidate_ids, "\n".join(toolbar_chunks)


def verify_patient_candidates(
    candidate_ids: set[str],
    toolbar_text: str,
    title_fields: dict,
    master: dict[str, dict],
) -> list[str]:
    """Strict 4-tier in-memory verification of current chart window against CO01M master."""
    t_sex = title_fields.get("sex_codes") or set()
    t_birth = title_fields.get("birth") or ""
    t_tel = title_fields.get("tel") or ""

    def _sex_ok(rec: dict) -> bool:
        return True if (not rec["sex"] or not t_sex) else bool(t_sex & rec["sex"])

    def _birth_ok(rec: dict) -> bool:
        return _birth_matches(t_birth, rec["birth"]) if rec["birth"] else True

    def _strict_sex_birth(rec: dict) -> bool:
        return bool(
            t_sex
            and rec["sex"]
            and (t_sex & rec["sex"])
            and len(t_birth) >= 5
            and rec["birth"]
            and _birth_matches(t_birth, rec["birth"])
        )

    def _tel_ok(rec: dict) -> bool:
        if len(t_tel) < 6:
            return False
        return any(
            len(t) >= 6 and (t == t_tel or t_tel.endswith(t) or t.endswith(t_tel))
            for t in rec["tel"]
        )

    def _full_name_ok(rec: dict) -> bool:
        return any(len(n) >= 2 and n in toolbar_text for n in rec["names"])

    def _partial_name_ok(rec: dict) -> bool:
        return any(any(ch in toolbar_text for ch in n) for n in rec["names"] if n)

    cand_in_master = sorted(candidate_ids & master.keys())

    # Tier 1: OCR chart ID + exact full name + sex & birth
    verified = [
        cid for cid in cand_in_master
        if _full_name_ok(master[cid]) and _sex_ok(master[cid]) and _birth_ok(master[cid])
    ]
    if verified:
        return verified

    # Tier 2: OCR chart ID + strict window-title sex & birth + (partial name char hit OR exact phone match)
    verified = [
        cid for cid in cand_in_master
        if _strict_sex_birth(master[cid]) and (_partial_name_ok(master[cid]) or _tel_ok(master[cid]))
    ]
    if verified:
        return verified

    # Tier 2b: OCR chart ID + strict window-title sex & birth with no conflicting phone
    verified = [
        cid for cid in cand_in_master
        if _strict_sex_birth(master[cid]) and (_tel_ok(master[cid]) or not t_tel or not master[cid]["tel"])
    ]
    if verified:
        return verified

    # Tier 3 & 4: Strict unique fallback when OCR garbled a digit in the chart ID
    if t_sex and len(t_birth) >= 5:
        fallback = [
            cid for cid, rec in master.items()
            if _strict_sex_birth(rec) and _full_name_ok(rec)
        ]
        if len(fallback) > 1 and len(t_tel) >= 6:
            tel_filtered = [cid for cid in fallback if _tel_ok(master[cid])]
            if len(tel_filtered) == 1:
                fallback = tel_filtered
        if fallback:
            return fallback

        if len(t_tel) >= 6:
            fallback_tel = [
                cid for cid, rec in master.items()
                if _strict_sex_birth(rec) and _tel_ok(rec) and _partial_name_ok(rec)
            ]
            if fallback_tel:
                return fallback_tel

    return []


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


def _is_wht_grid_bg(rgb: tuple[int, int, int]) -> bool:
    """Match both unfocused olive-green (180,210,170) and focused bright-mint (150,255,150) WHT grid cells."""
    r, g, b = rgb
    is_olive = abs(r - 180) <= 15 and abs(g - 210) <= 15 and abs(b - 170) <= 15
    is_mint = abs(r - 150) <= 15 and abs(g - 255) <= 15 and abs(b - 150) <= 15
    return is_olive or is_mint


def _locate_dx_box(img: Image.Image, capture_mode: str | None = None) -> tuple[int, int, int, int]:
    """Locate WHT's 2-column left-pane current-visit diagnosis box (below SOAP divider, above pink/white/gray bar)."""
    w, h = img.size
    top_y = 30 if capture_mode == "PrintWindow" else 0
    eff_h = max(1, h - top_y)
    sample_xs = [max(4, min(w - 4, int(w * rx))) for rx in (0.06, 0.15, 0.26, 0.35)]

    def _is_lower_bar(rgb: tuple[int, int, int]) -> bool:
        r, g, b = rgb
        is_pink = abs(r - 255) <= 15 and abs(g - 220) <= 15 and abs(b - 220) <= 15
        is_white = abs(r - 255) <= 12 and abs(g - 255) <= 12 and abs(b - 255) <= 12
        is_gray = abs(r - 240) <= 12 and abs(g - 240) <= 12 and abs(b - 240) <= 12
        return is_pink or is_white or is_gray

    y_bot = top_y + int(eff_h * 0.515)
    for y in range(top_y + int(eff_h * 0.44), min(h, top_y + int(eff_h * 0.56)), 2):
        if sum(1 for x in sample_xs if _is_lower_bar(img.getpixel((x, y)))) >= 3:
            y_bot = max(top_y + 40, y - 2)
            break

    y_top = top_y + int(eff_h * 0.322)
    scan_max_y = min(y_bot - 40, top_y + int(eff_h * 0.37))
    for y in range(top_y + int(eff_h * 0.29), max(top_y + int(eff_h * 0.29), scan_max_y), 2):
        if y + 4 >= h:
            break
        cur_bg = sum(1 for x in sample_xs if _is_wht_grid_bg(img.getpixel((x, y))))
        below_bg = sum(1 for x in sample_xs if _is_wht_grid_bg(img.getpixel((x, y + 4))))
        if cur_bg <= 1 and below_bg >= 3:
            y_top = y + 2
            break

    x_right = max(160, int(w * 0.415))
    y_top = max(top_y, min(y_top, max(top_y, y_bot - 36)))
    return (0, y_top, min(w, x_right), min(h, max(y_top + 36, y_bot)))


def _locate_green_rx_box(img: Image.Image) -> tuple[int, int, int, int]:
    """Locate WHT's olive-green/mint unsaved Rx box below the gray (240,240,240) header band."""
    w, h = img.size
    sample_xs = [max(4, min(w - 4, int(w * rx))) for rx in (0.06, 0.14, 0.22, 0.30)]

    def _is_gray(rgb: tuple[int, int, int]) -> bool:
        return abs(rgb[0] - 240) <= 12 and abs(rgb[1] - 240) <= 12 and abs(rgb[2] - 240) <= 12

    hdr_y = None
    for y in range(int(h * 0.47), int(h * 0.62), 3):
        if sum(1 for x in sample_xs if _is_gray(img.getpixel((x, y)))) >= 3:
            hdr_y = y

    scan_start = hdr_y + 4 if hdr_y is not None else int(h * 0.54)
    y_top = None
    for y in range(scan_start, int(h * 0.68), 3):
        if sum(1 for x in sample_xs if _is_wht_grid_bg(img.getpixel((x, y)))) >= 3:
            y_top = max(0, y - 3)
            break

    if y_top is not None:
        y_bot = y_top
        max_y = min(h, int(h * 0.80))
        for y in range(y_top, max_y, 4):
            hits = sum(1 for x in sample_xs if _is_wht_grid_bg(img.getpixel((x, y))))
            if hits >= 2:
                y_bot = min(h, y + 6)
            elif y - y_top > 36:
                break
        if y_bot - y_top >= 40:
            return (0, y_top, int(w * 0.24), y_bot)

    return (0, int(h * 0.555), int(w * 0.24), int(h * 0.705))


class WhtTracker:
    """In-memory 3-way verified tracker for the currently open WHT.EXE patient chart."""

    def __init__(self, store: DbfStore):
        self.store = store
        self._engine = None
        self._loop = None
        self._last_fingerprint = None
        self._last_cid = None
        self._last_title_gender = None
        self._last_rx_hash = None
        self._last_unsaved_statins: list[dict] = []
        self._last_dx_hash = None
        self._last_current_three_highs: dict = empty_three_highs()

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
        self._last_rx_hash = None
        self._last_unsaved_statins = []
        self._last_dx_hash = None
        self._last_current_three_highs = empty_three_highs()

    def _scan_current_diagnoses(self, img: Image.Image, capture_mode: str | None, same_patient: bool) -> dict:
        """Detect 三高 in WHT's 2-column current-visit diagnosis box via pixel-change-triggered OCR."""
        box = _locate_dx_box(img, capture_mode)
        dx_crop = img.crop(box)
        dx_hash = hashlib.blake2b(dx_crop.resize((96, 32)).tobytes(), digest_size=12).hexdigest()
        if same_patient and dx_hash == self._last_dx_hash:
            return self._last_current_three_highs

        self._ensure_ocr()
        if self._engine is None:
            return empty_three_highs()

        # Stack left column (dx #1/#3/#5) above right column (dx #2/#4/#6) with a clean white separator
        # so both columns are read in 1 OCR call without merging across columns on the same text line.
        cw, ch = dx_crop.size
        left_col = dx_crop.crop((0, 0, max(1, int(cw * 0.515)), ch))
        right_col = dx_crop.crop((min(cw - 1, int(cw * 0.485)), 0, cw, ch))
        stack_w = max(left_col.width, right_col.width)
        stacked = Image.new("RGB", (stack_w, ch * 2 + 12), (255, 255, 255))
        stacked.paste(left_col, (0, 0))
        stacked.paste(right_col, (0, ch + 12))

        scale = 2.5
        dx_up = stacked.resize(
            (int(stacked.size[0] * scale), int(stacked.size[1] * scale)),
            Image.Resampling.LANCZOS,
        )
        dx_lines = self._loop.run_until_complete(recognize_lines(dx_up, self._engine))
        ocr_texts = [" ".join(w for w, _ in words) if words else t for t, words in dx_lines]
        res = match_current_visit_three_highs(ocr_texts)
        self._last_dx_hash = dx_hash
        self._last_current_three_highs = res
        return res

    def _scan_unsaved_statins(self, img: Image.Image, same_patient: bool) -> list[dict]:
        """Detect unsaved statin/ezetimibe orders in WHT's olive-green Rx box via change-triggered OCR."""
        box = _locate_green_rx_box(img)
        rx_crop = img.crop(box)
        rx_hash = hashlib.blake2b(rx_crop.resize((80, 28)).tobytes(), digest_size=12).hexdigest()
        if same_patient and rx_hash == self._last_rx_hash:
            return self._last_unsaved_statins

        self._ensure_ocr()
        if self._engine is None:
            return []

        scale = 2.5
        rx_up = rx_crop.resize(
            (int(rx_crop.size[0] * scale), int(rx_crop.size[1] * scale)),
            Image.Resampling.LANCZOS,
        )
        rx_lines = self._loop.run_until_complete(recognize_lines(rx_up, self._engine))
        ocr_texts = [" ".join(w for w, _ in words) if words else t for t, words in rx_lines]
        hits = match_unsaved_lipid_drugs(ocr_texts, self.store.get_drug_master())
        self._last_rx_hash = rx_hash
        self._last_unsaved_statins = hits
        return hits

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
            unsaved = self._scan_unsaved_statins(img, same_patient=True)
            cur_3h = self._scan_current_diagnoses(img, capture_mode, same_patient=True)
            return {
                "status": "confirmed",
                "reason": "fastpath",
                "cid": self._last_cid,
                "title_gender": self._last_title_gender,
                "unsaved_statins": unsaved,
                "current_three_highs": cur_3h,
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
        verified_cids = verify_patient_candidates(candidate_ids, toolbar_text, title_fields, master)

        if len(verified_cids) != 1:
            self._clear_fastpath()
            reason = "no_verified_patient" if len(verified_cids) == 0 else "ambiguous_multiple_patients"
            return {"status": "no_chart", "reason": reason, "cid": None}

        confirmed_cid = verified_cids[0]
        unsaved = self._scan_unsaved_statins(img, same_patient=False)
        cur_3h = self._scan_current_diagnoses(img, capture_mode, same_patient=False)
        self._last_fingerprint = fp
        self._last_cid = confirmed_cid
        self._last_title_gender = title_gender
        return {
            "status": "confirmed",
            "reason": "ocr_verified",
            "cid": confirmed_cid,
            "title_gender": title_gender,
            "unsaved_statins": unsaved,
            "current_three_highs": cur_3h,
        }
