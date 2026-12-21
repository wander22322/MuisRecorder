"""
MuisRecorder - neem je muis op (bewegen, klikken, scrollen) en speel het precies zo af.

Starten:  dubbelklik "Start MuisRecorder.bat"  of  python muisrecorder.py
Sneltoetsen (werken overal, ook als het venster niet actief is):
    F9   opname starten / stoppen
    F10  afspelen starten / stoppen

Alleen Python 3.8+ nodig (standaardbibliotheek, geen pip install).
"""
import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.parse
import urllib.request
from ctypes import wintypes
from tkinter import filedialog, messagebox, ttk

if sys.platform != "win32":
    sys.exit("MuisRecorder werkt alleen op Windows.")

VERSION = "1.6.0"
APP_DIR = os.path.dirname(os.path.abspath(__file__))
# Waar nieuwe versies vandaan komen (GitHub-repository)
UPDATE_REPO = os.environ.get("MUISRECORDER_REPO", "wander22322/MuisRecorder")
UPDATE_BASE = os.environ.get("MUISRECORDER_UPDATE_URL",
                             f"https://api.github.com/repos/{UPDATE_REPO}/contents/")
UPDATE_INTERVAL = 30 * 60  # elke 30 minuten opnieuw kijken


# --------------------------------------------------------------------------------------
# Automatisch bijwerken
# --------------------------------------------------------------------------------------

def _version_tuple(v):
    try:
        return tuple(int(p) for p in str(v).split("."))
    except ValueError:
        return (0,)


def _fetch(name, timeout):
    url = UPDATE_BASE + urllib.parse.quote(name) + f"?ref=main&t={int(time.time())}"
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github.raw",
                                               "User-Agent": "MuisRecorder-updater",
                                               "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check_and_install_update(timeout=4):
    """Kijkt of er een nieuwere versie is en installeert die. Geeft het nieuwe versienummer terug, of None."""
    try:
        info = json.loads(_fetch("version.json", timeout))
        new = str(info["version"])
        if _version_tuple(new) <= _version_tuple(VERSION):
            return None
        files = [f for f in info.get("files", []) if isinstance(f, str)]
        downloaded = {}
        for name in files:
            # alleen gewone bestandsnamen in de app-map, geen paden
            if os.path.basename(name) != name or name.startswith("."):
                return None
            data = _fetch(name, timeout * 3)
            if name.endswith(".py"):
                compile(data, name, "exec")  # kapotte download? dan niet installeren
            downloaded[name] = data
        if "muisrecorder.py" not in downloaded:
            return None
        if f'VERSION = "{new}"'.encode() not in downloaded["muisrecorder.py"]:
            return None  # versienummers kloppen niet: niet installeren (voorkomt eindeloos herstarten)
        for name, data in downloaded.items():
            tmp = os.path.join(APP_DIR, name + ".nieuw")
            with open(tmp, "wb") as fh:
                fh.write(data)
            os.replace(tmp, os.path.join(APP_DIR, name))
        return new
    except Exception:
        return None  # geen internet, GitHub onbereikbaar, enz.: gewoon doorgaan met huidige versie


LOG_PATH = os.path.join(APP_DIR, "muisrecorder.log")


def log_error(what):
    """Schrijft fouten naar muisrecorder.log (naast het programma), handig om problemen op te sporen."""
    import traceback
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] v{VERSION} {what}\n")
            if sys.exc_info()[0] is not None:
                fh.write(traceback.format_exc())
    except OSError:
        pass


threading.excepthook = lambda a: log_error(f"Fout in achtergrondthread: {a.exc_type.__name__}: {a.exc_value}")


def restart_app():
    exe = sys.executable
    if exe.lower().endswith("python.exe"):  # zonder zwart consolevenster herstarten
        alt = exe[:-10] + "pythonw.exe"
        if os.path.exists(alt):
            exe = alt
    subprocess.Popen([exe, os.path.join(APP_DIR, "muisrecorder.py")], cwd=APP_DIR)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm")

# Zorg dat opgenomen en afgespeelde coördinaten exact gelijk zijn (ook bij schaalinstelling 125%/150%)
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
except Exception:
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except Exception:
        pass

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE


# ---- Game-stand: ruwe muisbewegingen (hoeveel de muis verschuift, ook als hij verborgen is) ----
class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", wintypes.USHORT), ("usUsage", wintypes.USHORT),
                ("dwFlags", wintypes.DWORD), ("hwndTarget", wintypes.HWND)]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", wintypes.DWORD), ("dwSize", wintypes.DWORD),
                ("hDevice", wintypes.HANDLE), ("wParam", wintypes.WPARAM)]


class RAWMOUSE(ctypes.Structure):
    _fields_ = [("usFlags", wintypes.USHORT), ("_pad", wintypes.USHORT),
                ("usButtonFlags", wintypes.USHORT), ("usButtonData", wintypes.USHORT),
                ("ulRawButtons", wintypes.ULONG), ("lLastX", wintypes.LONG), ("lLastY", wintypes.LONG),
                ("ulExtraInformation", wintypes.ULONG)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("mouse", RAWMOUSE)]


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("hCursor", wintypes.HANDLE), ("ptScreenPos", wintypes.POINT)]


WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


user32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(RAWINPUTDEVICE), wintypes.UINT, wintypes.UINT]
user32.GetRawInputData.argtypes = [wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p,
                                   ctypes.POINTER(wintypes.UINT), wintypes.UINT]
user32.GetRawInputData.restype = wintypes.UINT
user32.GetCursorInfo.argtypes = [ctypes.POINTER(CURSORINFO)]
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]

WM_INPUT = 0x00FF
RID_INPUT = 0x10000003
RIDEV_INPUTSINK, RIDEV_REMOVE = 0x00000100, 0x00000001
HWND_MESSAGE = wintypes.HWND(-3)
MAGIC = 0x4D524543            # kenmerk op onze eigen nagebootste muisacties ("MREC")
TEST_RECORD_OWN = False       # alleen voor tests: onze eigen nagebootste acties toch opnemen


def is_real(injected, extra):
    """Echte muis = niet nagebootst. Andere programma's die de muis nabootsen tellen niet mee."""
    if not injected:
        return True
    return TEST_RECORD_OWN and extra == MAGIC


FORCE_GAME = False            # schakelaar "Game-stand altijd aan"
GAME_EXES = ("fivem", "gta5", "gtav", "playgta", "ragemp", "altv")
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetClipCursor.argtypes = [ctypes.POINTER(wintypes.RECT)]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_game_win_cache = {}


def _foreground_is_game():
    """Is het actieve venster een bekend spel (FiveM / GTA)? Per venster onthouden, dus snel."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    if hwnd in _game_win_cache:
        return _game_win_cache[hwnd]
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    name = ""
    h = kernel32.OpenProcess(0x1000, False, pid.value)      # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        buf = ctypes.create_unicode_buffer(520)
        n = wintypes.DWORD(520)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            name = os.path.basename(buf.value).lower()
        kernel32.CloseHandle(h)
    res = any(g in name for g in GAME_EXES)
    if len(_game_win_cache) > 200:
        _game_win_cache.clear()
    _game_win_cache[hwnd] = res
    return res


def _cursor_trapped():
    """Muis vastgezet in een klein gebied (spellen doen dat vaak) i.p.v. vrij over het scherm."""
    r = wintypes.RECT()
    if not user32.GetClipCursor(ctypes.byref(r)):
        return False
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    return (r.right - r.left) < vw * 0.5 and (r.bottom - r.top) < vh * 0.5


def cursor_hidden():
    """1 = game-stand (muis verborgen/vastgezet, of FiveM/GTA actief), anders 0."""
    if FORCE_GAME:
        return 1
    ci = CURSORINFO()
    ci.cbSize = ctypes.sizeof(CURSORINFO)
    if user32.GetCursorInfo(ctypes.byref(ci)) and not ((ci.flags & 1) and ci.hCursor):
        return 1
    try:
        return 1 if (_cursor_trapped() or _foreground_is_game()) else 0
    except Exception:
        return 0


def send_mouse_rel(dx, dy):
    """Muis een stukje verschuiven (zoals een spel het leest), zonder vaste plek op het scherm."""
    i = INPUT(type=0)
    i.mi = MOUSEINPUT(int(dx), int(dy), 0, 0x0001, 0, MAGIC)
    user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))

WH_MOUSE_LL = 14
WM_HOTKEY = 0x0312
WM_APP_HOOK_ON = 0x8001
WM_APP_HOOK_OFF = 0x8002
WM_APP_ESC_ON = 0x8003
WM_APP_ESC_OFF = 0x8004
VK_ESCAPE = 0x1B
HOTKEY_ESC = 3
WM_QUIT = 0x0012
MOD_NOREPEAT = 0x4000
VK_F9, VK_F10 = 0x78, 0x79
HOTKEY_REC, HOTKEY_PLAY = 1, 2

# Windows-bericht -> korte code in de opname
MSG_CODES = {
    0x0200: "m",                    # bewegen
    0x0201: "ld", 0x0202: "lu",     # links
    0x0204: "rd", 0x0205: "ru",     # rechts
    0x0207: "md", 0x0208: "mu",     # midden
    0x020A: "w", 0x020E: "hw",      # scrollen verticaal / horizontaal
    0x020B: "xd", 0x020C: "xu",     # zijknoppen (terug/vooruit)
}
# code -> (SendInput-vlag, mouseData)
PLAY_FLAGS = {
    "ld": 0x0002, "lu": 0x0004, "rd": 0x0008, "ru": 0x0010, "md": 0x0020, "mu": 0x0040,
    "xd": 0x0080, "xu": 0x0100, "w": 0x0800, "hw": 0x1000,
}
DOWN_UP = {"lu": "ld", "ru": "rd", "mu": "md", "xu": "xd"}


def send_mouse(flags, data=0):
    i = INPUT(type=0)
    i.mi = MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, MAGIC)
    user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))


MOUSEEVENTF_MOVE, MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x0001, 0x4000, 0x8000


def send_mouse_at(x, y, flags=0, data=0):
    """Echte muisbeweging naar (x, y) nabootsen, eventueel samen met klik/loslaten/scrollen.
    Zo zien programma's ook slepen (knop ingedrukt + bewegen) precies zoals jij het deed."""
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)       # linksboven alle schermen
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)       # breedte/hoogte alle schermen
    nx = round((x - vx) * 65535 / max(1, vw - 1))
    ny = round((y - vy) * 65535 / max(1, vh - 1))
    i = INPUT(type=0)
    i.mi = MOUSEINPUT(max(0, min(65535, nx)), max(0, min(65535, ny)), data & 0xFFFFFFFF,
                      MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK | flags, 0, MAGIC)
    user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))


def signed16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


# --------------------------------------------------------------------------------------
# Achtergrondthread: muis-hook + globale sneltoetsen
# --------------------------------------------------------------------------------------

class InputThread(threading.Thread):
    def __init__(self, events_out):
        super().__init__(daemon=True)
        self.out = events_out        # queue naar de GUI
        self.tid = None
        self.hook = None
        self.recording = []
        self.t0 = 0.0
        self.ready = threading.Event()
        self.hotkeys_ok = True
        self.mode = None               # "record" = opnemen, "watch" = tijdens afspelen op jouw muis letten
        self.watch_cb = None
        self._wprev = None
        self._wdist = 0
        self._wtime = 0.0
        self._proc = HOOKPROC(self._hook_proc)   # referentie bewaren, anders ruimt Python hem op

    def _watch(self, code, s):
        """Tijdens afspelen (alleen als de optie aan staat): stop bij een duidelijke beweging
        of klik van je échte muis. Een hand die op de muis rust of een klein schokje telt niet."""
        now = time.perf_counter()
        if now - self.t0 < 1.5:          # net op Afspelen geklikt: even niets meetellen
            return
        if code == "m":
            if self._wprev is not None:
                if now - self._wtime > 0.3:  # alleen bewegingen kort na elkaar tellen op
                    self._wdist = 0
                self._wdist += abs(s.pt.x - self._wprev[0]) + abs(s.pt.y - self._wprev[1])
            self._wprev, self._wtime = (s.pt.x, s.pt.y), now
            hit = self._wdist > 120
        else:
            hit = code in ("ld", "rd", "md", "xd")
        if hit and self.watch_cb:
            cb, self.watch_cb = self.watch_cb, None
            cb()

    def _hook_proc(self, n_code, w_param, l_param):
        if n_code == 0:
            code = MSG_CODES.get(w_param)
            if code:
                s = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if self.mode == "watch":
                    if not s.flags & 0x01:  # nagebootste invoer (van het afspelen zelf) negeren
                        self._watch(code, s)
                elif self.mode == "record" and is_real(s.flags & 0x01, s.dwExtraInfo):
                    data = 0
                    if code in ("w", "hw"):
                        data = signed16(s.mouseData >> 16)
                    elif code in ("xd", "xu"):
                        data = (s.mouseData >> 16) & 0xFFFF
                    elif code == "m":
                        data = cursor_hidden()   # 1 = in een spel (muis verborgen): plek telt dan niet
                    self.recording.append((round(time.perf_counter() - self.t0, 4), code, s.pt.x, s.pt.y, data))
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    # ---- game-stand: ruwe verschuivingen van je echte muis ----
    def _make_raw_window(self):
        self._wndproc = WNDPROC(lambda h, m, w, l: user32.DefWindowProcW(h, m, w, l))
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.lpszClassName = "MuisRecorderRaw"
        user32.RegisterClassW(ctypes.byref(wc))
        self.raw_hwnd = user32.CreateWindowExW(0, "MuisRecorderRaw", None, 0, 0, 0, 0, 0,
                                               HWND_MESSAGE, None, wc.hInstance, None)

    def _raw_register(self, on):
        if not getattr(self, "raw_hwnd", None):
            return
        dev = RAWINPUTDEVICE(1, 2, RIDEV_INPUTSINK if on else RIDEV_REMOVE, self.raw_hwnd if on else None)
        user32.RegisterRawInputDevices(ctypes.byref(dev), 1, ctypes.sizeof(RAWINPUTDEVICE))

    def _raw(self, l_param):
        if self.mode != "record":
            return
        ri = RAWINPUT()
        size = wintypes.UINT(ctypes.sizeof(ri))
        if user32.GetRawInputData(l_param, RID_INPUT, ctypes.byref(ri), ctypes.byref(size),
                                  ctypes.sizeof(RAWINPUTHEADER)) in (0, 0xFFFFFFFF):
            return
        if ri.header.dwType != 0:          # geen muis
            return
        mo = ri.mouse
        if not is_real(not ri.header.hDevice, mo.ulExtraInformation):   # nagebootst door een ander programma
            return
        if mo.usFlags & 1 or (mo.lLastX == 0 and mo.lLastY == 0):  # absolute (tablet) of geen beweging
            return
        if not cursor_hidden():
            return                       # gewone stand: de plek-bewegingen zijn al opgenomen
        # Elk stukje apart bewaren (niet samenvoegen): Windows versnelt grote stukken anders dan kleine
        self.recording.append((round(time.perf_counter() - self.t0, 4), "r", mo.lLastX, mo.lLastY, 1))

    def run(self):
        self.tid = kernel32.GetCurrentThreadId()
        ok1 = user32.RegisterHotKey(None, HOTKEY_REC, MOD_NOREPEAT, VK_F9)
        ok2 = user32.RegisterHotKey(None, HOTKEY_PLAY, MOD_NOREPEAT, VK_F10)
        self.hotkeys_ok = bool(ok1 and ok2)
        try:
            self._make_raw_window()
        except Exception:
            log_error("Game-stand niet beschikbaar")
            self.raw_hwnd = None
        self.ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_INPUT:
                self._raw(msg.lParam)
                user32.DispatchMessageW(ctypes.byref(msg))   # Windows ruimt het bericht dan netjes op
            elif msg.message == WM_HOTKEY:
                self.out.put(("hotkey", msg.wParam))
            elif msg.message == WM_APP_HOOK_ON:
                self.mode = "watch" if msg.wParam == 1 else "record"
                self.recording = []
                self._wprev, self._wdist = None, 0
                self.t0 = time.perf_counter()
                if not self.hook:
                    self.hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._proc, kernel32.GetModuleHandleW(None), 0)
                if not self.hook and self.mode == "record":
                    self.out.put(("error", "Kon de muis niet volgen (hook geweigerd)."))
                if self.mode == "record":
                    self._raw_register(True)
            elif msg.message == WM_APP_HOOK_OFF:
                was = self.mode
                self.mode = None
                self.watch_cb = None
                if was == "record":
                    self._raw_register(False)
                if self.hook:
                    user32.UnhookWindowsHookEx(self.hook)
                    self.hook = None
                if msg.wParam == 0:   # 0 = opname stoppen: altijd antwoorden, anders blijft "opnemen" hangen
                    self.out.put(("recorded", list(self.recording) if was == "record" else []))
            elif msg.message == WM_APP_ESC_ON:
                user32.RegisterHotKey(None, HOTKEY_ESC, MOD_NOREPEAT, VK_ESCAPE)
            elif msg.message == WM_APP_ESC_OFF:
                user32.UnregisterHotKey(None, HOTKEY_ESC)
        if self.hook:
            user32.UnhookWindowsHookEx(self.hook)

    def start_hook(self):
        user32.PostThreadMessageW(self.tid, WM_APP_HOOK_ON, 0, 0)

    def start_watch(self, callback):
        self.watch_cb = callback
        user32.PostThreadMessageW(self.tid, WM_APP_HOOK_ON, 1, 0)

    def stop_hook(self):
        """Opname stoppen (geeft de opname terug)."""
        user32.PostThreadMessageW(self.tid, WM_APP_HOOK_OFF, 0, 0)

    def stop_watch(self):
        """Na afspelen: alleen het letten op je muis uitzetten. Raakt de opname niet aan."""
        user32.PostThreadMessageW(self.tid, WM_APP_HOOK_OFF, 1, 0)

    def esc_stop(self, on):
        """Esc werkt alleen als stoptoets tijdens het afspelen (daarbuiten is Esc gewoon van jou)."""
        user32.PostThreadMessageW(self.tid, WM_APP_ESC_ON if on else WM_APP_ESC_OFF, 0, 0)

    def quit(self):
        if self.tid:
            user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)


# --------------------------------------------------------------------------------------
# Afspelen
# --------------------------------------------------------------------------------------

def clean_recording(events, trim_last_click):
    """Haalt klikken op de eigen knoppen weg: losse 'loslaten' aan het begin en de stopklik aan het eind."""
    out, down = [], set()
    for ev in events:
        code = ev[1]
        if code in DOWN_UP and DOWN_UP[code] not in down:
            continue  # loslaten zonder indrukken (klik op "Opnemen")
        if code in DOWN_UP.values():
            down.add(code)
        elif code in DOWN_UP:
            down.discard(DOWN_UP[code])
        out.append(ev)
    if trim_last_click:
        for i in range(len(out) - 1, -1, -1):
            if out[i][1] == "ld":
                out = out[:i]
                break
    # knoppen die nog ingedrukt zijn aan het eind netjes loslaten
    if out:
        t_end = out[-1][0]
        pressed = []
        for ev in out:
            if ev[1] in DOWN_UP.values():
                pressed.append(ev[1])
            elif ev[1] in DOWN_UP and DOWN_UP[ev[1]] in pressed:
                pressed.remove(DOWN_UP[ev[1]])
        up_of = {v: k for k, v in DOWN_UP.items()}
        last = next((e for e in reversed(out) if e[1] != "r"), (0, "m", 0, 0, 0))  # laatste échte plek
        for p in pressed:
            out.append((t_end, up_of[p], last[2], last[3], 0))
    return out


class Player(threading.Thread):
    def __init__(self, events, speed, repeats, pause_between, on_progress, on_done):
        super().__init__(daemon=True)
        self.events, self.speed, self.repeats, self.pause = events, max(0.05, speed), repeats, pause_between
        self.on_progress, self.on_done = on_progress, on_done
        self.stop_flag = threading.Event()
        self.held = set()
        self.stopped_by_user = False
        self.tick = time.perf_counter()   # hartslag: laat het venster zien dat het afspelen nog loopt
        self.where = "start"

    def user_stop(self):
        """Aangeroepen als je je échte muis gebruikt tijdens het afspelen."""
        self.stopped_by_user = True
        self.stop_flag.set()

    def _wait_until(self, target):
        while not self.stop_flag.is_set():
            self.tick = time.perf_counter()
            left = target - time.perf_counter()
            if left <= 0:
                return True
            time.sleep(min(left, 0.02) if left > 0.003 else 0)
        return False

    def run(self):
        winmm.timeBeginPeriod(1)  # nauwkeurige timing
        try:
            run = 0
            while not self.stop_flag.is_set() and (self.repeats == 0 or run < self.repeats):
                run += 1
                self.on_progress(run)
                start = time.perf_counter()
                # begin in game-stand als de eerste plek-beweging in een spel was opgenomen
                in_game = next((bool(e[4]) for e in self.events if e[1] == "m"),
                               any(e[1] == "r" for e in self.events))
                for i, (t, code, x, y, data) in enumerate(self.events):
                    if not self._wait_until(start + t / self.speed):
                        break
                    self.where = f"gebeurtenis {i + 1}/{len(self.events)} ({code} op {x},{y})"
                    if code == "r":
                        # Game-stand: verschuiving afspelen (een spel leest hoe ver je beweegt, niet waar).
                        # Alleen als de gewone bewegingen ook zeggen dat de muis verborgen was.
                        if in_game:
                            send_mouse_rel(x, y)
                    elif code == "m":
                        in_game = bool(data)
                        if not in_game:       # in een spel slaan we de plek over: de verschuiving ('r') telt
                            send_mouse_at(x, y)
                    elif in_game:
                        send_mouse(PLAY_FLAGS[code], data)          # klikken/scrollen in een spel: op de plek blijven
                    else:
                        # Bewegen + klik in één echte muisactie, zodat slepen precies wordt nagedaan
                        send_mouse_at(x, y, PLAY_FLAGS[code], data)
                    if code not in ("m", "r"):
                        if code in DOWN_UP.values():
                            self.held.add(code)
                        elif code in DOWN_UP:
                            self.held.discard(DOWN_UP[code])
                    self.tick = time.perf_counter()
                if self.pause and not self.stop_flag.is_set() and (self.repeats == 0 or run < self.repeats):
                    self._wait_until(time.perf_counter() + self.pause)
        except Exception:
            log_error(f"Fout tijdens afspelen bij {self.where}")
        finally:
            try:
                up_of = {v: k for k, v in DOWN_UP.items()}
                for code in self.held:      # nooit een knop ingedrukt laten bij stoppen
                    send_mouse(PLAY_FLAGS[up_of[code]], 1 if code == "xd" else 0)
                winmm.timeEndPeriod(1)
            finally:
                self.on_done()

    def stop(self):
        self.stop_flag.set()


# --------------------------------------------------------------------------------------
# Venster
# --------------------------------------------------------------------------------------

class App:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.events = []
        self.state = "idle"     # idle / recording / playing
        self.player = None
        self.stop_via_button = False
        self.file = None

        root.title(f"MuisRecorder {VERSION}" + ("  (administrator)" if is_admin() else ""))
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        style.configure("Big.TButton", font=("Segoe UI", 11), padding=(10, 8))
        style.configure("Status.TLabel", font=("Segoe UI", 12, "bold"))

        f = ttk.Frame(root, padding=14)
        f.grid()

        self.status = ttk.Label(f, text="Klaar", style="Status.TLabel")
        self.status.grid(row=0, column=0, columnspan=2, sticky="w")
        self.info = ttk.Label(f, text="Nog geen opname", foreground="#666")
        self.info.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 10))

        self.btn_rec = ttk.Button(f, text="⏺  Opnemen  (F9)", style="Big.TButton", command=self.toggle_record)
        self.btn_rec.grid(row=2, column=0, sticky="ew", padx=(0, 6))
        self.btn_play = ttk.Button(f, text="▶  Afspelen  (F10)", style="Big.TButton", command=self.toggle_play)
        self.btn_play.grid(row=2, column=1, sticky="ew")

        opts = ttk.LabelFrame(f, text="Afspelen", padding=10)
        opts.grid(row=3, column=0, columnspan=2, sticky="ew", pady=12)

        ttk.Label(opts, text="Snelheid").grid(row=0, column=0, sticky="w")
        self.speed = tk.DoubleVar(value=1.0)
        self.speed_lbl = ttk.Label(opts, text="1.00×", width=6)
        ttk.Scale(opts, from_=0.25, to=4.0, variable=self.speed, length=200,
                  command=lambda v: self.speed_lbl.config(text=f"{float(v):.2f}×")).grid(row=0, column=1, padx=6)
        self.speed_lbl.grid(row=0, column=2)
        ttk.Button(opts, text="1×", width=3, command=lambda: (self.speed.set(1.0), self.speed_lbl.config(text="1.00×"))
                   ).grid(row=0, column=3)

        ttk.Label(opts, text="Herhalen").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.repeats = tk.IntVar(value=1)
        ttk.Spinbox(opts, from_=0, to=100000, textvariable=self.repeats, width=8).grid(
            row=1, column=1, sticky="w", padx=6, pady=(8, 0))
        ttk.Label(opts, text="0 = oneindig", foreground="#666").grid(row=1, column=2, columnspan=2, sticky="w", pady=(8, 0))

        ttk.Label(opts, text="Pauze tussen").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.pause = tk.DoubleVar(value=0.0)
        ttk.Spinbox(opts, from_=0, to=3600, increment=0.5, textvariable=self.pause, width=8).grid(
            row=2, column=1, sticky="w", padx=6, pady=(8, 0))
        ttk.Label(opts, text="seconden", foreground="#666").grid(row=2, column=2, columnspan=2, sticky="w", pady=(8, 0))

        self.hide = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="Venster verbergen tijdens opnemen/afspelen", variable=self.hide).grid(
            row=3, column=0, columnspan=4, sticky="w", pady=(10, 0))
        self.ontop = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Altijd bovenop", variable=self.ontop,
                        command=lambda: root.attributes("-topmost", self.ontop.get())).grid(
            row=4, column=0, columnspan=4, sticky="w")
        self.stop_on_move = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Stoppen als ik zelf de muis beweeg", variable=self.stop_on_move).grid(
            row=5, column=0, columnspan=4, sticky="w")
        self.force_game = tk.BooleanVar(value=False)

        def _set_game():
            global FORCE_GAME
            FORCE_GAME = self.force_game.get()
        ttk.Checkbutton(opts, text="🎮 Game-stand altijd aan (FiveM/GTA gaat ook vanzelf)",
                        variable=self.force_game, command=_set_game).grid(
            row=6, column=0, columnspan=4, sticky="w")

        files = ttk.Frame(f)
        files.grid(row=4, column=0, columnspan=2, sticky="ew")
        for i, (txt, cmd) in enumerate([("Opslaan…", self.save), ("Openen…", self.load), ("Wissen", self.clear)]):
            ttk.Button(files, text=txt, command=cmd).grid(row=0, column=i, padx=(0, 6))

        ttk.Label(f, text="F9 = opname starten/stoppen   ·   F10 = afspelen starten/stoppen\n"
                          "Afspelen stoppen kan ook met Esc",
                  foreground="#666", justify="center").grid(row=5, column=0, columnspan=2, pady=(12, 0))
        self.update_btn = ttk.Button(f, text="", command=self.restart)
        self.pending_update = None
        threading.Thread(target=self._update_loop, daemon=True).start()

        self.thread = InputThread(self.q)
        self.thread.start()
        self.thread.ready.wait(2)
        if not self.thread.hotkeys_ok:
            messagebox.showwarning("MuisRecorder", "F9/F10 zijn al in gebruik door een ander programma.\n"
                                                   "Gebruik de knoppen in het venster.")
        self.root.after(30, self.poll)

    # ---------- berichten uit achtergrondthreads ----------
    def poll(self):
        try:
            self._poll()
        except Exception:
            log_error("Fout in venster")
        finally:
            try:
                self.root.after(30, self.poll)   # altijd doorgaan, ook na een fout
            except tk.TclError:
                pass                             # venster is gesloten

    def _watchdog(self):
        """Controle vanuit het venster zelf, los van het afspelen."""
        p = self.player
        if self.state != "playing" or not p:
            return
        now = time.perf_counter()
        if p.stop_flag.is_set():
            if now - p.tick > 1.0:          # stop gevraagd maar afspelen reageert niet: toch stoppen
                self.force_stop(p, "Afspelen gestopt (geforceerd)")
            return
        if now - p.tick > 2.0:              # afspelen zit vast
            log_error(f"Afspelen reageerde niet meer bij {p.where}")
            p.stop()
            self.force_stop(p, "Afspelen liep vast en is gestopt (zie muisrecorder.log)")

    def force_stop(self, p, text):
        if self.player is not p:
            return
        self.player = None
        self.thread.esc_stop(False)
        self.thread.stop_watch()
        self.set_state("idle")
        self.status.config(text=text)

    def _poll(self):
        self._watchdog()
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "hotkey":
                    if val == HOTKEY_REC:
                        self.toggle_record(from_hotkey=True)
                    elif val == HOTKEY_PLAY:
                        self.toggle_play()
                    elif val == HOTKEY_ESC and self.state == "playing" and self.player:
                        self.player.stop()
                elif kind == "recorded":
                    self.events = clean_recording(val, self.stop_via_button)
                    self.set_state("idle")
                    self.status.config(text="Opname klaar")
                elif kind == "progress":
                    total = self.repeats.get()
                    self.status.config(text=f"Afspelen… ronde {val}" + (f" van {total}" if total else " (oneindig)"))
                elif kind == "done":
                    if val is not self.player:
                        continue                 # al eerder (geforceerd) afgehandeld
                    p, self.player = self.player, None
                    self.thread.esc_stop(False)
                    self.thread.stop_watch()
                    self.set_state("idle")
                    if p and p.stopped_by_user:
                        self.status.config(text="Gestopt omdat je de muis bewoog")
                    elif p and p.stop_flag.is_set():
                        self.status.config(text="Afspelen gestopt")
                    else:
                        self.status.config(text="Afspelen klaar")
                elif kind == "update":
                    self.pending_update = val
                    if self.state == "idle" and not self.events:
                        self.restart()  # niets te verliezen: meteen de nieuwe versie starten
                        return
                    self.update_btn.config(text=f"⟳  Versie {val} is geïnstalleerd: nu herstarten")
                    self.update_btn.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(10, 0))
                elif kind == "error":
                    self.set_state("idle")
                    messagebox.showerror("MuisRecorder", val)
        except queue.Empty:
            pass
        if self.state == "recording":
            self.status.config(text=f"● Opnemen… {len(self.thread.recording)} gebeurtenissen")

    def set_state(self, s):
        self.state = s
        self.btn_rec.config(text="■  Stop opname  (F9)" if s == "recording" else "⏺  Opnemen  (F9)",
                            state="disabled" if s == "playing" else "normal")
        self.btn_play.config(text="■  Stop  (F10)" if s == "playing" else "▶  Afspelen  (F10)",
                             state="disabled" if s == "recording" else "normal")
        if s == "idle":
            self.root.deiconify()
            self.update_info()
        elif self.hide.get():
            self.root.iconify()

    def update_info(self):
        if not self.events:
            self.info.config(text="Nog geen opname")
            return
        clicks = sum(1 for e in self.events if e[1] in ("ld", "rd", "md", "xd"))
        scrolls = sum(1 for e in self.events if e[1] in ("w", "hw"))
        name = f"  ·  {os.path.basename(self.file)}" if self.file else ""
        self.info.config(text=f"Duur {self.events[-1][0]:.1f} s  ·  {len(self.events)} gebeurtenissen  ·  "
                              f"{clicks} klikken  ·  {scrolls} scrolls{name}"
                              + ("\n🎮 Bevat game-bewegingen (worden als verschuiving afgespeeld)"
                                 if any(e[1] == "r" for e in self.events) else ""))

    # ---------- acties ----------
    def toggle_record(self, from_hotkey=False):
        if self.state == "playing":
            return
        if self.state == "recording":
            self.stop_via_button = not from_hotkey
            self.thread.stop_hook()
            self.status.config(text="Opname verwerken…")
        else:
            self.file = None
            self.set_state("recording")
            self.thread.start_hook()

    def toggle_play(self):
        if self.state == "recording":
            return
        if self.state == "playing":
            if self.player:
                self.player.stop()
            return
        if not self.events:
            self.status.config(text="Neem eerst iets op (F9)")
            return
        try:
            speed, reps, pause = float(self.speed.get()), int(self.repeats.get()), float(self.pause.get())
        except (tk.TclError, ValueError):
            messagebox.showerror("MuisRecorder", "Controleer snelheid, herhalingen en pauze.")
            return
        self.set_state("playing")
        self.thread.esc_stop(True)
        p = Player(self.events, speed, max(0, reps), max(0.0, pause), lambda r: self.q.put(("progress", r)), None)
        p.on_done = lambda: self.q.put(("done", p))
        self.player = p
        if self.stop_on_move.get():
            self.thread.start_watch(p.user_stop)   # optie: je echte muis gebruiken = stoppen
        p.start()

    def save(self):
        if not self.events:
            return
        path = filedialog.asksaveasfilename(defaultextension=".muis", filetypes=[("Muisopname", "*.muis"), ("JSON", "*.json")])
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"app": "MuisRecorder", "version": 1, "events": self.events}, fh)
            self.file = path
            self.update_info()

    def load(self):
        if self.state != "idle":
            return
        path = filedialog.askopenfilename(filetypes=[("Muisopname", "*.muis *.json"), ("Alle bestanden", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            events = [(float(t), str(c), int(x), int(y), int(d)) for t, c, x, y, d in data["events"]]
            if any(c not in ("m", "r") and c not in PLAY_FLAGS for _, c, _, _, _ in events):
                raise ValueError("onbekende gebeurtenis")
        except Exception as e:
            messagebox.showerror("MuisRecorder", f"Kan dit bestand niet openen:\n{e}")
            return
        self.events, self.file = events, path
        self.update_info()
        self.status.config(text="Opname geladen")

    def clear(self):
        if self.state == "idle":
            self.events, self.file = [], None
            self.update_info()
            self.status.config(text="Klaar")

    def _update_loop(self):
        while True:
            time.sleep(UPDATE_INTERVAL)
            if self.pending_update:
                return
            new = check_and_install_update()
            if new:
                self.q.put(("update", new))
                return

    def restart(self):
        if self.state != "idle":
            return
        if self.events and not self.file and not messagebox.askyesno(
                "MuisRecorder", "Je huidige opname is niet opgeslagen en gaat verloren. Toch herstarten?"):
            return
        self.close()
        restart_app()

    def close(self):
        if self.player:
            self.player.stop()
        self.thread.quit()
        self.root.destroy()


def detach_from_console():
    """Gestart met python.exe (zwart venster)? Start opnieuw met pythonw.exe, zodat het
    sluiten van dat venster de app niet meer afsluit."""
    if os.path.basename(sys.executable).lower() != "python.exe" or "--los" in sys.argv:
        return False
    alt = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(alt):
        return False
    subprocess.Popen([alt, os.path.join(APP_DIR, "muisrecorder.py"), "--los"] + sys.argv[1:],
                     cwd=APP_DIR, creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | NEW_PROCESS_GROUP
    return True


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate_if_needed():
    """Start opnieuw als administrator, zodat afspelen ook werkt in vensters die als
    administrator draaien. Zegt de gebruiker nee bij de Windows-vraag, dan gewoon doorgaan."""
    if is_admin() or "--geen-admin" in sys.argv or "--admin-gevraagd" in sys.argv:
        return False
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        alt = exe[:-10] + "pythonw.exe"
        if os.path.exists(alt):
            exe = alt
    params = subprocess.list2cmdline([os.path.join(APP_DIR, "muisrecorder.py")]
                                     + [a for a in sys.argv[1:] if a != "--los"] + ["--admin-gevraagd"])
    shell32 = ctypes.windll.shell32
    shell32.ShellExecuteW.restype = ctypes.c_void_p
    r = shell32.ShellExecuteW(None, "runas", exe, params, APP_DIR, 1)
    return (r or 0) > 32  # > 32 = gelukt; anders geweigerd of mislukt


def started_from_zip():
    temp = os.path.normcase(os.path.abspath(os.environ.get("TEMP", "")))
    return bool(temp) and os.path.normcase(APP_DIR).startswith(temp + os.sep)


if __name__ == "__main__":
    if detach_from_console():
        sys.exit(0)
    if elevate_if_needed():
        sys.exit(0)
    if started_from_zip():
        _r = tk.Tk()
        _r.withdraw()
        messagebox.showwarning(
            "MuisRecorder",
            "Je start de MuisRecorder vanuit de zip (een tijdelijke map).\n\n"
            "Pak de zip eerst uit naar een vaste map, bijvoorbeeld Documenten, en start hem daar. "
            "Anders gaan updates en instellingen verloren.")
        _r.destroy()
    # Bij het opstarten eerst kijken of er een nieuwe versie is (max. een paar seconden)
    if "--geen-update" not in sys.argv and check_and_install_update():
        restart_app()
        sys.exit(0)
    root = tk.Tk()
    App(root)
    root.mainloop()
