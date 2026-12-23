"""Pluggable local CPU text-to-speech with Piper neural voices and eSpeak NG fallback."""
import io
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import wave

BENGALI_RE = re.compile(r'[\u0980-\u09FF]')
DEVANAGARI_RE = re.compile(r'[\u0900-\u097F]')
TOKEN_RE = re.compile(r"[a-z]+")

BANGLISH_CUES = {
    'amar', 'ami', 'tumi', 'apni', 'bolben', 'bolun', 'korben', 'korte', 'koro',
    'ache', 'achhe', 'ashche', 'hobe', 'jodi', 'ekta', 'ekhon', 'kaal', 'ajke',
    'dorkar', 'joruri', 'khub', 'bhalo', 'namaskar', 'nomoshkar', 'shumon',
    'jonno', 'barite', 'kotha', 'baje', 'thakben', 'parben', 'kemon', 'kothay',
    'amake', 'toke', 'apnake', 'dadake', 'bhaiya', 'kaku', 'dada', 'ma',
}

HINGLISH_CUES = {
    'mera', 'naam', 'hai', 'hain', 'bolna', 'bata', 'batana', 'karna', 'karo',
    'kijiye', 'aaj', 'abhi', 'zaroori', 'bahut', 'namaste', 'aap', 'mujhe',
    'hum', 'tum', 'baat', 'theek', 'thik', 'chahiye', 'bhejna', 'bhai', 'kal',
}

DEFAULT_PIPER_FILES = {
    'en': 'en_US-lessac-medium.onnx',
    'hi': 'hi_IN-priyamvada-medium.onnx',
    'bn': 'bn_BD-google-medium.onnx',
}


def detect_text_language(text: str, fallback: str = 'en') -> str:
    """Infer en/hi/bn from Unicode script and Romanized Banglish/Hinglish cues."""
    bn_count = len(BENGALI_RE.findall(text))
    hi_count = len(DEVANAGARI_RE.findall(text))
    if bn_count and bn_count >= hi_count:
        return 'bn'
    if hi_count:
        return 'hi'
    words = set(TOKEN_RE.findall(text.casefold()))
    bn_hits = len(words & BANGLISH_CUES)
    hi_hits = len(words & HINGLISH_CUES)
    if bn_hits >= 2 and bn_hits >= hi_hits:
        return 'bn'
    if hi_hits >= 2:
        return 'hi'
    return fallback if fallback in ('en', 'hi', 'bn') else 'en'


def clean_for_speech(text: str) -> str:
    """Strip markdown artifacts so TTS speaks naturally without reading symbols."""
    cleaned = re.sub(r'[*_`#]+', ' ', text)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned or text.strip()


class EspeakTTSProvider:
    """Fully offline eSpeak NG fallback provider."""

    name = 'espeak-ng'

    def synthesize(self, text: str, language: str) -> bytes:
        lang = language if language in ('en', 'hi', 'bn') else 'en'
        # Argument list and stdin: caller/LLM text can never become shell commands/options.
        with tempfile.TemporaryDirectory(prefix='suman-tts-') as directory:
            path = Path(directory, 'speech.wav')
            subprocess.run(
                ['espeak-ng', '-v', lang, '-s', '155', '-w', str(path), '--stdin'],
                input=text.encode('utf-8'),
                check=True,
                capture_output=True,
                timeout=30,
            )
            return path.read_bytes()


class PiperTTSProvider:
    """CPU-only Piper VITS neural TTS provider."""

    name = 'piper'

    def __init__(self, voices_dir: str | Path | None = None):
        self.voices_dir = Path(voices_dir or os.environ.get('PIPER_VOICES_DIR', '/data/models/piper'))
        self.bn_speaker_id = int(os.environ.get('PIPER_BN_SPEAKER_ID', '5'))
        self._voices: dict[str, object] = {}
        self._lock = threading.Lock()

    def _voice_path(self, language: str) -> Path | None:
        filename = DEFAULT_PIPER_FILES.get(language)
        if not filename:
            return None
        path = self.voices_dir / filename
        cfg = self.voices_dir / f'{filename}.json'
        if path.is_file() and cfg.is_file():
            return path
        return None

    def available(self, language: str) -> bool:
        if self._voice_path(language) is None:
            return False
        try:
            import piper_tts  # noqa: F401
            return True
        except ImportError:
            return False

    def _load(self, language: str):
        with self._lock:
            voice = self._voices.get(language)
            if voice is not None:
                return voice
            path = self._voice_path(language)
            if path is None:
                return None
            from piper_tts.voice import PiperVoice
            voice = PiperVoice.load(path, use_cuda=False)
            self._voices[language] = voice
            return voice

    def synthesize(self, text: str, language: str) -> bytes:
        from piper_tts.voice import SynthesisConfig

        voice = self._load(language)
        if voice is None:
            raise FileNotFoundError(f'Piper voice missing for {language}')

        speaker_id = self.bn_speaker_id if language == 'bn' and getattr(voice.config, 'num_speakers', 1) > 1 else None
        # Natural conversational pacing; Piper bn_BD-google-medium recommends noise_scale=0.5, noise_w=0.333.
        syn_config = SynthesisConfig(
            speaker_id=speaker_id,
            length_scale=1.02 if language == 'bn' else 1.0,
            noise_scale=0.5 if language == 'bn' else 0.667,
            noise_w_scale=0.333 if language == 'bn' else 0.8,
            normalize_audio=True,
        )
        output = io.BytesIO()
        with self._lock:
            with wave.open(output, 'wb') as wav_file:
                voice.synthesize_wav(text, wav_file, syn_config=syn_config)
        return output.getvalue()


class PluggableTTS:
    """Selects Piper neural voices per language with automatic eSpeak NG fallback."""

    def __init__(self, voices_dir: str | Path | None = None):
        self.piper = PiperTTSProvider(voices_dir=voices_dir)
        self.fallback = EspeakTTSProvider()

    def engines(self) -> dict[str, str]:
        return {
            lang: ('piper' if self.piper.available(lang) else 'espeak-ng')
            for lang in ('en', 'hi', 'bn')
        }

    def primary_name(self) -> str:
        active = self.engines()
        if all(v == 'piper' for v in active.values()):
            return 'piper'
        if any(v == 'piper' for v in active.values()):
            return 'piper+espeak-ng'
        return 'espeak-ng'

    def synthesize(self, text: str, language: str = 'auto') -> bytes:
        cleaned = clean_for_speech(text)
        target = detect_text_language(cleaned, fallback=language)
        if self.piper.available(target):
            try:
                return self.piper.synthesize(cleaned, target)
            except Exception:
                pass
        return self.fallback.synthesize(cleaned, target)
