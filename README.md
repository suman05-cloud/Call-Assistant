# Suman's AI Personal Call Assistant

A zero-subscription, local-first project for Suman's Samsung Galaxy F15 and Windows laptop.
The Python backend runs in Docker; existing `qwen3.5:9b` remains in host Ollama.

## Current milestone

Environment inspection and initial cellular feasibility source implementation.
This is **not yet an autonomous call assistant**. No cellular audio transport has
been verified, and automatic answering is disabled.

- Flutter/Material 3 diagnostic UI with manual role and permission requests.
- Kotlin InCallService, call-state events, manual answer/disconnect and Telecom dialing.
- Consent-gated, in-memory microphone measurement, separate from caller audio capture.
- Locked-screen notification support for device testing, not yet verified on Samsung.
- Docker FastAPI backend with health, authenticated assistant status, model inventory, Silero VAD, Faster Whisper (`whisper-base` CPU INT8 for ~2.7–3.2s warm turns and Banglish/Hinglish support, with `whisper-small` and `whisper-turbo` optional), `qwen3.5:9b` streaming/summaries, and **Piper neural TTS** (`en`, `hi`, `bn`) with `espeak-ng` offline fallback.
- Windows host **Acoustic Bridge** (`scripts/acoustic_bridge.py`) connecting the laptop microphone and speakers over TLS/WebSocket with half-duplex echo gating and automatic turn-taking.
- Environment checker, setup/bootstrap scripts, capability report and test protocol.

Direct cellular capture uses permissions unavailable to ordinary Android apps.
Default dialer status does not grant those permissions. See
[Android's audio-source reference](https://developer.android.com/reference/android/media/MediaRecorder.AudioSource).

## Start here

```powershell
.\scripts\start_backend.ps1
python scripts\smoke_backend.py
# Optional: run the Windows host Acoustic Bridge (English, Hindi, Bengali, or auto)
python scripts\acoustic_bridge.py --language auto
# Standby mode (auto-triggers when phone AI toggle is ON and auto-answers a call):
python scripts\acoustic_bridge.py --watch --language auto --consent
```

See [setup and build commands](docs/SETUP.md),
[device test checklist](docs/ANDROID_CAPABILITIES.md),
[environment evidence](docs/ENVIRONMENT.md) and
[corrected full project brief](docs/PROJECT_BRIEF.md).

## Validation and limitations

Backend tests: **29 passed** locally on Python 3.12.10. Docker image built, container
healthy on `https://127.0.0.1:8443`, and all 4 live smoke checks passed, including access
to host Ollama's existing `qwen3.5:9b`. Piper neural voices (`en_US-lessac-medium`,
`hi_IN-priyamvada-medium`, `bn_BD-google-medium`) and `whisper-base` / `whisper-small` / `whisper-turbo` (CPU INT8)
are prepared in the Docker volume (`reports/benchmark.json`). Stop the backend with
`docker compose stop`.
Flutter 3.50.3 and Dart 3.14.3 are installed at `E:\flutter` for use across projects.
`E:\flutter\bin` is in the Windows user PATH; restart terminals/editors to use it.
Dart static analysis (`dart analyze`) passed with no issues; run `flutter build apk --debug --target-platform android-arm64`
and `adb install -r build\app\outputs\flutter-apk\app-debug.apk` from PowerShell to deploy the latest mobile UI update.
Call controls, locked-screen behavior and live-call microphone tests remain NOT TESTED;
documented direct cellular audio restrictions still apply.
