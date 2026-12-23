# Presses the real key, speaks into a virtual microphone and reads what arrives in a window. It runs on GitHub's
# Windows machines (.github/workflows/test.yml) after install.ps1, with VB-CABLE as the sound card: what is played into
# "CABLE Input" is what the default microphone hears. The voice is the one that comes with Windows.
#   python e2e.py <group>       groups: typing, talking, trouble
import importlib.machinery, importlib.util, os, subprocess, sys, tempfile, threading, time, tkinter as tk, wave

import numpy as np
import psutil
import sounddevice as sd

DIR = os.path.join(os.environ["LOCALAPPDATA"], "dictate")
sys.path.insert(0, DIR)
loader = importlib.machinery.SourceFileLoader("dictate", os.path.join(DIR, "dictate.pyw"))
dictate = importlib.util.module_from_spec(importlib.util.spec_from_loader("dictate", loader))
loader.exec_module(dictate)

RSHIFT, SCAN = 0xA1, 0x36
PHRASES = {
    "question": "What can you do for your country?",
    "tests": "Please run all of the tests again. Done.",
    "first": "The first message is about the weather in the mountains.",
    "second": "The second message is about music.",
    "long": "This is a longer recording. It goes on for more than eight seconds, because Windows has a shortcut "
            "that wakes up when the right shift key is held for that long, and it must not get in the way.",
}


def make_speech(folder):
    script = "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
    for name, text in PHRASES.items():
        script += f"$s.SetOutputToWaveFile('{folder}\\{name}.wav'); $s.Speak('{text}'); "
    subprocess.run(["powershell", "-NoProfile", "-Command", script + "$s.Dispose()"], check=True)


def wait_for_the_first_load():
    end = time.monotonic() + 60
    while time.monotonic() < end:
        with open(dictate.LOG_PATH, encoding="utf-8") as f:
            if "the first load" in f.read():
                return
        time.sleep(0.5)
    raise TimeoutError("the program did not start")


def key(vk, down, scan=0):
    dictate.send_keys([(vk, scan, 0 if down else dictate.KEY_UP)])


class Test:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Notes")
        self.root.state("zoomed")
        self.text = tk.Text(self.root, font=("Segoe UI", 16), wrap="word", padx=24, pady=16, borderwidth=0)
        self.text.pack(fill="both", expand=True)
        self.folder = tempfile.mkdtemp()
        make_speech(self.folder)
        self.speaker = next(i for i, d in enumerate(sd.query_devices())
                            if d["name"].startswith("CABLE In") and d["max_output_channels"] and d["hostapi"] == 0)
        self.focus()

    def focus(self):
        self.root.attributes("-topmost", True)
        self.root.deiconify()
        self.root.focus_force()
        self.text.focus_force()
        self.wait(0.5)
        self.window = dictate.u32.GetForegroundWindow()

    def wait(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)

    def content(self): return self.text.get("1.0", "end-1c")
    def clear(self): self.text.delete("1.0", "end")

    def say(self, name):
        with wave.open(os.path.join(self.folder, name + ".wav")) as w:
            audio, rate = np.frombuffer(w.readframes(w.getnframes()), np.int16), w.getframerate()
        sd.play(audio, rate, device=self.speaker)
        self.wait(len(audio) / rate + 0.4)

    def press(self): key(RSHIFT, True, SCAN)
    def release(self): key(RSHIFT, False, SCAN)

    def dictate(self, name):
        self.press()
        self.wait(0.9)
        self.say(name)
        self.release()

    def until(self, check, what, seconds=45):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.wait(0.1)
            if check(self.content()):
                return
        raise AssertionError(f"{what}; the window has: {self.content()!r}")

    def stays(self, expected, seconds):
        self.wait(seconds)
        assert self.content() == expected, f"expected {expected!r}, the window has {self.content()!r}"

    def servers(self):
        """The processes of the speech model, whichever engine is installed."""
        found = []
        for process in psutil.process_iter():
            try:
                if process.name() == "whisper-server.exe" or (
                        process.name() == "python.exe" and any("parakeet.py" in part for part in process.cmdline())):
                    found.append(process)
            except psutil.Error:
                pass
        return found

    def clips(self):
        with open(dictate.LOG_PATH, encoding="utf-8") as f:
            return f.read().count("s clip: ")

    def picture(self, name):
        from PIL import ImageGrab
        os.makedirs("pictures", exist_ok=True)
        ImageGrab.grab().save(f"pictures/{name}.png")


# ---- group "typing": the key, the text and the word lists

def a_sentence_is_typed(t):
    with open(os.path.join(DIR, "fixes.txt"), "a", encoding="utf-8") as f:
        f.write("country => c\u00f6untry \u2713\n")          # also shows that any character can be typed
    t.text.insert("end", "Ideas for Friday\n\n")
    t.press()
    t.wait(0.9)
    threading.Timer(0.8, t.picture, ("listening",)).start()      # the picture in the README
    t.say("question")
    t.release()
    t.until(lambda s: "do for your c\u00f6untry \u2713" in s, "the sentence did not arrive")
    assert dictate.u32.GetForegroundWindow() == t.window, "the card took the focus"


def capital_letters_still_work(t):
    t.until(lambda _: not t.servers(), "the speech model is still running")
    before = t.clips()
    t.press(); key(0x41, True); key(0x41, False); t.release()
    t.stays("A", 3)
    assert t.clips() == before, "a capital letter was taken for a recording"
    if dictate.Settings().hold:
        assert not t.servers(), "a capital letter started the speech model"


def talking_right_after_the_press(t):
    t.press()
    t.wait(max(0.15, dictate.Settings().hold + 0.4))
    t.say("second")
    t.release()
    t.until(lambda s: "the second message is about music" in s.lower(), "the first word was lost")


def another_key_cancels(t):
    t.press()
    t.wait(1)
    assert t.servers(), "holding the key did not start the speech model"
    key(0x42, True); key(0x42, False)
    t.wait(0.3)
    t.release()
    t.stays("B", 4)


def the_send_word_presses_enter(t):
    t.dictate("tests")
    t.until(lambda s: s.endswith("\n"), "no Enter")
    said = t.content().lower()
    assert "tests again" in said and "done" not in said, said


# ---- group "talking": several clips, long clips, silence

def two_clips_in_a_row(t):
    t.dictate("first")
    t.wait(0.2)
    t.dictate("second")                    # the first one is still being transcribed
    t.until(lambda s: "music" in s.lower(), "the second clip did not arrive")
    said = t.content().lower()
    assert 0 <= said.find("weather") < said.find("music"), said


def silence_types_nothing(t):
    t.press()
    t.wait(3)
    t.release()
    t.stays("", 12)


def nine_seconds_and_no_filter_keys(t):
    t.dictate("long")
    t.until(lambda s: "get in the way" in s.lower(), "the long clip did not arrive", 60)
    assert dictate.u32.GetForegroundWindow() == t.window, "a Windows dialog took the focus"
    for get, fields in ((0x32, 6), (0x3A, 2)):
        data = (dictate.wt.DWORD * fields)(fields * 4)
        dictate.u32.SystemParametersInfoW(get, fields * 4, data, 0)
        assert not data[1] & 4, f"the shortcut of setting {get:#x} is still on"


def the_model_stays_loaded(t):
    if os.path.exists(os.path.join(DIR, "bin")):
        return                             # Whisper leaves at once
    t.dictate("second")
    t.until(lambda s: "music" in s.lower(), "the first clip did not arrive")
    before = {process.pid for process in t.servers()}
    t.dictate("second")
    t.until(lambda s: s.lower().count("music") == 2, "the next clip did not arrive")
    assert before and before == {process.pid for process in t.servers()}, "the model was loaded again"


def nothing_runs_afterwards(t):
    t.until(lambda _: not t.servers(), "the speech model is still running", 20)     # keep_loaded is 12 s in the test


# ---- group "trouble": things that go wrong

def the_server_dies_while_talking(t):
    t.press()
    t.wait(0.9)
    assert t.servers()
    for process in t.servers():
        try:
            process.kill()
        except psutil.NoSuchProcess:           # Python in a venv is two processes, and they end together
            pass
    t.say("second")
    t.release()
    t.until(lambda s: "music" in s.lower(), "the clip was lost", 60)


def enter_only_in_the_same_window(t):
    other = tk.Toplevel(t.root)
    box = tk.Text(other)
    box.pack()
    t.focus()
    t.dictate("tests")
    t.until(lambda s: "again" in s.lower(), "the sentence did not arrive")
    other.attributes("-topmost", True)
    other.focus_force()
    box.focus_force()
    t.wait(1.5)
    assert box.get("1.0", "end-1c") == "" and not t.content().endswith("\n"), "Enter went to the wrong window"
    other.destroy()
    t.focus()


def a_second_copy_does_nothing(t):
    again = subprocess.run([os.path.join(DIR, r"venv\Scripts\python.exe"), os.path.join(DIR, "dictate.pyw")],
                           timeout=20)
    assert again.returncode == 0


def the_server_goes_when_the_program_is_killed(t):
    t.press()
    t.wait(1)
    assert t.servers()
    subprocess.run(["taskkill", "/f", "/im", "pythonw.exe"], check=True, capture_output=True)
    t.wait(1)
    t.release()
    assert not t.servers(), "the speech model was left behind"


GROUPS = {
    "typing": [a_sentence_is_typed, talking_right_after_the_press, capital_letters_still_work, another_key_cancels,
               the_send_word_presses_enter],
    "talking": [two_clips_in_a_row, silence_types_nothing, nine_seconds_and_no_filter_keys,
                the_model_stays_loaded, nothing_runs_afterwards],
    "trouble": [the_server_dies_while_talking, enter_only_in_the_same_window, a_second_copy_does_nothing,
                the_server_goes_when_the_program_is_killed],
}


def main():
    failed = 0
    wait_for_the_first_load()
    test = Test()
    for scenario in GROUPS[sys.argv[1]]:
        test.clear()
        started = time.monotonic()
        try:
            scenario(test)
            print(f"ok    {scenario.__name__}  ({time.monotonic() - started:.1f}s)", flush=True)
        except Exception as e:
            failed += 1
            print(f"FAIL  {scenario.__name__}: {type(e).__name__}: {e}", flush=True)
            test.picture(scenario.__name__)
            test.release()
            test.wait(2)
    sys.exit(1 if failed else 0)


main()
