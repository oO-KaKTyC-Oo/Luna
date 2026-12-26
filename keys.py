import ctypes as c
import threading
from ctypes import wintypes as w

from PySide6.QtCore import QObject, Signal

user = c.WinDLL("user32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
ptr = c.c_void_p
callback = c.WINFUNCTYPE(c.c_ssize_t, c.c_int, w.WPARAM, w.LPARAM)
user.SetWindowsHookExW.argtypes = [c.c_int, callback, ptr, w.DWORD]
user.SetWindowsHookExW.restype = ptr
user.CallNextHookEx.argtypes = [ptr, c.c_int, w.WPARAM, w.LPARAM]
user.CallNextHookEx.restype = c.c_ssize_t
user.UnhookWindowsHookEx.argtypes = [ptr]
kernel.GetModuleHandleW.restype = ptr
MOD = {
    160: "Shift",
    161: "Shift",
    162: "Ctrl",
    163: "Ctrl",
    164: "Alt",
    165: "Alt",
    91: "Win",
    92: "Win",
}
ORDER = ["Ctrl", "Alt", "Shift", "Win"]


def label(keys):
    if len(keys) == 1 and keys[0] in MOD:
        k = keys[0]
        return ("Правый " if k in (161, 163, 165, 92) else "Левый ") + MOD[k]
    names = []
    for key in keys:
        if isinstance(key, str):
            names.append(key)
        elif 112 <= key <= 135:
            names.append("F" + str(key - 111))
        elif 48 <= key <= 57 or 65 <= key <= 90:
            names.append(chr(key))
        else:
            buf = c.create_unicode_buffer(80)
            user.GetKeyNameTextW(user.MapVirtualKeyW(key, 4) << 16, buf, 80)
            names.append(buf.value or str(key))
    return " + ".join(names)


class Hook(QObject):
    fired = Signal()
    recorded = Signal(tuple)
    failed = Signal()

    def __init__(self, keys):
        super().__init__()
        self.keys = keys
        self.recording = False
        self.down = set()
        self.pending = None
        self.blocked = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        self.tid = kernel.GetCurrentThreadId()
        self.proc = callback(self.dispatch)
        handle = user.SetWindowsHookExW(13, self.proc, kernel.GetModuleHandleW(None), 0)
        if not handle:
            self.failed.emit()
            return
        msg = w.MSG()
        while user.GetMessageW(c.byref(msg), None, 0, 0) > 0:
            user.TranslateMessage(c.byref(msg))
            user.DispatchMessageW(c.byref(msg))
        user.UnhookWindowsHookEx(handle)

    def dispatch(self, code, msg, addr):
        if code == 0 and self.handle(
            c.c_uint.from_address(addr).value, msg in (256, 260)
        ):
            return 1
        return user.CallNextHookEx(None, code, msg, addr)

    def handle(self, k, pressed):
        if not pressed:
            self.down.discard(k)
            if self.blocked == k:
                self.blocked = None
                return True
            if self.pending == k:
                self.pending = None
                self.trigger((k,))
            return False
        if k in self.down:
            return self.blocked == k
        self.pending = None
        mods = [m for m in ORDER if any(MOD.get(i) == m for i in self.down)]
        self.down.add(k)
        if k in MOD:
            if len(self.down) == 1 and (self.recording or (k,) == self.keys):
                self.pending = k
            return False
        keys = (*mods, k)
        if self.recording or keys == self.keys:
            self.blocked = k
            self.trigger(keys)
            return True
        return False

    def trigger(self, keys):
        if self.recording:
            self.recording = False
            self.recorded.emit(keys)
        elif keys == self.keys:
            self.fired.emit()

    def close(self):
        if hasattr(self, "tid"):
            user.PostThreadMessageW(self.tid, 18, 0, 0)
            self.thread.join(0.5)
