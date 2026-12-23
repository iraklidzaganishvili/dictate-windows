# dictate-windows

Hold Right Shift, talk, let go. What you said is typed where your cursor is, in any program.

![A small card says "listening…" at the bottom of the screen](docs/listening.png)

The speech model is [Whisper](https://github.com/ggml-org/whisper.cpp) and it runs on your own PC, so nothing you say leaves it. On my RTX 3080 a sentence is there about half a second after I let go of the key. The model is loaded while you talk and removed right after, so it takes no memory or GPU while you do something else.

## Install

You need Windows 10 or 11 and [Python](https://www.python.org/downloads/) 3.10 or newer (from python.org, the Microsoft Store version doesn't work here). Download this repository (Code > Download ZIP) and unzip it, or clone it, then open a terminal in the folder and run:

    powershell -ExecutionPolicy Bypass -File install.ps1

It doesn't need administrator rights. It downloads Whisper and the model, checks both against known checksums, puts everything in `%LOCALAPPDATA%\dictate`, and starts with Windows from then on.

| | Model | Download |
|---|---|---|
| NVIDIA graphics card | large-v3-turbo | about 2.3 GB |
| Anything else (runs on the processor) | small.en, English only | about 200 MB |

AMD and Intel graphics cards aren't used, because whisper.cpp has no ready Windows build for them. If your NVIDIA card is too old or too small, add `-Cpu` to the command.

`uninstall.ps1` removes all of it.

## Using it

- Hold the key for a quarter of a second, until the card shows up, then talk. A capital letter with Right Shift still works as before, and pressing any other key while you hold it cancels the recording.
- You can start the next sentence while the last one is still being written. They are typed in order.
- Names and jargon it should know go in `vocab.txt`, one on each line. If it still gets a word wrong every time, add a line like `get hub => GitHub` to `fixes.txt`.
- With `send_word = done` in the settings, ending with "Done." presses Enter for you, so a chat message is sent without touching the keyboard. "Tell me when you're done" stays text.

The settings are in `config.ini`: another key, no waiting before it listens, another language or model. Copy [`config.example.ini`](config.example.ini) to that name in `%LOCALAPPDATA%\dictate`, where each one is explained, and run `install.ps1` again to restart it.

It can't type into a program that runs as administrator, because Windows doesn't let normal programs do that.

## What was hard about it

- Holding Right Shift for 8 seconds is a Windows shortcut for Filter Keys, and pressing Shift five times is one for Sticky Keys. Both open a window in the middle of a sentence, so the program turns those two shortcuts off until you sign out. If you use either feature, it is left alone.
- Whisper hears "Thank you." in silence. A small second model (Silero VAD) finds the parts with speech first, and if there are none, nothing is typed.
- On an unclear recording Whisper starts over several times, which took 3 seconds instead of a fraction of one. The server has a switch against it but ignores it, it has to be asked for in every request.
- After a restart the first load took up to 10 seconds, all of it reading from the disk. Now that happens once when you sign in, and Windows keeps the files in memory.
- If Whisper stops while you are talking, for example because a game took the graphics memory, it is started again and the same recording is used. Nothing has to be said twice.

## Tests

[`tests/e2e.py`](tests/e2e.py) runs on GitHub's Windows machines on every push. It installs the program, speaks into a virtual microphone with the Windows voice, holds the real key and reads what was typed. Those machines have no graphics card, so the NVIDIA version is the part it doesn't cover.

## Who made it

My brother made the first version. This one is built with AI coding agents (mostly Claude Code).
