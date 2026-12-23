"""Offline CPU speech engines. Models are prepared explicitly, never pulled at request time."""
import io
import os
from pathlib import Path
import threading
import wave
import numpy as np
from app.ai.tts import PluggableTTS, detect_text_language


def decode_wav(data: bytes):
    if len(data) > 960044:
        raise ValueError('Audio must be at most 30 seconds of 16 kHz mono PCM')
    try:
        with wave.open(io.BytesIO(data), 'rb') as wav:
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, 16000):
                raise ValueError('Expected 16 kHz mono PCM16 WAV')
            pcm = wav.readframes(480001)
    except (wave.Error, EOFError) as error:
        raise ValueError('Invalid PCM WAV') from error
    if len(pcm) < 3200 or len(pcm) > 960000 or len(pcm) % 2:
        raise ValueError('Audio duration must be 0.1–30 seconds')
    return np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768.0


def normalize_audio(audio: np.ndarray) -> np.ndarray:
    """Remove DC offset and boost quiet microphone speech without amplifying dead silence."""
    if audio.size == 0:
        return audio
    centered = audio - float(np.mean(audio))
    peak = float(np.max(np.abs(centered)))
    if peak < 0.003:
        return audio
    gain = min(15.0, 0.65 / peak)
    if gain <= 1.05:
        return centered.astype(np.float32)
    return np.clip(centered * gain, -1.0, 1.0).astype(np.float32)


class SpeechEngines:
    def __init__(self):
        self.model = None
        self.lock = threading.Lock()
        configured = os.environ.get('WHISPER_MODEL_PATH', '/data/models/whisper-base')
        if not Path(configured, 'model.bin').exists():
            for alt in ('/data/models/whisper-base', '/data/models/whisper-small', '/data/models/whisper-turbo'):
                if Path(alt, 'model.bin').exists():
                    configured = alt
                    break
        self.model_path = configured
        self.device = os.environ.get('WHISPER_DEVICE', 'cpu')
        self.compute_type = os.environ.get('WHISPER_COMPUTE_TYPE', 'int8')
        self.cpu_threads = int(os.environ.get('WHISPER_CPU_THREADS', '4'))
        self.beam_size = int(os.environ.get('WHISPER_BEAM_SIZE', '1'))
        self.tts = PluggableTTS()

    def status(self):
        return {
            'stt': 'loaded' if self.model else ('ready' if Path(self.model_path, 'model.bin').exists() else 'model_missing'),
            'stt_model': Path(self.model_path).name,
            'stt_device': self.device,
            'stt_compute_type': self.compute_type,
            'vad': 'silero-onnx-cpu',
            'tts': self.tts.primary_name(),
            'tts_engines': self.tts.engines(),
            'languages': ['en', 'hi', 'bn'],
        }

    def speech_regions(self, audio):
        from faster_whisper.vad import get_speech_timestamps, VadOptions
        prepared = normalize_audio(audio)
        return get_speech_timestamps(
            prepared,
            VadOptions(threshold=0.30, min_speech_duration_ms=150, min_silence_duration_ms=600, speech_pad_ms=250),
        )

    def transcribe(self, audio, language='auto'):
        from faster_whisper import WhisperModel
        prepared = normalize_audio(audio)
        with self.lock:
            regions = self.speech_regions(prepared)
            if not regions:
                return {'text': '', 'language': language, 'speech_detected': False}
            if self.model is None:
                self.model = WhisperModel(
                    self.model_path,
                    device=self.device,
                    compute_type=self.compute_type,
                    cpu_threads=self.cpu_threads,
                    local_files_only=True,
                )
            start_idx = max(0, int(regions[0]['start']) - 800)
            end_idx = min(len(prepared), int(regions[-1]['end']) + 800)
            clipped = prepared[start_idx:end_idx] if end_idx > start_idx else prepared
            # whisper-base emits cleaner Romanized Banglish/Hinglish with auto detection than forced bn/hi.
            whisper_lang = None if (language == 'auto' or ('base' in Path(self.model_path).name and language in ('hi', 'bn'))) else language
            segments, info = self.model.transcribe(
                clipped,
                language=whisper_lang,
                beam_size=self.beam_size,
                no_repeat_ngram_size=3,
                vad_filter=False,
                condition_on_previous_text=False,
            )
            text = ' '.join(s.text.strip() for s in segments).strip()
            lang_alias = {'ur': 'hi', 'as': 'bn'}.get(info.language, info.language)
            fallback_lang = language if language in ('en', 'hi', 'bn') else (lang_alias if lang_alias in ('en', 'hi', 'bn') else 'en')
            detected = detect_text_language(text, fallback=fallback_lang)
            return {'text': text, 'language': detected, 'speech_detected': True}

    def synthesize(self, text, language='auto'):
        return self.tts.synthesize(text, language)
