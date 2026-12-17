import argparse
import ctypes
import hashlib
import hmac
import json
import os
import sys
import threading
import time
from pathlib import Path

import webview
import win32api
import win32clipboard
import win32con
import win32gui
import win32process

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.config import POLL_INTERVAL_SEC, UI_DIR, resolve_visw_dir  # noqa: E402
from core.dbf_store import DbfStore  # noqa: E402
from core.patient_context import build_patient_context, empty_three_highs  # noqa: E402
from core.toast_bubble import ToastBubbleManager  # noqa: E402
from core.wht_tracker import WhtTracker, ensure_dpi_aware  # noqa: E402
from modules import get_registered_modules  # noqa: E402

WINDOW_TITLE = "門診助手"
ICON_PATH = UI_DIR / "robot.ico"
EXPANDED_SIZE = (420, 680)
DEFAULT_COLLAPSED_WIDTH = 320
MIN_COLLAPSED_WIDTH = 160
MAX_COLLAPSED_WIDTH = 720
EDGE_MARGIN = 12
UI_PREFS_PATH = BASE_DIR / "config" / "ui_prefs.json"

REASON_ZH = {
    "no_chart_window_visible": "目前處於候診清單或未開啟看診視窗，已清空上一位資料。",
    "multiple_chart_windows_visible": "偵測到多個看診視窗同時顯示，為避免誤判已暫停帶入。",
    "capture_failed": "暫時無法擷取展望視窗畫面，請確認視窗未被遮蔽或最小化。",
    "insufficient_ui_anchors": "畫面表頭不符合展望看診視窗格式，已清空上一位資料。",
    "no_verified_patient": "表頭病歷號與姓名／基本資料未能通過三重核對，已清空資料。",
    "ambiguous_multiple_patients": "表頭同時辨識到多筆相符病歷，已清空資料。",
    "ocr_engine_unavailable": "Windows 繁體中文 OCR 引擎無法啟動。",
}


def get_monitor_info() -> dict:
    try:
        mon = win32api.MonitorFromPoint((0, 0), win32con.MONITOR_DEFAULTTOPRIMARY)
        return win32api.GetMonitorInfo(mon)
    except Exception:
        return {"Monitor": (0, 0, 1920, 1080), "Work": (0, 0, 1920, 1032)}


def get_work_area() -> tuple[int, int, int, int]:
    return get_monitor_info().get("Work", (0, 0, 1920, 1032))


def get_monitor_rect() -> tuple[int, int, int, int]:
    return get_monitor_info().get("Monitor", (0, 0, 1920, 1080))


def _clamp_rect(
    x: int,
    y: int,
    w: int,
    h: int,
    bounds: tuple[int, int, int, int],
    min_visible_x: int = 48,
    min_visible_y: int = 24,
) -> tuple[int, int]:
    bl, bt, br, bb = bounds
    vis_x = min(min_visible_x, w)
    vis_y = min(min_visible_y, h)
    min_x = bl - w + vis_x
    max_x = br - vis_x
    min_y = bt
    max_y = bb - vis_y
    nx = max(min_x, min(max_x, int(x)))
    ny = max(min_y, min(max_y, int(y)))
    return nx, ny


def _clamp_fully_inside(
    x: int,
    y: int,
    w: int,
    h: int,
    bounds: tuple[int, int, int, int],
) -> tuple[int, int]:
    bl, bt, br, bb = bounds
    nx = max(bl, min(max(bl, br - w), int(x)))
    ny = max(bt, min(max(bt, bb - h), int(y)))
    return nx, ny


def get_taskbar_height() -> int:
    try:
        tb = win32gui.FindWindow("Shell_TrayWnd", None)
        if tb:
            _, top, _, bottom = win32gui.GetWindowRect(tb)
            h = bottom - top
            if 28 <= h <= 64:
                return h
    except Exception:
        pass
    return 40


class JsApi:
    """Clean JS bridge without exposing internal webview.Window references."""

    def __init__(self, ctrl: "ClinicAssistantController"):
        self._ctrl = ctrl

    def get_initial_state(self):
        return self._ctrl.get_initial_state()

    def set_collapsed(self, collapsed: bool):
        self._ctrl.set_collapsed(collapsed, from_user=True, sync_js=False)

    def toggle_collapse(self):
        self._ctrl.toggle_collapse()

    def begin_drag(self):
        self._ctrl.begin_drag()

    def begin_resize(self, side: str):
        self._ctrl.begin_resize(side)

    def minimize_to_tray(self):
        self._ctrl.minimize_to_tray()

    def show_context_menu(self):
        self._ctrl.show_context_menu()

    def update_tray_tooltip(self, summary: str):
        self._ctrl.update_tray_tooltip(summary)

    def copy_text(self, text: str) -> bool:
        return self._ctrl.copy_text(text)

    def close_app(self):
        self._ctrl.close_app()


class ClinicAssistantController:
    def __init__(self, visw_dir: Path, smoke_test: bool = False):
        self.visw_dir = visw_dir
        self.smoke_test = smoke_test
        self.store = DbfStore(visw_dir)
        self.tracker = WhtTracker(self.store)
        self.registry = get_registered_modules()
        self._session_secret = os.urandom(32)
        self._stop_event = threading.Event()
        self._loaded_event = threading.Event()
        self._state_lock = threading.Lock()
        self._current_payload: dict = {
            "status": "no_chart",
            "reason": "initializing",
            "reason_zh": "正在偵測展望門診視窗...",
        }
        self._is_collapsed = True
        self._in_tray = False
        self.window: webview.Window | None = None
        self._last_eval_key = None
        self._hwnd: int | None = None
        self._interact_token = 0
        self._interact_lock = threading.Lock()
        self._pill_width = DEFAULT_COLLAPSED_WIDTH
        self._pill_pos: tuple[int, int] | None = None
        self._card_pos: tuple[int, int] | None = None
        self._notify_icon = None
        self._tray_menu = None
        self._tray_icon_obj = None
        self._window_menu = None
        self._window_menu_toggle_item = None
        self._menu_font = None
        self._tray_lock = threading.Lock()
        self._tray_tooltip = "門診助手｜候診待機"
        self._toast: ToastBubbleManager | None = None
        self._cached_ctx_key = None
        self._cached_base_payload: dict | None = None
        self._last_toast_cid: str | None = None
        self._last_toast_statin_sig: tuple = ()
        self._auto_expand_origin: str | None = None
        self._auto_expanded_token: str | None = None
        self._user_dismissed_token: str | None = None
        self._active_session_token: str | None = None

    def _session_token(self, cid: str) -> str:
        return hmac.new(self._session_secret, cid.encode("utf-8"), hashlib.sha256).hexdigest()[:24]

    def _watched_dbf_sigs(self) -> tuple:
        sigs = []
        for fname in ("CO18H.DBF", "CO03M.DBF", "CO03E.DBF", "CO02P.DBF"):
            p = self.visw_dir / fname
            try:
                st = p.stat()
                sigs.append((fname, st.st_mtime_ns, st.st_size))
            except OSError:
                sigs.append((fname, 0, 0))
        return tuple(sigs)

    def evaluate_once(self) -> tuple[bool, dict]:
        poll = self.tracker.poll()
        if poll["status"] != "confirmed":
            reason = poll.get("reason", "no_chart_window_visible")
            eval_key = ("no_chart", reason)
            self._cached_ctx_key = None
            self._cached_base_payload = None
            if eval_key == self._last_eval_key:
                return False, self._current_payload
            self._last_eval_key = eval_key
            payload = {
                "status": "no_chart",
                "reason": reason,
                "reason_zh": REASON_ZH.get(reason, REASON_ZH["no_chart_window_visible"]),
            }
            with self._state_lock:
                self._current_payload = payload
            return True, payload

        cid = poll["cid"]
        sigs = self._watched_dbf_sigs()
        unsaved_statins = poll.get("unsaved_statins") or []
        statin_sig = tuple((s.get("kdrug", ""), s.get("track", "")) for s in unsaved_statins)
        current_three_highs = poll.get("current_three_highs") or empty_three_highs()
        cur_3h_sig = tuple(current_three_highs.get("labels") or [])
        eval_key = ("confirmed", cid, sigs, statin_sig, cur_3h_sig)
        if eval_key == self._last_eval_key:
            return False, self._current_payload

        ctx_key = (cid, sigs, cur_3h_sig)
        if ctx_key == self._cached_ctx_key and self._cached_base_payload is not None:
            base_payload = self._cached_base_payload
        else:
            ctx = build_patient_context(
                self.store,
                cid,
                title_gender=poll.get("title_gender"),
                current_three_highs=current_three_highs,
            )
            if ctx is None:
                return False, self._current_payload
            mod_results = {}
            for mod in self.registry["modules"]:
                mod_results[mod.module_id] = mod.evaluate(ctx)
            base_payload = {
                "status": "confirmed",
                "session_token": self._session_token(cid),
                "demographics": {
                    "gender": ctx["demographics"]["gender"],
                    "gender_label": ctx["demographics"]["gender_label"],
                    "age": ctx["demographics"]["age"],
                },
                "three_highs": current_three_highs,
                "current_three_highs": current_three_highs,
                "historical_three_highs": ctx.get("historical_three_highs") or empty_three_highs(),
                "modules": mod_results,
            }
            self._cached_ctx_key = ctx_key
            self._cached_base_payload = base_payload

        payload = {
            **base_payload,
            "unsaved_statins": unsaved_statins,
        }
        self._last_eval_key = eval_key
        with self._state_lock:
            self._current_payload = payload
        return True, payload

    @staticmethod
    def _build_new_patient_toast(payload: dict) -> tuple[str, str, str]:
        cur_3h = payload.get("current_three_highs") or payload.get("three_highs") or {}
        hist_3h = payload.get("historical_three_highs") or {}
        cur_labels = cur_3h.get("labels") or []
        hist_labels = hist_3h.get("labels") or []
        if cur_3h.get("has_any") and cur_labels:
            title = f"門診助手｜當次三高（{'/'.join(cur_labels)}）"
        elif hist_3h.get("has_any") and hist_labels:
            title = f"門診助手｜過往三高（{'/'.join(hist_labels)}）"
        else:
            title = "門診助手｜新患者用藥提示"

        mods = payload.get("modules") or {}
        lip_mod = mods.get("lipid_nhi_261") or {}
        s2_mod = mods.get("sglt2i_nhi") or {}

        rx = lip_mod.get("rx_info") or {}
        lipids = lip_mod.get("lipids") or []
        latest_lip = lipids[0] if lipids else {}
        ldl_txt = f"LDL {latest_lip['ldl']}" if latest_lip.get("ldl") is not None else "無LDL"
        drug_name = rx.get("statin_drug") or rx.get("last_drug")
        track_lbl = rx.get("statin_track_label") or rx.get("last_track_label")
        if drug_name:
            lip_line = f"降血脂：{drug_name}" + (f" [{track_lbl}]" if track_lbl else "") + f"｜{ldl_txt}"
        else:
            lip_line = f"降血脂：無用藥紀錄｜{ldl_txt}"

        s2_rx = (s2_mod.get("rx_info") or {}).get("sglt2_rx") or {}
        s2_labs = s2_mod.get("labs") or {}
        egfr_txt = f"eGFR {s2_labs['egfr']}" if s2_labs.get("egfr") is not None else ""
        a1c_txt = f"A1c {s2_labs['hba1c']}%" if s2_labs.get("hba1c") is not None else ""
        s2_meta = "・".join(x for x in (egfr_txt, a1c_txt) if x)
        if s2_rx.get("last_drug"):
            s2_line = f"SGLT2i：{s2_rx['last_drug']}（{s2_rx.get('status_label', '')}）" + (f"｜{s2_meta}" if s2_meta else "")
        elif s2_meta:
            s2_line = f"SGLT2i：無用藥｜{s2_meta}"
        else:
            s2_line = "SGLT2i：無用藥紀錄"

        return title, f"{lip_line}\n{s2_line}", "teal"

    @staticmethod
    def _build_unsaved_statin_toast(payload: dict) -> tuple[str, str, str]:
        unsaved = payload.get("unsaved_statins") or []
        primary = unsaved[0]
        track_lbl = primary.get("track_label", "")
        short_track = primary.get("short_track", "")
        title = f"開立中 Statin →【{track_lbl}】"

        dno_txt = f" [{primary['dno']}]" if primary.get("dno") else ""
        extra_cnt = f" 等共{len(unsaved)}項" if len(unsaved) > 1 else ""
        line1 = f"{primary.get('name', primary.get('kdrug', ''))}{dno_txt}{extra_cnt}"

        mods = payload.get("modules") or {}
        lip_mod = mods.get("lipid_nhi_261") or {}
        lipids = lip_mod.get("lipids") or []
        latest_lip = lipids[0] if lipids else {}
        if latest_lip.get("ldl") is not None:
            line2 = f"最新 LDL {latest_lip['ldl']}（{latest_lip.get('display_date', '')}）｜請核對{short_track}標準"
        elif latest_lip.get("tc") is not None:
            line2 = f"最新 TC {latest_lip['tc']}（{latest_lip.get('display_date', '')}）｜請核對{short_track}標準"
        else:
            line2 = f"本院無歷史血脂｜請核對{short_track}給付標準"

        accent = "amber" if any(s.get("track") in ("table2", "ezetimibe_3m", "combo_3m") for s in unsaved) else "teal"
        return title, f"{line1}\n{line2}", accent

    def _handle_notifications(self, payload: dict):
        if self._toast is None:
            return
        if payload.get("status") != "confirmed":
            self._last_toast_cid = None
            self._last_toast_statin_sig = ()
            self._toast.hide(immediate=False)
            return

        cid = payload.get("session_token")
        is_new = cid != self._last_toast_cid
        unsaved = payload.get("unsaved_statins") or []
        statin_sig = tuple((s.get("kdrug", ""), s.get("track", "")) for s in unsaved)
        bottom_offset = (get_taskbar_height() + 14) if (not self._in_tray and self._is_collapsed) else 14

        if unsaved and (is_new or statin_sig != self._last_toast_statin_sig):
            title, body, accent = self._build_unsaved_statin_toast(payload)
            self._toast.show(title, body, duration_ms=5000, accent=accent, bottom_offset=bottom_offset)
        elif is_new and self._in_tray:
            title, body, accent = self._build_new_patient_toast(payload)
            self._toast.show(title, body, duration_ms=5000, accent=accent, bottom_offset=14)

        self._last_toast_cid = cid
        self._last_toast_statin_sig = statin_sig

    def push_to_ui(self, payload: dict):
        if self.window is None or not self._loaded_event.is_set() or self._stop_event.is_set():
            return
        try:
            js = f"window.onClinicStateUpdate && window.onClinicStateUpdate({json.dumps(payload, ensure_ascii=False)});"
            self.window.evaluate_js(js)
        except Exception:
            pass

    def poll_loop(self):
        # Warm up CO01M & CO09D on startup
        try:
            self.store.get_master()
            self.store.get_drug_master()
        except Exception:
            pass

        self._loaded_event.wait(timeout=10.0)
        while not self._stop_event.is_set():
            try:
                changed, payload = self.evaluate_once()
                if changed:
                    self.push_to_ui(payload)
                    self._sync_auto_window_state(payload)
                    self._handle_notifications(payload)
            except Exception:
                pass
            if self._stop_event.wait(POLL_INTERVAL_SEC):
                break
        self.tracker.close()

    def get_initial_state(self):
        with self._state_lock:
            return self._current_payload

    def _get_hwnd(self) -> int | None:
        if self._hwnd and win32gui.IsWindow(self._hwnd):
            return self._hwnd
        pid = os.getpid()
        try:
            hwnd = win32gui.FindWindow(None, WINDOW_TITLE)
            if hwnd and win32process.GetWindowThreadProcessId(hwnd)[1] == pid:
                self._hwnd = hwnd
                return hwnd
        except Exception:
            pass
        found = []

        def _enum_cb(h, _):
            try:
                if win32process.GetWindowThreadProcessId(h)[1] == pid and win32gui.GetWindowText(h) == WINDOW_TITLE:
                    found.append(h)
                    return False
            except Exception:
                pass
            return True

        try:
            win32gui.EnumWindows(_enum_cb, None)
        except Exception:
            pass
        if found:
            self._hwnd = found[0]
            return self._hwnd
        return None

    def _load_ui_prefs(self):
        if self.smoke_test or not UI_PREFS_PATH.exists():
            return
        try:
            data = json.loads(UI_PREFS_PATH.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(data, dict):
            return
        w = data.get("pill_width")
        if isinstance(w, (int, float)):
            self._pill_width = max(MIN_COLLAPSED_WIDTH, min(MAX_COLLAPSED_WIDTH, int(w)))
        mr = get_monitor_rect()
        tb_h = get_taskbar_height()
        pp = data.get("pill_pos")
        if isinstance(pp, list) and len(pp) == 2 and all(isinstance(v, (int, float)) for v in pp):
            self._pill_pos = _clamp_fully_inside(int(pp[0]), int(pp[1]), self._pill_width, tb_h, mr)
        cp = data.get("card_pos")
        if isinstance(cp, list) and len(cp) == 2 and all(isinstance(v, (int, float)) for v in cp):
            wa = get_work_area()
            self._card_pos = _clamp_fully_inside(int(cp[0]), int(cp[1]), EXPANDED_SIZE[0], EXPANDED_SIZE[1], wa)

    def _save_ui_prefs(self):
        if self.smoke_test:
            return
        try:
            UI_PREFS_PATH.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "pill_width": int(self._pill_width),
                "pill_pos": list(self._pill_pos) if self._pill_pos is not None else None,
                "card_pos": list(self._card_pos) if self._card_pos is not None else None,
            }
            UI_PREFS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _set_window_rect(self, x: int, y: int, w: int, h: int):
        hwnd = self._get_hwnd()
        if hwnd:
            try:
                win32gui.SetWindowPos(
                    hwnd,
                    win32con.HWND_TOPMOST,
                    int(x),
                    int(y),
                    int(w),
                    int(h),
                    win32con.SWP_NOACTIVATE,
                )
                return
            except Exception:
                pass
        if self.window is not None:
            try:
                self.window.resize(int(w), int(h))
                self.window.move(int(x), int(y))
            except Exception:
                pass

    def _compute_target_rect(self, collapsed: bool) -> tuple[int, int, int, int]:
        tb_h = get_taskbar_height()
        w, h = (self._pill_width, tb_h) if collapsed else EXPANDED_SIZE
        wa = get_work_area()
        _, _, wr, wb = wa

        if collapsed:
            mr = get_monitor_rect()
            if self._pill_pos is not None:
                x, y = _clamp_fully_inside(self._pill_pos[0], self._pill_pos[1], w, h, mr)
            else:
                x = max(0, wr - w - 8)
                y = max(0, wb - h - 4)
        else:
            if self._card_pos is not None:
                x, y = _clamp_fully_inside(self._card_pos[0], self._card_pos[1], w, h, wa)
            else:
                x = max(0, wr - w - EDGE_MARGIN)
                y = max(0, wb - h - EDGE_MARGIN)
        return x, y, w, h

    def _get_winforms_form(self):
        if self.window is None:
            return None
        try:
            from webview.platforms.winforms import BrowserView
            return BrowserView.instances.get(self.window.uid)
        except Exception:
            return None

    def _run_on_ui(self, fn, sync: bool = False) -> bool:
        form = self._get_winforms_form()
        if form is None:
            return False
        try:
            if getattr(form, "IsDisposed", False):
                return False
            from System import Action
            act = Action(fn)
            if form.InvokeRequired:
                if sync:
                    form.Invoke(act)
                else:
                    form.BeginInvoke(act)
            else:
                fn()
            return True
        except Exception:
            return False

    @staticmethod
    def _format_tray_text(summary: str) -> str:
        clean = (summary or "").strip()
        text = f"門診助手｜{clean}" if clean else "門診助手"
        if len(text) > 63:
            text = text[:62] + "…"
        return text

    def _init_tray(self) -> bool:
        with self._tray_lock:
            if self._notify_icon is not None:
                return True

        created = [False]

        def _create():
            try:
                import clr
                clr.AddReference("System.Windows.Forms")
                clr.AddReference("System.Drawing")
                import System.Windows.Forms as WinForms
                from System.Drawing import Font as DrawingFont, Icon as DrawingIcon

                form = self._get_winforms_form()
                if form is None or getattr(form, "IsDisposed", False):
                    return

                ni = WinForms.NotifyIcon()
                if ICON_PATH.exists():
                    icon_obj = DrawingIcon(str(ICON_PATH))
                    self._tray_icon_obj = icon_obj
                    ni.Icon = icon_obj
                elif form.Icon is not None:
                    ni.Icon = form.Icon

                ni.Text = self._tray_tooltip

                if self._menu_font is None:
                    self._menu_font = DrawingFont("Microsoft JhengHei UI", 10.5)

                menu = WinForms.ContextMenuStrip()
                menu.Font = self._menu_font
                item_pill = menu.Items.Add("顯示小卡")
                item_pill.Click += lambda _s, _e: threading.Thread(
                    target=self.restore_from_tray, args=(True,), daemon=True
                ).start()
                item_card = menu.Items.Add("展開完整卡片")
                item_card.Click += lambda _s, _e: threading.Thread(
                    target=self.restore_from_tray, args=(False,), daemon=True
                ).start()
                menu.Items.Add(WinForms.ToolStripSeparator())
                item_exit = menu.Items.Add("結束程式")
                item_exit.Click += lambda _s, _e: threading.Thread(
                    target=self.close_app, daemon=True
                ).start()

                def _on_mouse_click(_sender, args):
                    if args.Button == WinForms.MouseButtons.Left:
                        threading.Thread(
                            target=self.restore_from_tray, args=(True,), daemon=True
                        ).start()

                ni.MouseClick += _on_mouse_click
                ni.ContextMenuStrip = menu
                ni.Visible = True

                with self._tray_lock:
                    self._notify_icon = ni
                    self._tray_menu = menu
                created[0] = True
            except Exception:
                pass

        self._run_on_ui(_create, sync=True)
        return created[0]

    def update_tray_tooltip(self, summary: str):
        text = self._format_tray_text(summary)
        if text == self._tray_tooltip:
            return
        self._tray_tooltip = text
        with self._tray_lock:
            ni = self._notify_icon
        if ni is None:
            return

        def _apply():
            try:
                ni.Text = text
            except Exception:
                pass

        self._run_on_ui(_apply, sync=False)

    def show_context_menu(self) -> bool:
        """Show a native WinForms right-click menu at cursor (never clipped by 48px pill bounds)."""
        shown = [False]

        def _show():
            try:
                import clr
                clr.AddReference("System.Windows.Forms")
                clr.AddReference("System.Drawing")
                import System.Windows.Forms as WinForms
                from System.Drawing import Font as DrawingFont

                form = self._get_winforms_form()
                if form is None or getattr(form, "IsDisposed", False):
                    return

                if self._menu_font is None:
                    self._menu_font = DrawingFont("Microsoft JhengHei UI", 10.5)

                if self._window_menu is None or getattr(self._window_menu, "IsDisposed", False):
                    menu = WinForms.ContextMenuStrip()
                    menu.Font = self._menu_font
                    item_toggle = menu.Items.Add("展開完整卡片")
                    item_toggle.Click += lambda _s, _e: threading.Thread(
                        target=lambda: self.set_collapsed(not self._is_collapsed, from_user=True, sync_js=True),
                        daemon=True,
                    ).start()
                    item_tray = menu.Items.Add("縮小至系統列")
                    item_tray.Click += lambda _s, _e: threading.Thread(
                        target=self.minimize_to_tray, kwargs={"from_user": True}, daemon=True
                    ).start()
                    menu.Items.Add(WinForms.ToolStripSeparator())
                    item_exit = menu.Items.Add("結束程式")
                    item_exit.Click += lambda _s, _e: threading.Thread(
                        target=self.close_app, daemon=True
                    ).start()
                    self._window_menu = menu
                    self._window_menu_toggle_item = item_toggle

                if self._window_menu_toggle_item is not None:
                    self._window_menu_toggle_item.Text = "展開完整卡片" if self._is_collapsed else "收折為小卡"

                pt = form.PointToClient(WinForms.Cursor.Position)
                self._window_menu.Show(form, pt)
                shown[0] = bool(self._window_menu.Visible)
            except Exception:
                pass

        self._run_on_ui(_show, sync=True)
        return shown[0]

    def _dispose_tray(self):
        if self._toast is not None:
            try:
                self._toast.dispose()
            except Exception:
                pass
        with self._tray_lock:
            ni = self._notify_icon
            menu = self._tray_menu
            icon_obj = self._tray_icon_obj
            win_menu = self._window_menu
            menu_font = self._menu_font
            self._notify_icon = None
            self._tray_menu = None
            self._tray_icon_obj = None
            self._window_menu = None
            self._window_menu_toggle_item = None
            self._menu_font = None
        if ni is None and menu is None and icon_obj is None and win_menu is None and menu_font is None:
            return

        def _cleanup():
            for obj in (ni, menu, win_menu, icon_obj, menu_font):
                if obj is None:
                    continue
                try:
                    if obj is ni:
                        obj.Visible = False
                except Exception:
                    pass
                try:
                    obj.Dispose()
                except Exception:
                    pass

        if not self._run_on_ui(_cleanup, sync=True):
            _cleanup()

    def minimize_to_tray(self, from_user: bool = True):
        if from_user:
            self._auto_expand_origin = None
            self._auto_expanded_token = None
            if self._active_session_token:
                self._user_dismissed_token = self._active_session_token
        with self._interact_lock:
            self._interact_token += 1
        if self.window is not None:
            hwnd = self._get_hwnd()
            if hwnd and win32gui.IsWindowVisible(hwnd):
                try:
                    l, t, _, _ = win32gui.GetWindowRect(hwnd)
                    if self._is_collapsed:
                        self._pill_pos = (l, t)
                    else:
                        self._card_pos = (l, t)
                    self._save_ui_prefs()
                except Exception:
                    pass
        self._in_tray = True
        if self.window is not None:
            try:
                self.window.hide()
            except Exception:
                pass

    def restore_from_tray(self, collapsed: bool = True, from_user: bool = True, no_activate: bool = True):
        if from_user:
            self._auto_expand_origin = None
            self._auto_expanded_token = None
        with self._interact_lock:
            self._interact_token += 1
        collapsed = bool(collapsed)
        self._in_tray = False
        self._is_collapsed = collapsed
        if self.window is None:
            return
        x, y, w, h = self._compute_target_rect(collapsed)
        try:
            self.window.evaluate_js(
                f"window.onSyncCollapsedState && window.onSyncCollapsedState({'true' if collapsed else 'false'});"
            )
        except Exception:
            pass
        hwnd = self._get_hwnd() if no_activate else None
        if no_activate and hwnd:
            def _show_no_activate():
                try:
                    ctypes.windll.user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
                    win32gui.SetWindowPos(
                        hwnd,
                        win32con.HWND_TOPMOST,
                        int(x),
                        int(y),
                        int(w),
                        int(h),
                        win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW,
                    )
                except Exception:
                    pass

            if not self._run_on_ui(_show_no_activate, sync=True):
                _show_no_activate()
        else:
            try:
                self.window.show()
            except Exception:
                pass
            self._set_window_rect(x, y, w, h)
        self._save_ui_prefs()

    def set_collapsed(self, collapsed: bool, from_user: bool = True, sync_js: bool = True):
        collapsed = bool(collapsed)
        if from_user:
            self._auto_expand_origin = None
            self._auto_expanded_token = None
            if collapsed and self._active_session_token:
                self._user_dismissed_token = self._active_session_token
        if collapsed == self._is_collapsed:
            return
        with self._interact_lock:
            self._interact_token += 1

        if self._in_tray:
            self._is_collapsed = collapsed
            return

        if self.window is None:
            self._is_collapsed = collapsed
            return

        hwnd = self._get_hwnd()
        if hwnd and win32gui.IsWindowVisible(hwnd):
            try:
                l, t, _, _ = win32gui.GetWindowRect(hwnd)
                if self._is_collapsed:
                    self._pill_pos = (l, t)
                else:
                    self._card_pos = (l, t)
            except Exception:
                pass

        self._is_collapsed = collapsed
        if sync_js:
            try:
                self.window.evaluate_js(
                    f"window.onSyncCollapsedState && window.onSyncCollapsedState({'true' if collapsed else 'false'});"
                )
            except Exception:
                pass
        x, y, w, h = self._compute_target_rect(collapsed)
        self._set_window_rect(x, y, w, h)
        self._save_ui_prefs()

    def _sync_auto_window_state(self, payload: dict):
        """Single-authority auto-expand / auto-return state machine for current-visit 三高."""
        if payload.get("status") != "confirmed":
            self._active_session_token = None
            self._user_dismissed_token = None
            self._auto_expanded_token = None
            origin = self._auto_expand_origin
            self._auto_expand_origin = None
            if origin == "tray":
                self.minimize_to_tray(from_user=False)
            elif not self._in_tray and not self._is_collapsed:
                self.set_collapsed(True, from_user=False)
            return

        token = payload.get("session_token")
        if token != self._active_session_token:
            self._active_session_token = token
            self._user_dismissed_token = None

        cur_3h = payload.get("current_three_highs") or payload.get("three_highs") or {}
        has_3h = bool(cur_3h.get("has_any"))

        if has_3h:
            if token != self._user_dismissed_token:
                if self._in_tray:
                    self._auto_expand_origin = "tray"
                    self._auto_expanded_token = token
                    if self._toast is not None:
                        self._toast.hide(immediate=True)
                    self.restore_from_tray(collapsed=False, from_user=False, no_activate=True)
                elif self._is_collapsed:
                    self._auto_expand_origin = "pill"
                    self._auto_expanded_token = token
                    self.set_collapsed(False, from_user=False)
                elif self._auto_expand_origin in ("pill", "tray"):
                    self._auto_expanded_token = token
            return

        # Never collapse mid-visit on the same patient; only auto-return when switching to another non-三高 patient
        if self._auto_expand_origin is not None and token != self._auto_expanded_token:
            origin = self._auto_expand_origin
            self._auto_expand_origin = None
            self._auto_expanded_token = None
            if origin == "tray":
                self.minimize_to_tray(from_user=False)
            elif origin == "pill" and not self._in_tray and not self._is_collapsed:
                self.set_collapsed(True, from_user=False)

    def set_pill_width(self, width: int):
        new_w = max(MIN_COLLAPSED_WIDTH, min(MAX_COLLAPSED_WIDTH, int(width)))
        self._pill_width = new_w
        if self._is_collapsed:
            hwnd = self._get_hwnd()
            if hwnd:
                try:
                    l, t, r, b = win32gui.GetWindowRect(hwnd)
                    mr = get_monitor_rect()
                    x, y = _clamp_fully_inside(l, t, new_w, b - t, mr)
                    self._set_window_rect(x, y, new_w, b - t)
                    self._pill_pos = (x, y)
                except Exception:
                    pass
        self._save_ui_prefs()

    def begin_drag(self):
        hwnd = self._get_hwnd()
        if not hwnd:
            return
        with self._interact_lock:
            self._interact_token += 1
            token = self._interact_token

        def _drag_worker():
            if not (win32api.GetAsyncKeyState(win32con.VK_LBUTTON) & 0x8000):
                return
            try:
                start_cx, start_cy = win32api.GetCursorPos()
                start_l, start_t, start_r, start_b = win32gui.GetWindowRect(hwnd)
            except Exception:
                return
            win_w = start_r - start_l
            win_h = start_b - start_t
            mr = get_monitor_rect()
            last_pos = (start_l, start_t)

            while not self._stop_event.is_set():
                with self._interact_lock:
                    if token != self._interact_token:
                        break
                if not (win32api.GetAsyncKeyState(win32con.VK_LBUTTON) & 0x8000):
                    break
                try:
                    cx, cy = win32api.GetCursorPos()
                except Exception:
                    break
                nx = start_l + (cx - start_cx)
                ny = start_t + (cy - start_cy)
                nx, ny = _clamp_rect(nx, ny, win_w, win_h, mr, min_visible_x=64, min_visible_y=24)
                if (nx, ny) != last_pos:
                    try:
                        win32gui.SetWindowPos(
                            hwnd,
                            0,
                            nx,
                            ny,
                            0,
                            0,
                            win32con.SWP_NOSIZE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE,
                        )
                        last_pos = (nx, ny)
                    except Exception:
                        break
                time.sleep(0.008)

            try:
                l, t, _, _ = win32gui.GetWindowRect(hwnd)
                if self._is_collapsed:
                    self._pill_pos = (l, t)
                else:
                    self._card_pos = (l, t)
                self._save_ui_prefs()
            except Exception:
                pass

        threading.Thread(target=_drag_worker, daemon=True).start()

    def begin_resize(self, side: str):
        if side not in ("left", "right") or not self._is_collapsed:
            return
        hwnd = self._get_hwnd()
        if not hwnd:
            return
        with self._interact_lock:
            self._interact_token += 1
            token = self._interact_token

        def _resize_worker():
            if not (win32api.GetAsyncKeyState(win32con.VK_LBUTTON) & 0x8000):
                return
            try:
                start_cx, _ = win32api.GetCursorPos()
                start_l, start_t, start_r, start_b = win32gui.GetWindowRect(hwnd)
            except Exception:
                return
            start_w = start_r - start_l
            start_h = start_b - start_t
            ml, _, mr, _ = get_monitor_rect()
            last_xw = (start_l, start_w)

            while not self._stop_event.is_set():
                with self._interact_lock:
                    if token != self._interact_token:
                        break
                if not (win32api.GetAsyncKeyState(win32con.VK_LBUTTON) & 0x8000):
                    break
                try:
                    cx, _ = win32api.GetCursorPos()
                except Exception:
                    break
                dx = cx - start_cx
                if side == "right":
                    max_w = max(MIN_COLLAPSED_WIDTH, min(MAX_COLLAPSED_WIDTH, mr - start_l))
                    new_w = max(MIN_COLLAPSED_WIDTH, min(max_w, start_w + dx))
                    new_x = start_l
                else:
                    max_w = max(MIN_COLLAPSED_WIDTH, min(MAX_COLLAPSED_WIDTH, start_r - ml))
                    new_w = max(MIN_COLLAPSED_WIDTH, min(max_w, start_w - dx))
                    new_x = start_r - new_w

                if (new_x, new_w) != last_xw:
                    try:
                        win32gui.SetWindowPos(
                            hwnd,
                            0,
                            int(new_x),
                            int(start_t),
                            int(new_w),
                            int(start_h),
                            win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE,
                        )
                        last_xw = (new_x, new_w)
                    except Exception:
                        break
                time.sleep(0.008)

            try:
                l, t, r, _ = win32gui.GetWindowRect(hwnd)
                self._pill_width = max(MIN_COLLAPSED_WIDTH, min(MAX_COLLAPSED_WIDTH, r - l))
                self._pill_pos = (l, t)
                self._save_ui_prefs()
            except Exception:
                pass

        threading.Thread(target=_resize_worker, daemon=True).start()

    def toggle_collapse(self):
        self.set_collapsed(not self._is_collapsed)

    def copy_text(self, text: str) -> bool:
        if not isinstance(text, str) or not text:
            return False
        win_text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        for _ in range(5):
            try:
                win32clipboard.OpenClipboard()
                try:
                    win32clipboard.EmptyClipboard()
                    win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, win_text)
                    return True
                finally:
                    win32clipboard.CloseClipboard()
            except Exception:
                time.sleep(0.03)
        return False

    def close_app(self):
        self._stop_event.set()
        win = self.window

        def _do_destroy():
            self._dispose_tray()
            if win is not None:
                try:
                    win.destroy()
                except Exception:
                    pass
            time.sleep(1.2)
            os._exit(0)

        threading.Thread(target=_do_destroy, daemon=True).start()

    def on_loaded(self):
        self._loaded_event.set()
        x, y, w, h = self._compute_target_rect(self._is_collapsed)
        self._set_window_rect(x, y, w, h)
        tray_ready = self._init_tray()
        if self._toast is None:
            self._toast = ToastBubbleManager(
                self._run_on_ui,
                on_click=lambda: self.restore_from_tray(collapsed=False),
            )
        if self.smoke_test:
            def _verify_and_close():
                time.sleep(0.5)
                try:
                    ok = self.window.evaluate_js(
                        "Boolean(window.LipidRules && typeof window.LipidRules.evaluateAll === 'function' "
                        "&& window.Sglt2iRules && typeof window.Sglt2iRules.evaluateAll === 'function' "
                        "&& window.LabFormatter && typeof window.LabFormatter.formatTrendTable === 'function' "
                        "&& typeof window.onClinicStateUpdate === 'function' "
                        "&& typeof window.onSyncCollapsedState === 'function' "
                        "&& typeof window.updatePillMarquee === 'function' "
                        "&& document.querySelectorAll('.pywebview-drag-region').length === 0 "
                        "&& document.getElementById('pill-resize-left') !== null "
                        "&& document.getElementById('pill-resize-right') !== null "
                        "&& document.getElementById('pill-expand-btn') !== null "
                        "&& document.getElementById('collapse-btn') !== null "
                        "&& document.getElementById('pill-copy-btn') === null "
                        "&& document.getElementById('pill-tray-btn') === null "
                        "&& document.getElementById('card-tray-btn') === null "
                        "&& document.getElementById('close-btn') === null "
                        "&& document.getElementById('panel-lab') !== null "
                        "&& document.getElementById('three-highs-badge') !== null "
                        "&& document.getElementById('unsaved-statin-banner') !== null "
                        "&& document.querySelector('.brand-title').textContent.trim() === '門診助手' "
                        "&& document.getElementById('pill-marquee') !== null)"
                    )
                    tb_h = get_taskbar_height()
                    hwnd = self._get_hwnd()
                    collapsed_h = None
                    collapsed_w = None
                    if hwnd:
                        l, t, r, b = win32gui.GetWindowRect(hwnd)
                        collapsed_w = r - l
                        collapsed_h = b - t

                    self.window.evaluate_js(
                        "document.getElementById('pill-text').textContent = 'DM續用符合・治療目標未達標・LDL 168・表一新制';"
                        "window.updatePillMarquee();"
                    )
                    self.set_pill_width(180)
                    time.sleep(0.25)
                    self.window.evaluate_js("window.updatePillMarquee();")
                    marquee_overflow_on = self.window.evaluate_js(
                        "document.getElementById('pill-marquee').classList.contains('is-overflowing')"
                    )

                    self.set_pill_width(600)
                    time.sleep(0.25)
                    self.window.evaluate_js("window.updatePillMarquee();")
                    marquee_overflow_off = not bool(self.window.evaluate_js(
                        "document.getElementById('pill-marquee').classList.contains('is-overflowing')"
                    ))

                    self.set_pill_width(DEFAULT_COLLAPSED_WIDTH)
                    time.sleep(0.15)

                    # Verify tray minimize -> background tooltip update stays silent -> restore pill
                    self.minimize_to_tray()
                    time.sleep(0.25)
                    hidden_in_tray = bool(hwnd and not win32gui.IsWindowVisible(hwnd))
                    self.update_tray_tooltip("DM續用符合・LDL 160")
                    time.sleep(0.15)
                    still_hidden_after_update = bool(
                        hwnd
                        and not win32gui.IsWindowVisible(hwnd)
                        and self._tray_tooltip == "門診助手｜DM續用符合・LDL 160"
                    )
                    self.restore_from_tray(collapsed=True)
                    time.sleep(0.25)
                    restored_visible = False
                    if hwnd and win32gui.IsWindowVisible(hwnd):
                        rl, rt, rr, rb = win32gui.GetWindowRect(hwnd)
                        restored_visible = ((rr - rl) == DEFAULT_COLLAPSED_WIDTH and (rb - rt) == tb_h)

                    # Verify tray -> non-focus-stealing auto-expand on current-visit 三高 -> auto-return to tray
                    self.minimize_to_tray(from_user=True)
                    time.sleep(0.2)
                    fg_before = win32gui.GetForegroundWindow()
                    self._sync_auto_window_state({
                        "status": "confirmed",
                        "session_token": "smoke-token-1",
                        "current_three_highs": {"has_any": True, "htn": True, "dm": False, "hld": False, "labels": ["高血壓"]},
                    })
                    time.sleep(0.25)
                    tray_auto_expanded_visible = False
                    focus_not_stolen = False
                    if hwnd and win32gui.IsWindowVisible(hwnd):
                        el, et, er, eb = win32gui.GetWindowRect(hwnd)
                        tray_auto_expanded_visible = ((er - el) == EXPANDED_SIZE[0] and (eb - et) == EXPANDED_SIZE[1])
                        fg_after = win32gui.GetForegroundWindow()
                        focus_not_stolen = (fg_after != hwnd) or (fg_before == hwnd)
                    self._sync_auto_window_state({"status": "no_chart"})
                    time.sleep(0.2)
                    tray_auto_returned_hidden = bool(hwnd and not win32gui.IsWindowVisible(hwnd) and self._in_tray)
                    self.restore_from_tray(collapsed=True, from_user=True, no_activate=True)
                    time.sleep(0.2)

                    # Verify native right-click context menu opens cleanly on 48px pill
                    ctx_menu_ok = self.show_context_menu()
                    if self._window_menu is not None:
                        self._run_on_ui(lambda: self._window_menu.Close(), sync=True)

                    # Verify translucent toast bubble fade-in + 5s config + fade-out
                    self._toast.show(
                        "門診助手｜測試泡泡",
                        "開立中 Lipitor 20mg [表一・新制]",
                        duration_ms=5000,
                        accent="teal",
                        bottom_offset=tb_h + 14,
                    )
                    time.sleep(0.38)
                    toast_visible = self._toast.is_visible()
                    toast_faded_in = self._toast.get_opacity() >= 0.65
                    self._toast.hide(immediate=False)
                    time.sleep(0.55)
                    toast_hidden = not self._toast.is_visible()

                    print(json.dumps({
                        "smoke_test_ok": bool(ok),
                        "tray_ready": bool(tray_ready),
                        "context_menu_ready": bool(ctx_menu_ok),
                        "toast_visible": bool(toast_visible),
                        "toast_faded_in": bool(toast_faded_in),
                        "toast_hidden": bool(toast_hidden),
                        "taskbar_height": tb_h,
                        "collapsed_width": collapsed_w,
                        "collapsed_height": collapsed_h,
                        "marquee_overflow_on": bool(marquee_overflow_on),
                        "marquee_overflow_off": bool(marquee_overflow_off),
                        "hidden_in_tray": hidden_in_tray,
                        "still_hidden_after_update": still_hidden_after_update,
                        "restored_visible": restored_visible,
                        "tray_auto_expanded_visible": tray_auto_expanded_visible,
                        "focus_not_stolen": focus_not_stolen,
                        "tray_auto_returned_hidden": tray_auto_returned_hidden,
                    }, ensure_ascii=False))
                except Exception as exc:
                    print(json.dumps({"smoke_test_ok": False, "error": repr(exc)}, ensure_ascii=False))
                finally:
                    self.close_app()

            threading.Thread(target=_verify_and_close, daemon=True).start()


def main():
    parser = argparse.ArgumentParser(description="門診助手")
    parser.add_argument("--smoke-test", action="store_true", help="啟動視窗驗證 JS 後自動關閉")
    args = parser.parse_args()

    ensure_dpi_aware()
    visw_dir = resolve_visw_dir()
    ctrl = ClinicAssistantController(visw_dir, smoke_test=args.smoke_test)
    ctrl._load_ui_prefs()

    x, y, w, h = ctrl._compute_target_rect(collapsed=True)

    index_url = (UI_DIR / "index.html").resolve().as_uri()
    api = JsApi(ctrl)
    window = webview.create_window(
        title=WINDOW_TITLE,
        url=index_url,
        js_api=api,
        width=w,
        height=h,
        min_size=(140, 28),
        x=x,
        y=y,
        frameless=True,
        easy_drag=False,
        on_top=True,
        resizable=False,
        background_color="#f1f4ef",
    )
    ctrl.window = window
    window.events.loaded += ctrl.on_loaded

    def _on_closed():
        ctrl._stop_event.set()
        ctrl._dispose_tray()

    window.events.closed += _on_closed

    if not args.smoke_test:
        threading.Thread(target=ctrl.poll_loop, daemon=True).start()

    icon_arg = str(ICON_PATH) if ICON_PATH.exists() else None
    webview.start(gui="edgechromium", icon=icon_arg, debug=False)


if __name__ == "__main__":
    main()
