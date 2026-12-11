"""AURA Phase 2 - local Whisper speech-to-text.

The browser records raw audio with the Web Audio API and ships it here as a
plain 16-bit PCM WAV blob (see static/js/assistant.js). We decode that with
the stdlib `wave` module and hand Whisper a numpy float32 array directly -
this avoids needing an ffmpeg install just for audio decoding.

whisper/numpy are imported lazily so a machine that hasn't installed them
yet can still run the rest of the app; the /chat/voice route in app.py
treats any exception from here as "voice unavailable".
"""

import io
import wave

_model = None


def _get_model():
    global _model
    if _model is None:
        import whisper
        _model = whisper.load_model("base")
    return _model


def _wav_bytes_to_float32(wav_bytes):
    import numpy as np

    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        channels = wf.getnchannels()
        sample_rate = wf.getframerate()
        sample_width = wf.getsampwidth()
        frames = wf.readframes(wf.getnframes())

    if sample_width != 2:
        raise ValueError("Expected 16-bit PCM WAV audio, got sample width {}.".format(sample_width))

    audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0

    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)

    if sample_rate != 16000:
        duration = len(audio) / float(sample_rate)
        target_len = max(1, int(round(duration * 16000)))
        orig_idx = np.linspace(0, len(audio) - 1, num=len(audio))
        target_idx = np.linspace(0, len(audio) - 1, num=target_len)
        audio = np.interp(target_idx, orig_idx, audio).astype(np.float32)

    return audio


def transcribe_wav(wav_bytes):
    """Transcribe 16-bit PCM WAV bytes into text. Returns "" for silence
    that's too short to be worth sending to the model."""
    audio = _wav_bytes_to_float32(wav_bytes)
    if audio.size < 1600:  # under ~0.1s at 16kHz
        return ""

    model = _get_model()
    result = model.transcribe(audio, fp16=False)
    return (result.get("text") or "").strip()
