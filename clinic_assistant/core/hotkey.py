import ctypes
from ctypes import wintypes
import threading
import time

MOD_ALT = 0x0001
MOD_NOREPEAT = 0x4000
VK_SPACE = 0x20
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
PM_NOREMOVE = 0x0000

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

_user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_user32.RegisterHotKey.restype = wintypes.BOOL

_user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.UnregisterHotKey.restype = wintypes.BOOL

_user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_user32.GetMessageW.restype = ctypes.c_int

_user32.PeekMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
    wintypes.UINT,
]
_user32.PeekMessageW.restype = wintypes.BOOL

_user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.PostThreadMessageW.restype = wintypes.BOOL

_kernel32.GetCurrentThreadId.argtypes = []
_kernel32.GetCurrentThreadId.restype = wintypes.DWORD

_kernel32.GetLastError.argtypes = []
_kernel32.GetLastError.restype = wintypes.DWORD


class GlobalHotkeyManager:
    """Lightweight Win32 RegisterHotKey listener (no keyboard hooks, zero idle CPU)."""

    def __init__(
        self,
        modifiers: int,
        vk: int,
        on_trigger,
        hotkey_id: int = 1,
        min_interval_sec: float = 0.12,
    ):
        self._modifiers = int(modifiers)
        self._vk = int(vk)
        self._on_trigger = on_trigger
        self._hotkey_id = int(hotkey_id)
        self._min_interval_sec = float(min_interval_sec)

        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._registered = False
        self._last_error = 0
        self._last_trigger = 0.0
        self._stopping = False

    @property
    def registered(self) -> bool:
        return self._registered

    @property
    def last_error(self) -> int:
        return self._last_error

    @property
    def thread_id(self) -> int | None:
        return self._thread_id

    def _run_loop(self, ready_event: threading.Event):
        msg = wintypes.MSG()
        # Force creation of the thread message queue before RegisterHotKey / PostThreadMessageW.
        _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_NOREMOVE)
        tid = int(_kernel32.GetCurrentThreadId())
        with self._lock:
            self._thread_id = tid

        reg_ok = bool(_user32.RegisterHotKey(None, self._hotkey_id, self._modifiers, self._vk))
        if reg_ok:
            self._registered = True
            self._last_error = 0
        else:
            self._registered = False
            self._last_error = int(_kernel32.GetLastError())

        ready_event.set()
        if not reg_ok:
            with self._lock:
                self._thread_id = None
            return

        try:
            while True:
                ret = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == WM_HOTKEY and msg.wParam == self._hotkey_id:
                    now = time.monotonic()
                    if now - self._last_trigger >= self._min_interval_sec:
                        self._last_trigger = now
                        cb = self._on_trigger
                        if callable(cb):
                            threading.Thread(target=cb, daemon=True).start()
        finally:
            try:
                _user32.UnregisterHotKey(None, self._hotkey_id)
            except Exception:
                pass
            with self._lock:
                self._registered = False
                self._thread_id = None

    def start(self, timeout: float = 2.0) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self._registered
            self._stopping = False
            self._registered = False
            self._last_error = 0
            ready_event = threading.Event()
            t = threading.Thread(target=self._run_loop, args=(ready_event,), daemon=True)
            self._thread = t
        t.start()
        ready_event.wait(timeout=timeout)
        return self._registered

    def trigger_for_test(self) -> bool:
        with self._lock:
            tid = self._thread_id
            reg = self._registered
        if not tid or not reg:
            return False
        return bool(_user32.PostThreadMessageW(tid, WM_HOTKEY, self._hotkey_id, 0))

    def stop(self, timeout: float = 2.0):
        with self._lock:
            if self._stopping:
                t = self._thread
                tid = self._thread_id
            else:
                self._stopping = True
                t = self._thread
                tid = self._thread_id
        if tid:
            try:
                _user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        if t is not None and t is not threading.current_thread():
            t.join(timeout=timeout)
        with self._lock:
            self._thread = None
            self._stopping = False
