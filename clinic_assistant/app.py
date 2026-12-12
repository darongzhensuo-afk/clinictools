import argparse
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
import win32con

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.config import POLL_INTERVAL_SEC, UI_DIR, resolve_visw_dir  # noqa: E402
from core.dbf_store import DbfStore  # noqa: E402
from core.patient_context import build_patient_context  # noqa: E402
from core.wht_tracker import WhtTracker, ensure_dpi_aware  # noqa: E402
from modules import get_registered_modules  # noqa: E402

EXPANDED_SIZE = (420, 680)
COLLAPSED_SIZE = (240, 46)
EDGE_MARGIN = 12

REASON_ZH = {
    "no_chart_window_visible": "目前處於候診清單或未開啟看診視窗，已清空上一位資料。",
    "multiple_chart_windows_visible": "偵測到多個看診視窗同時顯示，為避免誤判已暫停帶入。",
    "capture_failed": "暫時無法擷取展望視窗畫面，請確認視窗未被遮蔽或最小化。",
    "insufficient_ui_anchors": "畫面表頭不符合展望看診視窗格式，已清空上一位資料。",
    "no_verified_patient": "表頭病歷號與姓名／基本資料未能通過三重核對，已清空資料。",
    "ambiguous_multiple_patients": "表頭同時辨識到多筆相符病歷，已清空資料。",
    "ocr_engine_unavailable": "Windows 繁體中文 OCR 引擎無法啟動。",
}


def get_work_area() -> tuple[int, int, int, int]:
    try:
        mon = win32api.MonitorFromPoint((0, 0), win32con.MONITOR_DEFAULTTOPRIMARY)
        info = win32api.GetMonitorInfo(mon)
        return info["Work"]
    except Exception:
        return (0, 0, 1920, 1032)


class JsApi:
    """Clean JS bridge without exposing internal webview.Window references."""

    def __init__(self, ctrl: "ClinicAssistantController"):
        self._ctrl = ctrl

    def get_initial_state(self):
        return self._ctrl.get_initial_state()

    def set_collapsed(self, collapsed: bool):
        self._ctrl.set_collapsed(collapsed)

    def toggle_collapse(self):
        self._ctrl.toggle_collapse()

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
        self._is_collapsed = False
        self.window: webview.Window | None = None
        self._last_eval_key = None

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
        eval_key = ("confirmed", cid, sigs)
        if eval_key == self._last_eval_key:
            return False, self._current_payload

        ctx = build_patient_context(self.store, cid)
        if ctx is None:
            return False, self._current_payload

        mod_results = {}
        for mod in self.registry["modules"]:
            mod_results[mod.module_id] = mod.evaluate(ctx)

        payload = {
            "status": "confirmed",
            "session_token": self._session_token(cid),
            "demographics": {
                "gender": ctx["demographics"]["gender"],
                "gender_label": ctx["demographics"]["gender_label"],
                "age": ctx["demographics"]["age"],
            },
            "modules": mod_results,
        }
        self._last_eval_key = eval_key
        with self._state_lock:
            self._current_payload = payload
        return True, payload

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
            except Exception:
                pass
            if self._stop_event.wait(POLL_INTERVAL_SEC):
                break
        self.tracker.close()

    def get_initial_state(self):
        with self._state_lock:
            return self._current_payload

    def set_collapsed(self, collapsed: bool):
        collapsed = bool(collapsed)
        if self.window is None or collapsed == self._is_collapsed:
            return
        self._is_collapsed = collapsed
        w, h = COLLAPSED_SIZE if collapsed else EXPANDED_SIZE
        _, _, wr, wb = get_work_area()
        x = max(0, wr - w - EDGE_MARGIN)
        y = max(0, wb - h - EDGE_MARGIN)
        try:
            self.window.resize(w, h)
            self.window.move(x, y)
        except Exception:
            pass

    def toggle_collapse(self):
        self.set_collapsed(not self._is_collapsed)

    def close_app(self):
        self._stop_event.set()
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass

    def on_loaded(self):
        self._loaded_event.set()
        if self.smoke_test:
            def _verify_and_close():
                time.sleep(0.5)
                try:
                    ok = self.window.evaluate_js(
                        "Boolean(window.LipidRules && typeof window.LipidRules.evaluateAll === 'function' && typeof window.onClinicStateUpdate === 'function')"
                    )
                    self.set_collapsed(True)
                    time.sleep(0.2)
                    self.set_collapsed(False)
                    print(json.dumps({"smoke_test_ok": bool(ok)}, ensure_ascii=False))
                except Exception as exc:
                    print(json.dumps({"smoke_test_ok": False, "error": repr(exc)}, ensure_ascii=False))
                finally:
                    self.close_app()

            threading.Thread(target=_verify_and_close, daemon=True).start()


def main():
    parser = argparse.ArgumentParser(description="大容診所跟診輔助程式")
    parser.add_argument("--smoke-test", action="store_true", help="啟動視窗驗證 JS 後自動關閉")
    args = parser.parse_args()

    ensure_dpi_aware()
    visw_dir = resolve_visw_dir()
    ctrl = ClinicAssistantController(visw_dir, smoke_test=args.smoke_test)

    _, _, wr, wb = get_work_area()
    w, h = EXPANDED_SIZE
    x = max(0, wr - w - EDGE_MARGIN)
    y = max(0, wb - h - EDGE_MARGIN)

    index_url = (UI_DIR / "index.html").resolve().as_uri()
    api = JsApi(ctrl)
    window = webview.create_window(
        title="大容診所｜健保跟診輔助",
        url=index_url,
        js_api=api,
        width=w,
        height=h,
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
    window.events.closed += lambda: ctrl._stop_event.set()

    if not args.smoke_test:
        threading.Thread(target=ctrl.poll_loop, daemon=True).start()

    webview.start(gui="edgechromium", debug=False)


if __name__ == "__main__":
    main()
