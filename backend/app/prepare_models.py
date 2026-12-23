"""Explicit setup-only download of Whisper and Piper neural TTS voices."""
import os
from pathlib import Path
import urllib.request
from faster_whisper.utils import download_model

HF_PIPER_BASE = 'https://huggingface.co/rhasspy/piper-voices/resolve/main'
PIPER_VOICES = {
    'en': ('en/en_US/lessac/medium/en_US-lessac-medium.onnx', 'en_US-lessac-medium.onnx'),
    'hi': ('hi/hi_IN/priyamvada/medium/hi_IN-priyamvada-medium.onnx', 'hi_IN-priyamvada-medium.onnx'),
    'bn': ('bn/bn_BD/google/medium/bn_BD-google-medium.onnx', 'bn_BD-google-medium.onnx'),
}


def download_file(url: str, destination: Path):
    if destination.exists() and destination.stat().st_size > 0:
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_suffix(destination.suffix + '.part')
    with urllib.request.urlopen(url, timeout=120) as response, tmp.open('wb') as handle:
        while chunk := response.read(65536):
            handle.write(chunk)
    tmp.replace(destination)
    return True


def prepare_piper(voices_dir: Path):
    for lang, (remote_rel, filename) in PIPER_VOICES.items():
        onnx_path = voices_dir / filename
        json_path = voices_dir / f'{filename}.json'
        changed_model = download_file(f'{HF_PIPER_BASE}/{remote_rel}', onnx_path)
        changed_cfg = download_file(f'{HF_PIPER_BASE}/{remote_rel}.json', json_path)
        status = 'downloaded' if (changed_model or changed_cfg) else 'already present'
        print(f'Piper voice [{lang}] ({filename}): {status}')


def main():
    whisper_path = Path(os.environ.get('WHISPER_MODEL_PATH', '/data/models/whisper-turbo'))
    if not (whisper_path / 'model.bin').exists():
        if 'turbo' in whisper_path.name:
            size = 'turbo'
        elif 'medium' in whisper_path.name:
            size = 'medium'
        elif 'small' in whisper_path.name:
            size = 'small'
        else:
            size = 'base'
        download_model(size, output_dir=str(whisper_path))
        print(f'Multilingual Whisper {size} prepared at {whisper_path}')
    else:
        print(f'Multilingual Whisper already present at {whisper_path}')

    voices_dir = Path(os.environ.get('PIPER_VOICES_DIR', '/data/models/piper'))
    prepare_piper(voices_dir)


if __name__ == '__main__':
    main()
