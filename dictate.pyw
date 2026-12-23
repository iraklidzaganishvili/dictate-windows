# dictate: hold Right Shift and talk, let go, and the text is typed into the window you are in.
# Everything runs on this PC. The speech model is started when you begin to talk, so it loads while you speak, and it
# is stopped when it isn't needed. It is whisper-server (whisper.cpp) on an NVIDIA card, stopped right after the last
# clip so that games have the whole card, or parakeet.py on the processor, stopped after 15 quiet minutes because a
# laptop needs about 4 seconds to load it. Both answer the same requests.
#
# Four threads:
#   main      the small card at the bottom of the screen (Tk only works on the main thread)
#   keys      a keyboard hook that does nothing except put every key event into a queue
#   control   reads that queue, decides when a recording starts and stops, and opens and closes the microphone
#   worker    turns finished clips into text and types them, one at a time in the order they were said
# Every press has its own Clip, so you can start the next one while the last is still being transcribed.
#
#   pythonw dictate.pyw                       run (install.ps1 starts it when you sign in)
#   python  dictate.pyw --transcribe a.wav    print what the model hears in a 16 kHz mono wav file
import configparser, ctypes, ctypes.wintypes as wt, io, os, queue, socket, subprocess, sys, threading, time
import tkinter as tk, urllib.request, wave

import numpy as np
import sounddevice as sd

import words

HERE = os.path.dirname(os.path.abspath(__file__))
def here(name): return os.path.join(HERE, name)

RATE = 16000
MIN_SECS = 0.3           # shorter clips are thrown away
LOAD_SECS = 60           # the first load after a restart can take 10 s or more, when nothing is cached yet
ULONG_PTR = ctypes.c_size_t

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm")


def declare(function, result, *arguments):   # without this ctypes cuts 64-bit handles down to 32 bits
    function.restype, function.argtypes = result, arguments


# ---- settings and log

LOG_PATH = here("dictate.log")
try:
    if os.path.getsize(LOG_PATH) > 1_000_000:
        os.replace(LOG_PATH, LOG_PATH + ".old")
except OSError:            # no log yet, or it is open because the program is running
    pass
LOG = open(LOG_PATH, "a", buffering=1, encoding="utf-8")
def log(*parts): LOG.write(time.strftime("%m-%d %H:%M:%S ") + " ".join(map(str, parts)) + "\n")


def fail(message):
    """A problem that stops the program: pythonw has no console, so say it in a window."""
    log(message)
    if sys.stderr:
        print(message, file=sys.stderr)
    else:
        u32.MessageBoxW(None, message, "dictate", 0x10)
    sys.exit(1)


# The window you are in gets the key as well, so only keys that do nothing on their own.
KEYS = {"right shift": 0xA1, "right ctrl": 0xA3, "scroll lock": 0x91, **{f"f{n}": 0x6F + n for n in range(13, 25)}}


class Settings:
    """config.ini, every line optional (config.example.ini explains them)."""
    def __init__(self):
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(here("config.ini"), encoding="utf-8-sig")
            ini = parser["dictate"] if parser.has_section("dictate") else parser["DEFAULT"]
            name = ini.get("key", "right shift").strip().lower()
            self.hold = ini.getfloat("hold", 0)
            self.max_secs = ini.getfloat("max_seconds", 300)
            self.send_word = ini.get("send_word", "").strip()
            self.keep_loaded = ini.getfloat("keep_loaded", None)
            self.language = ini.get("language", "en").strip()
            self.model = ini.get("model", "").strip()
            self.debug = ini.getboolean("debug", False)
        except (configparser.Error, ValueError) as e:
            fail(f"config.ini: {e}")
        if name not in KEYS:
            fail(f'config.ini: unknown key "{name}". Known keys: {", ".join(KEYS)}')
        self.key = KEYS[name]
        if not self.model:
            self.model = "".join(words.lines(here("model.txt")))      # what install.ps1 chose for this PC
        # The name stays as it is, without the folder: the engines run in this folder, and they can't open a path with
        # letters like é in it. A full path in config.ini works too.
        self.model = self.model or "model.txt"
        self.whisper = not os.path.isdir(here(self.model))     # Parakeet is a folder, a Whisper model is one file
        if self.keep_loaded is None:
            self.keep_loaded = 0 if self.whisper else 15       # minutes
        for path in (here(self.model), here(r"bin\whisper-server.exe") if self.whisper else here("parakeet.py")):
            if not os.path.exists(path):
                fail(f"{path} is missing. Run install.ps1 again.")


# ---- keyboard

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):            # not used, but it gives INPUT its real size
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ["u"]
    _fields_ = [("type", wt.DWORD), ("u", INPUTUNION)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)
declare(u32.SetWindowsHookExW, wt.HHOOK, ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD)
declare(k32.GetModuleHandleW, wt.HMODULE, wt.LPCWSTR)
declare(u32.CallNextHookEx, ctypes.c_ssize_t, wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM)
declare(u32.GetMessageW, ctypes.c_int, ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
declare(u32.SendInput, wt.UINT, wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
declare(u32.GetAsyncKeyState, ctypes.c_short, ctypes.c_int)
declare(u32.GetForegroundWindow, wt.HWND)
declare(u32.SystemParametersInfoW, wt.BOOL, wt.UINT, wt.UINT, ctypes.c_void_p, wt.UINT)
KEY_UP, UNICODE, VK_PACKET, VK_RETURN = 0x2, 0x4, 0xE7, 0x0D


def watch_keys(events):
    """Runs in its own thread. Windows drops a hook that answers slowly, so this one only passes the event on."""
    @HOOKPROC
    def hook(code, wparam, lparam):
        if code == 0:
            key = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if key.vkCode != VK_PACKET:        # that is text being typed by a program, this one included
                events.put((key.vkCode, not key.flags & 0x80))
        return u32.CallNextHookEx(None, code, wparam, lparam)

    if not u32.SetWindowsHookExW(13, hook, k32.GetModuleHandleW(None), 0):   # 13 = WH_KEYBOARD_LL
        log("no keyboard hook:", ctypes.WinError(ctypes.get_last_error()))
        return
    message = wt.MSG()
    while u32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        pass


def send_keys(keys):
    """keys = (virtual key, scan code or character, flags) for each event."""
    batch = (INPUT * len(keys))()
    for item, (vk, scan, flags) in zip(batch, keys):
        item.type, item.ki = 1, KEYBDINPUT(vk, scan, flags, 0, 0)
    if u32.SendInput(len(batch), batch, ctypes.sizeof(INPUT)) != len(batch):
        raise ctypes.WinError(ctypes.get_last_error())


def type_text(text):
    """Types characters, not keys, so the keyboard layout doesn't matter and the clipboard is left alone."""
    raw = text.encode("utf-16-le")
    units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
    for start in range(0, len(units), 100):
        send_keys([(0, unit, flags) for unit in units[start:start + 100] for flags in (UNICODE, UNICODE | KEY_UP)])


def free_the_shift_key(key):
    """Holding Right Shift for 8 seconds makes Windows offer Filter Keys, and pressing Shift 5 times offers Sticky
    Keys. Both windows would appear in the middle of dictating, so those two shortcuts are off until you sign out.
    Nothing is saved, and if you use either feature it is left alone."""
    if key != KEYS["right shift"]:
        return
    for get, fields in ((0x32, 6), (0x3A, 2)):         # SPI_GETFILTERKEYS, SPI_GETSTICKYKEYS; SET is one higher
        data = (wt.DWORD * fields)(fields * 4)         # both structures are plain DWORDs: size, flags, ...
        if u32.SystemParametersInfoW(get, fields * 4, data, 0) and not data[1] & 1:    # 1 = the feature is on
            data[1] &= ~(0x4 | 0x8)                    # its shortcut, and the question the shortcut asks
            u32.SystemParametersInfoW(get + 1, fields * 4, data, 0)


# ---- microphone

class WAVEINCAPS(ctypes.Structure):
    _fields_ = [("mid", wt.WORD), ("pid", wt.WORD), ("version", wt.UINT), ("name", wt.WCHAR * 32),
                ("formats", wt.DWORD), ("channels", wt.WORD), ("reserved", wt.WORD)]


declare(winmm.waveInMessage, wt.UINT, ctypes.c_void_p, wt.UINT, ctypes.c_void_p, ctypes.c_void_p)
declare(winmm.waveInGetDevCapsW, wt.UINT, ULONG_PTR, ctypes.c_void_p, wt.UINT)


def default_mic():
    """(number of microphones, which one is the default, its name), straight from Windows in about a millisecond."""
    device, flags, caps = wt.DWORD(), wt.DWORD(), WAVEINCAPS()
    winmm.waveInMessage(0xFFFFFFFF, 0x2015, ctypes.byref(device), ctypes.byref(flags))   # the preferred device
    winmm.waveInGetDevCapsW(device.value, ctypes.byref(caps), ctypes.sizeof(caps))
    return winmm.waveInGetNumDevs(), device.value, caps.name


class Clip:
    """One press of the key: its own recording."""
    known_mic = None       # what default_mic() said when PortAudio last looked at the devices

    def __init__(self):
        self.chunks, self.rate, self.stream = [], RATE, None
        now = default_mic()
        if now != Clip.known_mic:
            self.rescan(now)
        try:
            self.open(RATE)
        except sd.PortAudioError:
            self.rescan(now)
            try:
                self.open(RATE)
            except sd.PortAudioError:          # a microphone that refuses 16 kHz: take its own rate, convert later
                self.open(int(sd.query_devices(kind="input")["default_samplerate"]))
        self.started = time.monotonic()

    @staticmethod
    def rescan(now):
        """PortAudio lists the devices once. After you plug in or pick another microphone it has to look again."""
        sd._terminate()
        sd._initialize()
        Clip.known_mic = now
        log("microphone:", now[2] or "none")

    def open(self, rate):
        stream = sd.InputStream(samplerate=rate, channels=1, dtype="int16",
                                callback=lambda data, *_: self.chunks.append(data[:, 0].copy()))
        try:
            stream.start()
        except sd.PortAudioError:
            stream.close()
            raise
        self.rate, self.stream = rate, stream

    def close(self):
        self.seconds, self.released = time.monotonic() - self.started, time.monotonic()
        self.stream.stop()                     # waits for the last buffer, so the last word is not cut
        self.stream.close()

    def wav(self):
        audio = np.concatenate(self.chunks) if self.chunks else np.zeros(0, np.int16)
        if self.rate != RATE:
            at = np.linspace(0, len(audio) - 1, int(len(audio) * RATE / self.rate))
            audio = np.interp(at, np.arange(len(audio)), audio).astype(np.int16)
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(audio.tobytes())
        return out.getvalue()


# ---- speech to text

class JOBLIMITS(ctypes.Structure):             # JOBOBJECT_EXTENDED_LIMIT_INFORMATION; only `flags` is set
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", wt.DWORD), ("sizes", ctypes.c_size_t * 2),
                ("processes", wt.DWORD), ("affinity", ULONG_PTR), ("priority", wt.DWORD), ("scheduling", wt.DWORD),
                ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


declare(k32.CreateJobObjectW, wt.HANDLE, ctypes.c_void_p, wt.LPCWSTR)
declare(k32.SetInformationJobObject, wt.BOOL, wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD)
declare(k32.AssignProcessToJobObject, wt.BOOL, wt.HANDLE, wt.HANDLE)
declare(k32.CreateMutexW, wt.HANDLE, ctypes.c_void_p, wt.BOOL, wt.LPCWSTR)


class Server:
    """The speech model in its own process, running while a clip needs it and for keep_loaded minutes after that."""
    def __init__(self, settings):
        self.settings, self.users, self.process, self.port, self.last_used = settings, 0, None, 0, 0.0
        self.lock = threading.Lock()
        # Windows closes the job when this program ends, however it ends, and the server goes with it. Otherwise a
        # crash would leave the model on the GPU.
        self.job = k32.CreateJobObjectW(None, None)
        limits = JOBLIMITS(flags=0x2000)       # kill on close
        k32.SetInformationJobObject(self.job, 9, ctypes.byref(limits), ctypes.sizeof(limits))

    def take(self):
        with self.lock:
            if self.process is None or self.process.poll() is not None:
                self.start()
            self.users += 1

    def give_back(self):
        with self.lock:
            self.users -= 1
            self.last_used = time.monotonic()
        self.stop_if_idle()

    def stop_if_idle(self):
        with self.lock:
            if self.process and not self.users and time.monotonic() - self.last_used >= self.settings.keep_loaded * 60:
                self.stop()

    def start(self):
        with socket.socket() as s:             # a new free port each time, the last one may not be free yet
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        if self.settings.whisper:
            command = [here(r"bin\whisper-server.exe"), "-m", self.settings.model, "--host", "127.0.0.1",
                       "--port", str(self.port), "-t", str(max(4, min(8, (os.cpu_count() or 4) // 2))),
                       "-bs", "1", "-bo", "1", "-l", self.settings.language]
            vad = "ggml-silero-v5.1.2.bin"
            if os.path.exists(here(vad)):      # without it Whisper hears "Thank you." in silence
                command += ["--vad", "-vm", vad]
        else:
            command = [os.path.join(os.path.dirname(sys.executable), "python.exe"), here("parakeet.py"),
                       self.settings.model, str(self.port), here("vocab.txt")]
        with open(here("server.log"), "wb") as errors:     # stdout would have the text in it, so that is dropped
            self.process = subprocess.Popen(command, cwd=HERE, creationflags=subprocess.CREATE_NO_WINDOW,
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors)
        k32.AssignProcessToJobObject(self.job, int(self.process._handle))

    def stop(self):
        if self.process:
            self.process.kill()
            self.process.wait()
            self.process = None

    def restart(self):
        with self.lock:
            self.stop()
            self.start()

    def wait(self):
        """Until it answers. The short timeout matters: on Windows a connection to a port where nothing listens yet
        hangs for 2 seconds instead of being refused."""
        end = time.monotonic() + LOAD_SECS
        while time.monotonic() < end:
            if self.process.poll() is not None:
                raise RuntimeError(f"the speech model stopped with code {self.process.returncode}, see server.log")
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.05).close()
                return
            except OSError:
                time.sleep(0.02)
        raise RuntimeError(f"the speech model did not load in {LOAD_SECS} s, see server.log")

    def transcribe(self, wav):
        # temperature_inc=0: on an unclear clip Whisper would try again and again at higher temperatures, 3 s instead
        # of 0.2. The server ignores its own -nf switch, so it has to be in the request.
        fields = {"response_format": "text", "temperature_inc": "0", "prompt": words.prompt(here("vocab.txt"))}
        edge = "dictate-7d1b0c52f6"
        body = b"".join(f'--{edge}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
                        for name, value in fields.items())
        body += (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="clip.wav"\r\n'
                 "Content-Type: audio/wav\r\n\r\n").encode() + wav + f"\r\n--{edge}--\r\n".encode()
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/inference", body,
                                         {"Content-Type": f"multipart/form-data; boundary={edge}"})
        # an empty ProxyHandler: a proxy set in Windows must not get between this program and its own server
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=300) as answer:
            return " ".join(answer.read().decode("utf-8", "replace").split())


# ---- the card

class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


declare(u32.SetWindowPos, wt.BOOL, wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT)
declare(u32.GetWindowLongW, ctypes.c_long, wt.HWND, ctypes.c_int)
declare(u32.SetWindowLongW, ctypes.c_long, wt.HWND, ctypes.c_int, ctypes.c_long)
declare(u32.ShowWindow, wt.BOOL, wt.HWND, ctypes.c_int)
declare(u32.SetForegroundWindow, wt.BOOL, wt.HWND)
declare(u32.MonitorFromWindow, wt.HMONITOR, wt.HWND, wt.DWORD)
declare(u32.GetMonitorInfoW, wt.BOOL, wt.HMONITOR, ctypes.c_void_p)


def work_area():
    """The screen without the taskbar, on the monitor of the window you are typing into."""
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    u32.GetMonitorInfoW(u32.MonitorFromWindow(u32.GetForegroundWindow(), 2), ctypes.byref(info))   # 2 = nearest
    return info.rcWork


class Card:
    """Never takes the focus, and clicks go through it. show() and hide() can be called from any thread."""
    def __init__(self):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)     # otherwise it is blurry on a scaled screen
        except (AttributeError, OSError):
            pass
        self.wanted, self.hide_at = queue.Queue(), None
        before = u32.GetForegroundWindow()
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        # Tk gives a new window the focus. So it is shown once, invisible and off the screen, and the focus goes
        # straight back; from then on it is only shown with SWP_NOACTIVATE.
        self.root.attributes("-topmost", True, "-alpha", 0.0)
        self.root.geometry("1x1+-100+-100")
        self.label = tk.Label(self.root, fg="#cdd6f4", bg="#1e1e2e", font=("Segoe UI", 12), padx=18, pady=8)
        self.label.pack()
        self.root.update()
        self.hwnd = int(self.root.wm_frame(), 16)
        # no focus + not in the taskbar or Alt+Tab + layered + clicks go through
        u32.SetWindowLongW(self.hwnd, -20, u32.GetWindowLongW(self.hwnd, -20) | 0x08000000 | 0x80 | 0x80000 | 0x20)
        u32.ShowWindow(self.hwnd, 0)
        if before and u32.GetForegroundWindow() != before:
            u32.SetForegroundWindow(before)
        self.root.attributes("-alpha", 0.92)
        self.root.after(30, self.update)

    def show(self, text, seconds=None): self.wanted.put((text, seconds))
    def hide(self): self.wanted.put((None, None))

    def update(self):
        try:
            while True:
                text, seconds = self.wanted.get_nowait()
                self.hide_at = time.monotonic() + seconds if seconds else None
                if text is None:
                    u32.ShowWindow(self.hwnd, 0)
                    continue
                self.label.config(text=text)
                self.root.update_idletasks()
                w, h, area = self.root.winfo_reqwidth(), self.root.winfo_reqheight(), work_area()
                x = (area.left + area.right - w) // 2
                y = area.bottom - h - (area.bottom - area.top) // 20
                self.root.geometry(f"{w}x{h}+{x}+{y}")
                self.root.update_idletasks()
                u32.SetWindowPos(self.hwnd, wt.HWND(-1), x, y, w, h, 0x10 | 0x40)   # topmost; no focus, show
        except queue.Empty:
            pass
        if self.hide_at and time.monotonic() > self.hide_at:
            u32.ShowWindow(self.hwnd, 0)
            self.hide_at = None
        self.root.after(30, self.update)


# ---- putting it together

class Dictate:
    def __init__(self, settings, card):
        self.settings, self.card, self.server = settings, card, Server(settings)
        self.events, self.clips = queue.Queue(), queue.Queue()
        self.down = False          # the key is held
        self.pressed = None        # when it went down, until that turns into a recording or into something else
        self.clip = None           # the recording that is running
        self.seen = 0.0            # when Windows last said that the key is really down

    def start(self):
        for target, args in ((watch_keys, (self.events,)), (self.control, ()), (self.work, ()), (self.warm, ())):
            threading.Thread(target=target, args=args, daemon=True).start()

    def warm(self):
        """Load the model once after signing in. It is the read from disk that takes 10 s, and Windows keeps the
        files in memory after that."""
        started = time.monotonic()
        try:
            self.server.take()
            try:
                self.server.wait()
            finally:
                self.server.give_back()
            log(f"ready, the first load took {time.monotonic() - started:.1f}s")
        except Exception as e:
            log("the first load failed:", repr(e))

    # -- control thread

    def control(self):
        while True:
            try:
                try:
                    self.on_key(*self.events.get(timeout=0.05))
                except queue.Empty:
                    pass
                self.tick()
            except Exception as e:
                log("error:", repr(e))

    def on_key(self, vk, down):
        if vk == self.settings.key:
            if not down:
                self.down, self.pressed = False, None
                if self.clip:
                    self.finish()
            elif not self.down:                # while it is held Windows repeats the key-down
                self.down = True
                self.pressed = self.seen = time.monotonic()
        elif down:                             # Shift and a letter: typing, not talking
            self.pressed = None
            if self.clip:
                self.cancel()

    def tick(self):
        self.server.stop_if_idle()
        now = time.monotonic()
        if self.pressed is not None and now - self.pressed >= self.settings.hold:
            self.begin()
        if self.down:
            if u32.GetAsyncKeyState(self.settings.key) & 0x8000:
                self.seen = now
            elif now - self.seen > 0.3:        # e.g. the screen was locked while the key was held
                log("the release of the key never arrived")
                self.on_key(self.settings.key, False)
        if self.clip:
            left = self.settings.max_secs - (now - self.clip.started)
            if left <= 0:
                log("stopped at max_seconds")
                self.finish()
            elif left <= 10:
                self.card.show(f"●  listening… {left:.0f}s left")

    def begin(self):
        pressed, self.pressed, clip = self.pressed, None, None
        try:
            clip = Clip()
            clip.delay = clip.started - pressed
            self.server.take()
        except Exception as e:
            log("could not start:", repr(e))
            if clip:
                clip.close()
            self.card.show("no microphone or no speech model, see dictate.log", 3)
            return
        self.clip = clip
        self.show()

    def cancel(self):
        clip, self.clip = self.clip, None
        clip.close()
        self.server.give_back()
        self.show()

    def finish(self):
        if time.monotonic() - self.clip.started < MIN_SECS:
            self.cancel()
            return
        clip, self.clip = self.clip, None
        clip.close()
        self.clips.put(clip)
        self.show()

    def show(self, note=None):
        if self.clip:
            self.card.show("●  listening…")
        elif self.clips.unfinished_tasks:
            self.card.show("transcribing…")
        elif note:
            self.card.show(note, 2)
        else:
            self.card.hide()

    # -- worker thread

    def work(self):
        while True:
            clip, note = self.clips.get(), None
            try:
                note = self.handle(clip)
            except Exception as e:
                log("error, the recording is in last.wav:", repr(e))
                note = "that didn't work, see dictate.log"
                with open(here("last.wav"), "wb") as f:        # nothing said is lost: --transcribe last.wav
                    f.write(clip.wav())
            self.server.give_back()
            self.clips.task_done()
            self.show(note)

    def handle(self, clip):
        wav = clip.wav()
        if self.settings.debug:
            with open(here("last.wav"), "wb") as f:
                f.write(wav)
        started = time.monotonic()
        try:
            self.server.wait()
            loaded = time.monotonic()
            heard = self.server.transcribe(wav)
        except Exception as e:                 # e.g. a game took the GPU memory: once more with a fresh server
            log("again after:", repr(e))
            self.server.restart()
            self.server.wait()
            loaded = time.monotonic()
            heard = self.server.transcribe(wav)
        text = words.apply_fixes(heard, here("fixes.txt"))
        log(f"{clip.seconds:.1f}s clip: listening {clip.delay:.2f}s after the press, waited {loaded - started:.2f}s for the model, transcribed in "
            f"{time.monotonic() - loaded:.2f}s, {time.monotonic() - clip.released:.2f}s since the key was released, "
            f"{len(text)} characters" + (f": {heard!r}" if self.settings.debug else ""))
        if words.is_junk(text):
            return "didn't catch that"
        text, send = words.split_send(text, self.settings.send_word)
        window = u32.GetForegroundWindow()
        if text:
            type_text(text)
        if send:
            self.press_enter(window)

    def press_enter(self, window):
        """Only in the window that got the text, and not while the key is down: Shift+Enter is a new line."""
        time.sleep(0.3)                        # an Enter right behind the text looks like part of a paste
        while self.down:
            time.sleep(0.05)
        if u32.GetForegroundWindow() == window:
            send_keys([(VK_RETURN, 0x1C, 0), (VK_RETURN, 0x1C, KEY_UP)])
        else:
            log("no Enter: another window is in front now")


def main():
    settings = Settings()
    if "--transcribe" in sys.argv:
        server = Server(settings)
        with open(sys.argv[-1], "rb") as f:
            wav = f.read()
        server.take()
        try:
            server.wait()
            print(server.transcribe(wav))
        finally:
            server.give_back()
        return
    k32.CreateMutexW(None, False, "dictate-windows")     # Windows holds it until the program ends
    if ctypes.get_last_error() == 183:         # already running
        return
    free_the_shift_key(settings.key)
    card = Card()
    Dictate(settings, card).start()
    card.root.mainloop()


if __name__ == "__main__":
    main()
