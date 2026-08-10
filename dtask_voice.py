#!/usr/bin/env python3
"""Offline speech-to-text for the dtask bots, using Vosk.

Requirements (only when you actually use the bots):
  pip install vosk        # Python bindings
  ffmpeg on your PATH       # `sudo apt install ffmpeg` on Debian/Ubuntu

On first use it auto-downloads the small Spanish model (~40 MB) into
~/.cache/dtask/ unless DTASK_VOSK_MODEL points at an existing model dir.
"""

import json
import os
import subprocess
import sys
import tempfile
import urllib.request
import wave
import zipfile

MODEL_NAME = "vosk-model-small-es-0.42"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"

_MODEL = None  # cached Vosk Model; loading is slow, so keep it across calls


def _cache_dir():
    return os.path.expanduser(os.environ.get("DTASK_BOT_DIR", "~/.cache/dtask"))


def model_dir():
    """Resolve the Vosk model directory, downloading it on first use."""
    env = os.environ.get("DTASK_VOSK_MODEL")
    if env and os.path.isdir(env):
        return env
    cache = _cache_dir()
    path = os.path.join(cache, MODEL_NAME)
    if os.path.isdir(path):
        return path
    os.makedirs(cache, exist_ok=True)
    zip_path = os.path.join(cache, MODEL_NAME + ".zip")
    print(f"dtask: downloading Vosk Spanish model (~40 MB)…", file=sys.stderr)
    urllib.request.urlretrieve(MODEL_URL, zip_path)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(cache)
    os.remove(zip_path)
    return path


def _to_wav(src):
    """Convert any audio file to 16 kHz mono WAV via ffmpeg. Returns the path."""
    dst = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", src, "-ar", "16000", "-ac", "1", "-f", "wav", dst],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError as e:
        raise RuntimeError("ffmpeg no está instalado (necesario para audio).") from e
    except subprocess.CalledProcessError as e:
        raise RuntimeError("ffmpeg no pudo decodificar el audio (¿formato raro?)") from e
    return dst


def _model():
    global _MODEL
    if _MODEL is None:
        try:
            from vosk import Model
        except ImportError as e:
            raise RuntimeError("Vosk no está instalado. Ejecuta: pip install vosk") from e
        _MODEL = Model(model_dir())
    return _MODEL


def transcribe(path):
    """Recognize text from an audio file. Returns '' for silent/unintelligible audio."""
    wav = _to_wav(path)
    try:
        try:
            from vosk import KaldiRecognizer
        except ImportError as e:
            raise RuntimeError("Vosk no está instalado. Ejecuta: pip install vosk") from e
        rec = KaldiRecognizer(_model(), 16000)
        parts = []
        with wave.open(wav, "rb") as wf:
            while True:
                data = wf.readframes(4000)
                if not data:
                    break
                if rec.AcceptWaveform(data):
                    parts.append(json.loads(rec.Result()).get("text", ""))
        parts.append(json.loads(rec.FinalResult()).get("text", ""))
        return " ".join(p for p in parts if p).strip()
    finally:
        try:
            os.remove(wav)
        except OSError:
            pass


if __name__ == "__main__":
    # `python3 transcribe.py path.ogg` — handy for trying it standalone.
    if len(sys.argv) != 2:
        sys.exit("usage: transcribe.py <audio-file>")
    print(transcribe(sys.argv[1]))
