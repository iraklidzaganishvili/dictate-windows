# dictate-windows

Hold Right Shift, talk, let go. What you said is typed where your cursor is, in any program.

![A small card says "listening…" at the bottom of the screen](docs/listening.png)

The speech model runs on your own PC, so nothing you say leaves it. On my RTX 3080 the first version had a sentence there about half a second after I let go of the key, and this one uses a larger version of the same model. The model is only in memory when it's needed, see below.

It also works on a laptop without a graphics card. On mine (Core i7-1165G7) a 3 second sentence is transcribed in about 0.8 seconds, measured with the same engine on Linux.

## Install

You need Windows 10 or 11 and [Python](https://www.python.org/downloads/) 3.10 or newer (from python.org, the Microsoft Store version doesn't work here). Download this repository (Code > Download ZIP) and unzip it, or clone it, then open a terminal in the folder and run:

    powershell -ExecutionPolicy Bypass -File install.ps1

It doesn't need administrator rights (if Whisper needs the Microsoft Visual C++ runtime and you don't have it, the script stops and says how to install that, which may ask for them). It downloads the speech model for your PC, checks it against a known checksum, puts everything in `%LOCALAPPDATA%\dictate`, and starts with Windows from then on.

| | Model | Languages | Download |
|---|---|---|---|
| With an NVIDIA graphics card (4 GB or more) | [Whisper large-v3-turbo](https://github.com/ggml-org/whisper.cpp) | about 100 | 2.3 GB |
| Any other PC or laptop, on the processor | [Parakeet 0.6B](https://huggingface.co/nvidia/parakeet-unified-en-0.6b) | English | 700 MB |

The script looks at your graphics card and picks one. To use Parakeet anyway, add `-Engine parakeet` to the command. For another language without an NVIDIA card there is `-Engine whisper`, but expect to wait 10 seconds or more for a sentence.

`uninstall.ps1` removes all of it.

## Using it

- It listens from the moment you press the key. Pressing any other key while you hold it cancels the recording, so a capital letter with Right Shift still works. If you type that way a lot, `hold = 0.25` in the settings makes it wait a quarter of a second first.
- You can start the next sentence while the last one is still being written. They are typed in order.
- Names and jargon it should know go in `vocab.txt`, one on each line. If it still gets a word wrong every time, add a line like `get hub => GitHub` to `fixes.txt`.
- With `send_word = done` in the settings, ending with "Done." presses Enter for you, which sends a chat message. "Tell me when you're done" stays text.

The settings are in `config.ini`: another key, another language or model, how long the model stays loaded. Copy [`config.example.ini`](config.example.ini) to that name in `%LOCALAPPDATA%\dictate`, where each one is explained, and run `install.ps1` again to restart it.

It can't type into a program that runs as administrator, because Windows doesn't let normal programs do that.

To update, download the repository again and run `install.ps1`. It keeps your settings and word lists.

## If something goes wrong

Look at `dictate.log` in `%LOCALAPPDATA%\dictate` first. It has a line for every recording with how long each step took, and the errors. If it mishears you, put `debug = yes` in the settings, and it also writes down what the model heard.

Without `debug` your words are not written to the log. A recording is only kept when it could not be transcribed or typed, so that it isn't lost: the newest one is `last.wav` in the same folder.

## What was hard about it

- Holding Right Shift for 8 seconds is a Windows shortcut for Filter Keys, and pressing Shift five times is one for Sticky Keys. Both open a window in the middle of a sentence, so the program turns those two shortcuts off until you sign out. If you use either feature, it is left alone.
- Whisper always works through 30 seconds of sound, even if you said two words. A graphics card doesn't mind, but on the processors of GitHub's test machines a sentence took anywhere from 7 to 29 seconds. Parakeet only works through what was said and needs about 1 second there, so that is what a PC without an NVIDIA card gets.
- Parakeet transcribes a sentence in under a second on my laptop, but needs 4 seconds to load. So it stays in memory (about 1 GB) and leaves after 15 minutes without a sentence. Whisper leaves the graphics card right after each sentence instead, since it loads while you talk and a game may need the memory. `keep_loaded` in the settings changes both.
- Whisper hears "Thank you." in silence. A small second model (Silero VAD) finds the parts with speech first, and if there are none, nothing is typed.
- On an unclear recording Whisper starts over several times, which took 3 seconds instead of a fraction of one. The server has a switch against it but ignores it, it has to be asked for in every request.
- After a restart the first sentence had to wait up to 10 seconds, because the model was not in memory yet. Now it is loaded once when you sign in, and Windows keeps the files around.
- If the model stops while you are talking, for example because a game took the graphics memory, it is started again and the same recording is used. Nothing has to be said twice.

## Tests

[`tests/e2e.py`](tests/e2e.py) runs on GitHub's Windows machines on every push. It installs the program, speaks into a virtual microphone with the Windows voice, holds the real key and reads what was typed. Both models are tested there, but those machines have no graphics card, so Whisper runs on the processor. For the NVIDIA version they only show that it installs and that the model loads.

## Who made it

My brother made the first version. This one is built with AI coding agents (mostly Claude Code).
