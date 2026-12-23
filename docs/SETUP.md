# Setup

Run commands from `E:\call assistant` in PowerShell.

## Docker backend

```powershell
.\scripts\setup_windows.ps1
docker compose up --build -d
docker compose ps
Invoke-RestMethod http://127.0.0.1:8000/health
python scripts\smoke_backend.py
```

The setup script creates a random bearer token in ignored `.env` and preserves existing configuration.
Only `/health` is public, returning process health, not voice readiness. Private routes
require `Authorization: Bearer <ASSISTANT_API_TOKEN>`. Do not paste the token into logs.
The service is bound to laptop loopback only. No LAN/public exposure or firewall rule is created.

Ollama remains on Windows, using the existing `qwen3.5:9b`. Docker uses
`http://host.docker.internal:11434`; this is Docker Desktop's host endpoint, not
the container's `127.0.0.1`. The backend never pulls models. If `/models` returns
503, check host Ollama and container-to-host connectivity. Do not fix this by
exposing unauthenticated Ollama publicly. LAN mobile connectivity and authenticated
TLS/WebSocket transport belong to a later phase.

```powershell
docker compose logs --tail=50 backend
docker compose stop
```

Docker does not itself grant access to the laptop's microphone/speakers. A future
acoustic bridge will need a verified host-side audio component.

## Android prerequisites and build

Flutter 3.50.3 stable is installed for shared use at `E:\flutter`, with Dart 3.14.3.
`E:\flutter\bin` is saved in the Windows user PATH. Restart open terminals and
editors to pick up the change, or use `E:\flutter\bin\flutter.bat` directly.
The SDK was cloned from the official stable branch after the archive manifest
returned 404. Android SDK is present at `D:\AndroidSDK`.
Flutter is configured to use that SDK and Java at `D:\AndroidStudio\jbr`.
`flutter doctor -v` verified the Android toolchain and existing accepted licenses.
The Visual Studio warning applies only to Windows desktop builds, not this Android app.

```powershell
$env:ANDROID_HOME = 'D:\AndroidSDK'
$env:PATH = "$env:ANDROID_HOME\platform-tools;$env:PATH"
flutter doctor -v
flutter doctor --android-licenses
.\scripts\bootstrap_mobile.ps1
Set-Location mobile_app
flutter analyze
flutter test
flutter build apk --debug
adb devices -l
adb install -r build\app\outputs\flutter-apk\app-debug.apk
```

The original system `java` launcher timed out during inspection. Flutter now uses
Android Studio's bundled JDK 25 through its own configuration; global JAVA_HOME
has not been changed. Future SDK license prompts should be reviewed by the user.

The bootstrap script uses `flutter create` in a fresh temporary directory and
copies only missing Android build files, preserving our manifest and Kotlin code.
It sets minSdk 29 for RoleManager and call-direction APIs. It deliberately retains
the temporary scaffold for inspection. No Gradle wrapper binary is fabricated.

The ARM64 debug APK was built and installed on the connected SM-A146B. It is at
`mobile_app\build\app\outputs\flutter-apk\app-debug.apk`. To reproduce that build,
use `flutter build apk --debug --target-platform android-arm64`.
Live call and microphone tests remain pending. Follow
[the capability test protocol](ANDROID_CAPABILITIES.md).

## Local backend tests

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend\requirements-dev.txt
Set-Location backend
..\.venv\Scripts\python -m pytest -q
```

Tests exercise authentication, fail-closed startup, disabled/unverified status,
model selection and upstream failure handling. Mocked Ollama responses do not
prove LLM inference. Audio, latency and cellular tests are not yet implemented.
