import ctypes
import ctypes.wintypes
import os
import time
import threading
import urllib.request
import uvicorn
import webview
from app import app, APP_DATA_DIR, resource_path, close_discord_rpc

try:
    import pystray
    from PIL import Image, ImageDraw
except Exception:
    pystray = None
    Image = None

HOST = "127.0.0.1"
PORT = 18765


def run_server():
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")


def wait_for_server(timeout: float = 10.0):
    deadline = time.time() + timeout
    url = f"http://{HOST}:{PORT}/api/integrations"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5):
                return
        except Exception:
            time.sleep(0.15)


def load_tray_image():
    ico_path = resource_path("dusk.ico")
    if os.path.exists(ico_path):
        try:
            return Image.open(ico_path)
        except Exception:
            pass

    img = Image.new("RGBA", (64, 64), (5, 6, 8, 255))
    draw = ImageDraw.Draw(img)
    draw.ellipse((14, 14, 50, 50), fill=(251, 191, 36, 255))
    draw.ellipse((24, 10, 56, 42), fill=(5, 6, 8, 255))
    return img


WM_HOTKEY = 0x0312
WM_RELOAD_HOTKEYS = 0x0401
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

VK_MAP = {
    "Space": 0x20, "ArrowLeft": 0x25, "ArrowUp": 0x26,
    "ArrowRight": 0x27, "ArrowDown": 0x28,
    "Equal": 0xBB, "Minus": 0xBD,
}

GLOBAL_ACTIONS = {
    "playPause": "togglePlay()",
    "nextTrack": "nextTrack()",
    "prevTrack": "prevTrack()",
    "volUp": "changeVolume(0.1)",
    "volDown": "changeVolume(-0.1)",
    "mute": "toggleMute()",
}


def parse_hotkey_combo(combo: str):
    if not combo:
        return None
    mods = MOD_NOREPEAT
    vk = None
    for part in combo.split("+"):
        p = part.strip()
        if p == "Ctrl":
            mods |= MOD_CONTROL
        elif p == "Alt":
            mods |= MOD_ALT
        elif p == "Shift":
            mods |= MOD_SHIFT
        elif p in VK_MAP:
            vk = VK_MAP[p]
        elif p.startswith("Key") and len(p) == 4:
            vk = ord(p[3].upper())
        elif p.startswith("Digit") and len(p) == 6:
            vk = ord(p[5])
        elif p.startswith("F") and p[1:].isdigit():
            num = int(p[1:])
            if 1 <= num <= 12:
                vk = 0x6F + num
    if vk is None or mods == MOD_NOREPEAT:
        return None
    return mods, vk


class WindowAPI:
    def __init__(self):
        self.window = None
        self.tray = None
        self._maximized = False
        self._normal_rect = None
        self._normal_style = None
        self._mini_mode = False
        self._mini_pinned = True
        self._hk_thread_id = None
        self._hk_enabled = True
        self._hk_bindings = {
            "playPause": "Ctrl+Alt+Space",
            "nextTrack": "Ctrl+Alt+ArrowRight",
            "prevTrack": "Ctrl+Alt+ArrowLeft",
            "volUp": "Ctrl+Alt+ArrowUp",
            "volDown": "Ctrl+Alt+ArrowDown",
            "mute": "Ctrl+Alt+KeyM",
        }

    def set_global_hotkeys(self, enabled: bool, bindings: dict):
        self._hk_enabled = bool(enabled)
        self._hk_bindings = dict(bindings or {})
        if self._hk_thread_id:
            ctypes.windll.user32.PostThreadMessageW(
                self._hk_thread_id, WM_RELOAD_HOTKEYS, 0, 0
            )
        return True

    def toggle_mini_mode(self, enable: bool, pinned: bool = True, pos=None):
        enable = bool(enable)
        self._mini_pinned = bool(pinned)
        if enable == self._mini_mode:
            return self._mini_mode
        self._mini_mode = enable

        def _apply():
            user32 = ctypes.windll.user32
            user32.FindWindowW.restype = ctypes.wintypes.HWND
            user32.SetWindowPos.argtypes = [
                ctypes.wintypes.HWND, ctypes.c_void_p,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint
            ]
            hwnd = user32.FindWindowW(None, "Dusk")
            if not hwnd:
                return

            GWL_STYLE = -16
            WS_CAPTION = 0x00C00000
            WS_THICKFRAME = 0x00040000
            SWP_FRAMECHANGED = 0x0020
            SWP_SHOWWINDOW = 0x0040

            try:
                scale = user32.GetDpiForWindow(hwnd) / 96.0
            except Exception:
                scale = 1.0

            if enable:
                if user32.IsZoomed(hwnd):
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                rect = ctypes.wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                self._normal_rect = (
                    rect.left, rect.top,
                    max(920, rect.right - rect.left),
                    max(620, rect.bottom - rect.top)
                )
                style = user32.GetWindowLongW(hwnd, GWL_STYLE)
                self._normal_style = style
                user32.SetWindowLongW(hwnd, GWL_STYLE, style & ~(WS_CAPTION | WS_THICKFRAME))
                w, h = int(390 * scale), int(84 * scale)
                if isinstance(pos, (list, tuple)) and len(pos) == 2:
                    mx, my = int(pos[0]), int(pos[1])
                else:
                    mx, my = rect.left, rect.top
                z_order = ctypes.c_void_p(-1 if self._mini_pinned else -2)
                user32.SetWindowPos(hwnd, z_order, mx, my, w, h, SWP_FRAMECHANGED | SWP_SHOWWINDOW)
                try:
                    corner = ctypes.c_int(2)
                    ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))
                except Exception:
                    pass
            else:
                if self._normal_style is not None:
                    user32.SetWindowLongW(hwnd, GWL_STYLE, self._normal_style)
                x, y, w, h = self._normal_rect or (120, 120, 1320, 840)
                user32.SetWindowPos(hwnd, ctypes.c_void_p(-2), x, y, w, h, SWP_FRAMECHANGED | SWP_SHOWWINDOW)
                try:
                    dark = ctypes.c_int(1)
                    ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
                except Exception:
                    pass

        threading.Thread(target=_apply, daemon=True).start()
        return self._mini_mode

    def set_mini_pinned(self, pinned: bool):
        self._mini_pinned = bool(pinned)

        def _pin():
            user32 = ctypes.windll.user32
            user32.FindWindowW.restype = ctypes.wintypes.HWND
            user32.SetWindowPos.argtypes = [
                ctypes.wintypes.HWND, ctypes.c_void_p,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint
            ]
            hwnd = user32.FindWindowW(None, "Dusk")
            if hwnd and self._mini_mode:
                z_order = ctypes.c_void_p(-1 if self._mini_pinned else -2)
                user32.SetWindowPos(hwnd, z_order, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

        threading.Thread(target=_pin, daemon=True).start()
        return self._mini_pinned

    def start_drag(self):
        def _drag():
            user32 = ctypes.windll.user32
            user32.FindWindowW.restype = ctypes.wintypes.HWND
            hwnd = user32.FindWindowW(None, "Dusk")
            if not hwnd:
                return
            pt = ctypes.wintypes.POINT()
            rect = ctypes.wintypes.RECT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            ox, oy = pt.x - rect.left, pt.y - rect.top
            SWP_FLAGS = 0x0001 | 0x0004 | 0x0010  # NOSIZE | NOZORDER | NOACTIVATE
            while user32.GetAsyncKeyState(0x01) & 0x8000:
                user32.GetCursorPos(ctypes.byref(pt))
                user32.SetWindowPos(hwnd, None, pt.x - ox, pt.y - oy, 0, 0, SWP_FLAGS)
                time.sleep(0.008)
            if self._mini_mode and self.window:
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                try:
                    self.window.evaluate_js(f"saveMiniPos({rect.left}, {rect.top})")
                except Exception:
                    pass

        threading.Thread(target=_drag, daemon=True).start()
        return True
    
    def minimize(self):
        if self.window:
            self.window.minimize()

    def toggle_maximize(self):
        if not self.window:
            return False
        if self._maximized:
            self.window.restore()
            self._maximized = False
        else:
            self.window.maximize()
            self._maximized = True
        return self._maximized

    def show_window(self):
        if self.window:
            self.window.show()
            try:
                self.window.restore()
            except Exception:
                pass

    def close_window(self, minimize_to_tray: bool = True):
        if minimize_to_tray and self.tray is not None and self.window:
            self.window.hide()
            return
        self.quit_app()

    def quit_app(self):
        close_discord_rpc()
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        if self.window:
            try:
                self.window.destroy()
            except Exception:
                pass
        os._exit(0)


def start_tray(api: WindowAPI):
    if pystray is None or Image is None:
        return

    def on_open(icon, item):
        api.show_window()

    def on_play_pause(icon, item):
        if api.window:
            try:
                api.window.evaluate_js("togglePlay()")
            except Exception:
                pass

    def on_next(icon, item):
        if api.window:
            try:
                api.window.evaluate_js("nextTrack()")
            except Exception:
                pass

    def on_quit(icon, item):
        api.quit_app()

    menu = pystray.Menu(
        pystray.MenuItem("Открыть Dusk", on_open, default=True),
        pystray.MenuItem("Пауза / Продолжить", on_play_pause),
        pystray.MenuItem("Следующий трек", on_next),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Выход", on_quit),
    )
    tray = pystray.Icon("Dusk", load_tray_image(), "Dusk", menu)
    api.tray = tray
    tray.run()


if __name__ == "__main__":
    server_thread = threading.Thread(target=run_server, daemon=True)
    server_thread.start()
    wait_for_server()

    storage_dir = os.path.join(APP_DATA_DIR, "storage")
    os.makedirs(storage_dir, exist_ok=True)

    api = WindowAPI()
    window = webview.create_window(
        title="Dusk",
        url=f"http://{HOST}:{PORT}",
        width=1320,
        height=840,
        min_size=(340, 80),
        background_color="#090a0f",
        js_api=api,
    )
    api.window = window

def on_closing():
    if api.tray is not None:
        window.hide()
        return False

window.events.closing += on_closing

def apply_dark_titlebar():
    time.sleep(0.3)
    hwnd = ctypes.windll.user32.FindWindowW(None, "Dusk")
    if hwnd:
        val = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))

tray_thread = threading.Thread(target=start_tray, args=(api,), daemon=True)
tray_thread.start()
def hotkey_loop(api_obj: WindowAPI):
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    msg = ctypes.wintypes.MSG()
    user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
    api_obj._hk_thread_id = kernel32.GetCurrentThreadId()
    id_to_js = {}

    def reload_all():
        for hk_id in list(id_to_js.keys()):
            user32.UnregisterHotKey(None, hk_id)
        id_to_js.clear()
        if not api_obj._hk_enabled:
            return
        hk_id = 1
        for action, combo in api_obj._hk_bindings.items():
            js_code = GLOBAL_ACTIONS.get(action)
            parsed = parse_hotkey_combo(combo)
            if js_code and parsed:
                mods, vk = parsed
                if user32.RegisterHotKey(None, hk_id, mods, vk):
                    id_to_js[hk_id] = js_code
                    hk_id += 1

    reload_all()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_RELOAD_HOTKEYS:
            reload_all()
        elif msg.message == WM_HOTKEY:
            js_code = id_to_js.get(msg.wParam)
            if js_code and api_obj.window:
                try:
                    api_obj.window.evaluate_js(js_code)
                except Exception:
                    pass

hk_thread = threading.Thread(target=hotkey_loop, args=(api,), daemon=True)
hk_thread.start()

webview.start(apply_dark_titlebar, private_mode=False, storage_path=storage_dir)