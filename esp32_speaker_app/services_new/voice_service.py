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
import os
import wave

# Speech engine (environment variables, all optional):
#   AURA_STT_ENGINE    auto (default) | faster | openai
#                      "faster" = faster-whisper: several times faster on a Raspberry Pi
#                      (pip3 install --break-system-packages faster-whisper)
#                      "openai" = the original openai-whisper
#   AURA_WHISPER_MODEL tiny | base | small   (default: base for faster-whisper, tiny for openai-whisper)
#   AURA_STT_LANGUAGE  e.g. en  (default: detect automatically)
_model = None
_engine = None


def _get_model():
    global _model, _engine
    if _model is not None:
        return _model

    preference = os.environ.get("AURA_STT_ENGINE", "auto").strip().lower()
    size = os.environ.get("AURA_WHISPER_MODEL", "").strip()

    if preference in ("auto", "faster"):
        try:
            from faster_whisper import WhisperModel
            _model = WhisperModel(size or "base", device="cpu", compute_type="int8")
            _engine = "faster"
            return _model
        except ImportError:
            if preference == "faster":
                raise

    import whisper
    _model = whisper.load_model(size or "tiny")
    _engine = "openai"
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
    language = os.environ.get("AURA_STT_LANGUAGE", "").strip() or None

    if _engine == "faster":
        segments, _info = model.transcribe(audio, language=language, beam_size=1)
        return " ".join(segment.text.strip() for segment in segments).strip()

    result = model.transcribe(audio, language=language, fp16=False)
    return (result.get("text") or "").strip()
