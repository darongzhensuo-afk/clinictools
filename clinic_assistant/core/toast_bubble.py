import ctypes
import threading
import time
import win32api
import win32con
import win32gui


_user32 = ctypes.windll.user32
_gdi32 = ctypes.windll.gdi32
_GWL_EXSTYLE = -20
_WS_EX_TOPMOST = 0x00000008
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_SW_SHOWNOACTIVATE = 4


def _work_area() -> tuple[int, int, int, int]:
    try:
        mon = win32api.MonitorFromPoint((0, 0), win32con.MONITOR_DEFAULTTOPRIMARY)
        return win32api.GetMonitorInfo(mon)["Work"]
    except Exception:
        return (0, 0, 1920, 1032)


class ToastBubbleManager:
    """Non-focus-stealing semi-transparent WinForms overlay bubble with smooth fade."""

    WIDTH = 480
    HEIGHT = 122
    TARGET_OPACITY = 0.72
    HOVER_OPACITY = 0.92
    FADE_IN_MS = 260
    FADE_OUT_MS = 420
    LEAVE_HOLD_MS = 3000
    TICK_MS = 25

    def __init__(self, run_on_ui, on_click=None):
        self._run_on_ui = run_on_ui
        self._on_click = on_click
        self._lock = threading.Lock()
        self._form = None
        self._timer = None
        self._strip = None
        self._lbl_title = None
        self._lbl_body = None
        self._lbl_hint = None
        self._hwnd: int | None = None
        self._disposed = False

        self._phase = "idle"  # "idle" | "fade_in" | "hold" | "fade_out"
        self._phase_start = 0.0
        self._hold_ms = 5000
        self._fade_start_opacity = 0.0
        self._current_opacity = 0.0
        self._was_hovered = False

    def _ensure_form_on_ui(self) -> bool:
        if self._disposed:
            return False
        if self._form is not None:
            try:
                if not self._form.IsDisposed:
                    return True
            except Exception:
                pass
            self._form = None
            self._hwnd = None

        try:
            import clr
            clr.AddReference("System.Windows.Forms")
            clr.AddReference("System.Drawing")
            import System.Windows.Forms as WF
            from System.Drawing import Color, Font, FontStyle, Point, Size

            form = WF.Form()
            form.FormBorderStyle = getattr(WF.FormBorderStyle, "None")
            form.ShowInTaskbar = False
            form.TopMost = True
            form.StartPosition = WF.FormStartPosition.Manual
            form.Opacity = 0.0
            form.BackColor = Color.FromArgb(24, 56, 52)
            form.Size = Size(self.WIDTH, self.HEIGHT)
            form.Cursor = WF.Cursors.Hand

            strip = WF.Panel()
            strip.Location = Point(0, 0)
            strip.Size = Size(8, self.HEIGHT)
            strip.BackColor = Color.FromArgb(94, 230, 160)

            lbl_title = WF.Label()
            lbl_title.Location = Point(18, 12)
            lbl_title.Size = Size(self.WIDTH - 108, 30)
            lbl_title.Font = Font("Microsoft JhengHei", 14.0, FontStyle.Bold)
            lbl_title.ForeColor = Color.FromArgb(140, 240, 194)
            lbl_title.BackColor = Color.Transparent

            lbl_hint = WF.Label()
            lbl_hint.Location = Point(self.WIDTH - 82, 16)
            lbl_hint.Size = Size(70, 22)
            lbl_hint.Font = Font("Microsoft JhengHei", 10.0, FontStyle.Regular)
            lbl_hint.ForeColor = Color.FromArgb(158, 196, 186)
            lbl_hint.Text = "點此展開"
            lbl_hint.BackColor = Color.Transparent

            lbl_body = WF.Label()
            lbl_body.Location = Point(18, 46)
            lbl_body.Size = Size(self.WIDTH - 32, 68)
            lbl_body.Font = Font("Microsoft JhengHei", 12.5, FontStyle.Regular)
            lbl_body.ForeColor = Color.FromArgb(255, 254, 250)
            lbl_body.BackColor = Color.Transparent

            def _clicked(_sender, _args):
                self._hide_immediate_on_ui()
                if callable(self._on_click):
                    threading.Thread(target=self._on_click, daemon=True).start()

            for ctrl in (form, strip, lbl_title, lbl_hint, lbl_body):
                ctrl.Click += _clicked
                if ctrl is not form:
                    form.Controls.Add(ctrl)

            hwnd = form.Handle.ToInt64()
            ex = _user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
            _user32.SetWindowLongW(
                hwnd,
                _GWL_EXSTYLE,
                ex | _WS_EX_NOACTIVATE | _WS_EX_TOOLWINDOW | _WS_EX_TOPMOST,
            )
            rgn = _gdi32.CreateRoundRectRgn(0, 0, self.WIDTH + 1, self.HEIGHT + 1, 16, 16)
            if rgn:
                _user32.SetWindowRgn(hwnd, rgn, True)

            timer = WF.Timer()
            timer.Interval = self.TICK_MS
            timer.Tick += lambda _s, _e: self._on_tick_on_ui()

            self._form = form
            self._timer = timer
            self._strip = strip
            self._lbl_title = lbl_title
            self._lbl_body = lbl_body
            self._lbl_hint = lbl_hint
            self._hwnd = int(hwnd)
            return True
        except Exception:
            return False

    def _set_opacity_on_ui(self, value: float):
        clamped = max(0.0, min(self.HOVER_OPACITY, float(value)))
        self._current_opacity = clamped
        if self._form is not None and not self._form.IsDisposed:
            self._form.Opacity = clamped

    def _is_cursor_over_bubble(self) -> bool:
        hw = self._hwnd
        if not hw:
            return False
        try:
            if not win32gui.IsWindowVisible(hw):
                return False
            l, t, r, b = win32gui.GetWindowRect(hw)
            cx, cy = win32api.GetCursorPos()
            return l <= cx < r and t <= cy < b
        except Exception:
            return False

    def _hide_immediate_on_ui(self):
        try:
            self._phase = "idle"
            self._was_hovered = False
            if self._timer is not None:
                self._timer.Stop()
            self._set_opacity_on_ui(0.0)
            if self._form is not None and not self._form.IsDisposed:
                self._form.Hide()
        except Exception:
            pass

    def _on_tick_on_ui(self):
        if self._form is None or self._form.IsDisposed:
            self._phase = "idle"
            if self._timer is not None:
                self._timer.Stop()
            return
        now = time.monotonic()
        hovered = self._is_cursor_over_bubble()
        try:
            if hovered:
                self._was_hovered = True
                if self._phase == "fade_out":
                    self._phase = "fade_in"
                    self._fade_start_opacity = self._current_opacity
                    self._phase_start = now
                    self._hold_ms = self.LEAVE_HOLD_MS
                elif self._phase == "hold":
                    self._phase_start = now
            elif self._was_hovered:
                self._was_hovered = False
                self._hold_ms = self.LEAVE_HOLD_MS
                if self._phase == "hold":
                    self._phase_start = now

            elapsed_ms = (now - self._phase_start) * 1000.0
            if self._phase == "fade_in":
                p = min(1.0, elapsed_ms / self.FADE_IN_MS)
                eased = 1.0 - (1.0 - p) * (1.0 - p)
                op = self._fade_start_opacity + (self.TARGET_OPACITY - self._fade_start_opacity) * eased
                self._set_opacity_on_ui(op)
                if p >= 1.0:
                    self._phase = "hold"
                    self._phase_start = now
            elif self._phase == "hold":
                if hovered and self._current_opacity < self.HOVER_OPACITY:
                    self._set_opacity_on_ui(min(self.HOVER_OPACITY, self._current_opacity + 0.04))
                elif not hovered and self._current_opacity > self.TARGET_OPACITY:
                    self._set_opacity_on_ui(max(self.TARGET_OPACITY, self._current_opacity - 0.04))
                if not hovered and elapsed_ms >= self._hold_ms:
                    self._phase = "fade_out"
                    self._phase_start = now
                    self._fade_start_opacity = self._current_opacity
            elif self._phase == "fade_out":
                p = min(1.0, elapsed_ms / self.FADE_OUT_MS)
                op = self._fade_start_opacity * (1.0 - p)
                self._set_opacity_on_ui(op)
                if p >= 1.0:
                    self._hide_immediate_on_ui()
            else:
                self._timer.Stop()
        except Exception:
            self._hide_immediate_on_ui()

    def show(
        self,
        title: str,
        body: str,
        duration_ms: int = 5000,
        accent: str = "teal",
        bottom_offset: int = 14,
    ):
        if self._disposed:
            return

        def _do_show():
            if not self._ensure_form_on_ui():
                return
            try:
                from System.Drawing import Color, Point

                if accent == "amber":
                    self._form.BackColor = Color.FromArgb(64, 47, 16)
                    self._strip.BackColor = Color.FromArgb(245, 190, 79)
                    self._lbl_title.ForeColor = Color.FromArgb(255, 224, 138)
                elif accent == "info":
                    self._form.BackColor = Color.FromArgb(24, 48, 66)
                    self._strip.BackColor = Color.FromArgb(120, 214, 240)
                    self._lbl_title.ForeColor = Color.FromArgb(165, 228, 248)
                else:
                    self._form.BackColor = Color.FromArgb(24, 56, 52)
                    self._strip.BackColor = Color.FromArgb(94, 230, 160)
                    self._lbl_title.ForeColor = Color.FromArgb(140, 240, 194)

                self._lbl_title.Text = str(title or "")
                self._lbl_body.Text = str(body or "")

                _, _, wr, wb = _work_area()
                x = max(0, wr - self.WIDTH - 14)
                y = max(0, wb - self.HEIGHT - max(6, int(bottom_offset)))
                self._form.Location = Point(x, y)

                was_visible = self.is_visible() and self._current_opacity > 0.05
                start_op = self._current_opacity if was_visible else 0.0
                self._set_opacity_on_ui(start_op)

                if self._hwnd:
                    _user32.ShowWindow(self._hwnd, _SW_SHOWNOACTIVATE)
                    win32gui.SetWindowPos(
                        self._hwnd,
                        win32con.HWND_TOPMOST,
                        x,
                        y,
                        self.WIDTH,
                        self.HEIGHT,
                        win32con.SWP_NOACTIVATE,
                    )
                else:
                    self._form.Show()

                self._hold_ms = max(400, int(duration_ms))
                self._fade_start_opacity = start_op
                self._was_hovered = self._is_cursor_over_bubble()
                self._phase = "fade_in"
                self._phase_start = time.monotonic()
                self._timer.Start()
            except Exception:
                pass

        self._run_on_ui(_do_show, sync=False)

    def hide(self, immediate: bool = False):
        if self._disposed or self._form is None:
            return
        if immediate:
            self._run_on_ui(self._hide_immediate_on_ui, sync=False)
            return

        def _fade_out():
            if not self.is_visible():
                self._hide_immediate_on_ui()
                return
            if self._phase == "fade_out":
                return
            self._fade_start_opacity = max(0.05, self._current_opacity)
            self._phase = "fade_out"
            self._phase_start = time.monotonic()
            if self._timer is not None:
                self._timer.Start()

        self._run_on_ui(_fade_out, sync=False)

    def is_visible(self) -> bool:
        hw = self._hwnd
        if not hw:
            return False
        try:
            return bool(win32gui.IsWindowVisible(hw))
        except Exception:
            return False

    def get_opacity(self) -> float:
        return float(self._current_opacity)

    def dispose(self):
        with self._lock:
            if self._disposed:
                return
            self._disposed = True
            form = self._form
            timer = self._timer
            self._form = None
            self._timer = None
            self._hwnd = None

        if form is None and timer is None:
            return

        def _cleanup():
            self._phase = "idle"
            if timer is not None:
                try:
                    timer.Stop()
                    timer.Dispose()
                except Exception:
                    pass
            if form is not None:
                try:
                    form.Hide()
                    form.Dispose()
                except Exception:
                    pass

        if not self._run_on_ui(_cleanup, sync=True):
            _cleanup()
