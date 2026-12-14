from __future__ import annotations

import sys
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter


class WindowsGlobalHotkey(QAbstractNativeEventFilter):
    """Register F10/F11 with RegisterHotKey and capture reserved F12 safely.

    Windows reserves F12 for debuggers, so RegisterHotKey cannot reliably own
    it. F12 is handled with a narrow WH_KEYBOARD_LL hook instead. The hook
    consumes only F12 while this app is running and leaves all other keys
    untouched. If installing the hook fails, AppController provides an
    application-focused QShortcut fallback.
    """

    WM_HOTKEY = 0x0312
    MOD_NOREPEAT = 0x4000
    WH_KEYBOARD_LL = 13
    HC_ACTION = 0
    WM_KEYDOWN = 0x0100
    WM_KEYUP = 0x0101
    WM_SYSKEYDOWN = 0x0104
    WM_SYSKEYUP = 0x0105
    VK_F12 = 0x7B

    HOTKEYS = {
        "F10": (0x4754, 0x79),
        "F11": (0x4755, 0x7A),
        # F12 is intentionally absent: Windows reserves it for debuggers.
    }
    STATUS_KEYS = ("F10", "F11", "F12")

    def __init__(self, app, callbacks: dict[str, Callable[[], None]] | Callable[[], None]) -> None:
        super().__init__()
        self.app = app
        self.callbacks = {"F10": callbacks} if callable(callbacks) else dict(callbacks)
        self._registered_keys: dict[str, int] = {}
        self._native_hotkey_ids: dict[str, int] = {}
        self._registered = False
        self._user32 = None
        self._hook_handle = None
        self._hook_proc = None  # Keep the ctypes callback alive for as long as the hook is active.
        self._keyboard_struct = None
        self._f12_is_down = False

    @property
    def registered_keys(self) -> dict[str, bool]:
        return {key: key in self._registered_keys for key in self.STATUS_KEYS}

    def status(self) -> dict[str, bool]:
        return self.registered_keys.copy()

    def register(self) -> bool:
        if sys.platform != "win32":
            return False
        try:
            import ctypes
            self._user32 = ctypes.windll.user32
            for key, (hotkey_id, virtual_key) in self.HOTKEYS.items():
                if key not in self.callbacks:
                    continue
                try:
                    registered = bool(
                        self._user32.RegisterHotKey(
                            None, hotkey_id, self.MOD_NOREPEAT, virtual_key
                        )
                    )
                except Exception:
                    registered = False
                if registered:
                    self._registered_keys[key] = hotkey_id
                    self._native_hotkey_ids[key] = hotkey_id

            if "F12" in self.callbacks and self._register_f12_hook():
                # This is a global keyboard hook, not a RegisterHotKey id.
                self._registered_keys["F12"] = self.VK_F12

            if self._native_hotkey_ids:
                self.app.installNativeEventFilter(self)
                self._registered = True
            return "F10" in self._registered_keys
        except Exception:
            self._cleanup_native_resources()
            self._registered = False
            self._registered_keys.clear()
            self._native_hotkey_ids.clear()
            return False

    def _register_f12_hook(self) -> bool:
        """Install a low-level hook for F12, which RegisterHotKey cannot own."""
        try:
            import ctypes
            from ctypes import wintypes

            class KBDLLHOOKSTRUCT(ctypes.Structure):
                _fields_ = [
                    ("vkCode", wintypes.DWORD),
                    ("scanCode", wintypes.DWORD),
                    ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t),
                ]

            hook_proc_type = ctypes.WINFUNCTYPE(
                ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t
            )
            kernel32 = ctypes.windll.kernel32
            user32 = self._user32 or ctypes.windll.user32
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = ctypes.c_void_p
            user32.SetWindowsHookExW.argtypes = [
                ctypes.c_int, hook_proc_type, ctypes.c_void_p, wintypes.DWORD
            ]
            user32.SetWindowsHookExW.restype = ctypes.c_void_p
            user32.CallNextHookEx.argtypes = [
                ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t
            ]
            user32.CallNextHookEx.restype = ctypes.c_ssize_t
            user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
            user32.UnhookWindowsHookEx.restype = wintypes.BOOL

            self._keyboard_struct = KBDLLHOOKSTRUCT
            self._hook_proc = hook_proc_type(self._low_level_keyboard_proc)
            module_handle = kernel32.GetModuleHandleW(None)
            self._hook_handle = user32.SetWindowsHookExW(
                self.WH_KEYBOARD_LL, self._hook_proc, module_handle, 0
            )
            if not self._hook_handle:
                self._hook_proc = None
                self._keyboard_struct = None
                return False
            return True
        except Exception:
            self._hook_handle = None
            self._hook_proc = None
            self._keyboard_struct = None
            return False

    def _low_level_keyboard_proc(self, code, w_param, l_param):
        """Dispatch F12 once per key press; pass every other key to Windows."""
        if code >= self.HC_ACTION:
            try:
                message = int(w_param)
                keyboard = self._keyboard_struct.from_address(int(l_param))
                if int(keyboard.vkCode) == self.VK_F12:
                    if message in (self.WM_KEYDOWN, self.WM_SYSKEYDOWN):
                        if not self._f12_is_down:
                            self._f12_is_down = True
                            callback = self.callbacks.get("F12")
                            if callback is not None:
                                callback()
                        # Handle the reserved key here so the selected game or
                        # desktop app does not also receive the region-selection key.
                        return 1
                    if message in (self.WM_KEYUP, self.WM_SYSKEYUP):
                        self._f12_is_down = False
                        return 1
            except Exception:
                # Never let a Python exception escape a native Windows callback.
                pass
        if self._user32 is not None:
            try:
                return self._user32.CallNextHookEx(self._hook_handle, code, w_param, l_param)
            except Exception:
                pass
        return 0

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        if not self._registered or sys.platform != "win32":
            return False, 0
        try:
            import ctypes
            from ctypes import wintypes
            if int(message) == 0:
                return False, 0
            native_message = wintypes.MSG.from_address(int(message))
            if native_message.message == self.WM_HOTKEY:
                hotkey_id = int(native_message.wParam)
                for key, registered_id in self._native_hotkey_ids.items():
                    if hotkey_id == registered_id:
                        callback = self.callbacks.get(key)
                        if callback is not None:
                            callback()
                        return True, 0
        except Exception:
            return False, 0
        return False, 0

    def _cleanup_native_resources(self) -> None:
        if self._user32 is not None:
            if self._hook_handle:
                try:
                    self._user32.UnhookWindowsHookEx(self._hook_handle)
                except Exception:
                    pass
            for hotkey_id in tuple(self._native_hotkey_ids.values()):
                try:
                    self._user32.UnregisterHotKey(None, hotkey_id)
                except Exception:
                    pass
        self._hook_handle = None
        self._hook_proc = None
        self._keyboard_struct = None
        self._f12_is_down = False
        self._registered_keys.clear()
        self._native_hotkey_ids.clear()
        self._user32 = None

    def unregister(self) -> None:
        if self._registered:
            try:
                self.app.removeNativeEventFilter(self)
            except Exception:
                pass
        self._registered = False
        self._cleanup_native_resources()
