# The engine for PCs without an NVIDIA card: NVIDIA's Parakeet model on the processor, through sherpa-onnx.
# Whisper always works through a 30 second window, which takes a processor 10 s or more however short the clip is.
# Parakeet only works through what was said.
# It answers the same two requests as whisper-server (GET / and POST /inference), so dictate.pyw treats both alike.
#   python parakeet.py <model folder> <port> <word list>
import os, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import sherpa_onnx

import words

MODEL, PORT, VOCAB = sys.argv[1], int(sys.argv[2]), sys.argv[3]
RATE = 16000


def load():
    # The word list needs a bpe.vocab file. The model comes without one, but it can be made from its tokens.
    vocab = os.path.join(MODEL, "bpe.vocab")
    if not os.path.exists(vocab):
        with open(os.path.join(MODEL, "tokens.txt"), encoding="utf-8") as f:
            rows = [line.split()[0] + "\t-1.0\n" for line in f if line.strip()]
        with open(vocab + ".new", "w", encoding="utf-8", newline="\n") as f:
            f.writelines(rows)
        os.replace(vocab + ".new", vocab)
    # The word list only counts in beam search. Two paths hear the same as four in a third less time.
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=os.path.join(MODEL, "encoder.int8.onnx"), decoder=os.path.join(MODEL, "decoder.int8.onnx"),
        joiner=os.path.join(MODEL, "joiner.int8.onnx"), tokens=os.path.join(MODEL, "tokens.txt"),
        model_type="nemo_transducer", num_threads=min(4, os.cpu_count() or 4),
        decoding_method="modified_beam_search", max_active_paths=2,
        modeling_unit="bpe", bpe_vocab=vocab, hotwords_score=2.5)


def louder(audio):
    """Some microphones record very quietly. The 99.5th percentile and not the peak, so that a click of the key
    doesn't decide it."""
    level = float(np.percentile(np.abs(audio), 99.5)) if len(audio) else 0.0
    return np.clip(audio * min(0.3 / max(level, 1e-4), 40), -1, 1)


def pieces(audio, longest=30, earliest=20):
    """A long clip is cut at the quietest moment between 20 and 30 s, so memory and time stay in proportion."""
    step = RATE // 10
    while len(audio) > longest * RATE:
        part = audio[earliest * RATE:longest * RATE]
        energy = np.square(part[:len(part) // step * step]).reshape(-1, step).mean(axis=1)
        energy = np.convolve(energy, np.ones(3) / 3, mode="same")
        cut = earliest * RATE + int(energy[1:-1].argmin() + 1) * step + step // 2
        yield audio[:cut]
        audio = audio[cut:]
    yield audio


def samples(body):
    """The 16-bit samples of the wav file inside the form."""
    wav = body[body.index(b"RIFF"):]
    at = wav.index(b"data") + 4
    size = int.from_bytes(wav[at:at + 4], "little")
    raw = wav[at + 4:at + 4 + size]
    return np.frombuffer(raw[:len(raw) // 2 * 2], "<i2").astype(np.float32) / 32768


def usable(word):
    """One word with a character the model doesn't have switches the whole list off, and a part that starts with ":"
    is read as a number, so those are left out."""
    return set(word) - {" "} <= letters and "/" not in word and not any(part[0] == ":" for part in word.split())


def transcribe(audio):
    hotwords = "/".join(word for word in words.lines(VOCAB) if usable(word)) or None
    silence, out = np.zeros(int(0.3 * RATE), np.float32), []      # without it, short clips lose their first and last word
    for piece in pieces(louder(audio)):
        stream = model.create_stream(hotwords=hotwords)
        stream.accept_waveform(RATE, np.concatenate([silence, piece, silence]))
        model.decode_stream(stream)
        out.append(stream.result.text.strip())
    return " ".join(text for text in out if text)


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, text):
        data = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(200, "ready\n")

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try:
            with one_at_a_time:
                text = transcribe(samples(body))
        except Exception as e:
            print("failed:", repr(e), file=sys.stderr, flush=True)
            self.reply(500, "")
        else:
            self.reply(200, text + "\n")

    def log_message(self, *_):
        pass


with open(os.path.join(MODEL, "tokens.txt"), encoding="utf-8") as tokens:
    letters = set("".join(line.split()[0] for line in tokens if line.strip() and not line.startswith("<")))
model, one_at_a_time = load(), threading.Lock()
ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()      # the port opens only once the model is loaded
