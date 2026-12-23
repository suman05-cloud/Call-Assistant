# Environment inspection — 2026-12-12

| Item | Observed result |
| --- | --- |
| Workspace | Initially empty; project created directly in E:\call assistant |
| Python | 3.12.10 |
| RAM | 15.29 GiB usable physical memory via Windows GlobalMemoryStatusEx |
| GPU | NVIDIA GeForce RTX 4050 Laptop GPU, 6141 MiB VRAM, driver 610.91 |
| Docker | Client/server 29.7.2, Docker Desktop 4.87.0, Linux container engine |
| Compose | v5.4.0 |
| Ollama | `ollama list` confirmed qwen3.5:9b, 6.6 GB; no model downloaded |
| Flutter/Dart | Not on PATH or in checked conventional SDK locations; not claimed absent from entire disk |
| Android SDK | D:\AndroidSDK; platforms 35, 36 and 37.0 present |
| ADB | D:\AndroidSDK\platform-tools\adb.exe; no devices attached |
| Java on PATH | Oracle launcher timed out; JAVA_HOME points to JDK 23 |
| Android Studio Java | D:\AndroidStudio\jbr\bin\java.exe runs OpenJDK 25.0.3 |

## Executed validation

- `python -m pytest -q` in backend: **8 passed**.
- `docker compose config --quiet`: **passed**.
- `docker compose build`: **passed**, Python 3.12-slim and Python dependencies installed inside the image only.
- `docker compose up -d`: **passed**, backend healthy on laptop loopback port 8000.
- `python scripts/smoke_backend.py`: **4 checks passed**: health, anonymous access rejection, authenticated Suman status, and live container-to-host Ollama inventory with qwen3.5:9b.
- Android manifest XML parsing: **passed**; this is not an Android build.
- PowerShell setup/start/bootstrap parser checks and Python script syntax: **passed**.
- Flutter analyze/test, Kotlin compile, APK build/install and Samsung tests: **NOT TESTED**.

Sandbox restrictions initially denied Docker's named pipe and timed out localhost
HTTP. Approved execution outside the sandbox confirmed both work. The initial
Ollama startup probe timed out; the later CLI and container checks succeeded.
This is not an inference or performance benchmark.

The Docker backend is left running at http://127.0.0.1:8000. Stop it with
`docker compose stop`. It has no automatic answering or model inference loop.

## Subsequent USB connection check

ADB outside the sandbox now sees an authorized Samsung SM-A146B, Android 15/API 35,
security patch 2026-05-05. The device advertises telephony calling and microphone
features. Samsung Phone (`com.samsung.android.dialer`) remains the default dialer.
The model differs from the F15 specified in the brief. No role, permission or call
state was changed. No APK has been installed yet. The user reports an existing
Flutter installation and will provide its path.

## Shared Flutter installation

At the user's request, installed the official Flutter stable SDK in `E:\flutter`
and added `E:\flutter\bin` to the Windows user PATH, preserving other entries.
Windows was notified of the environment update. Restart existing terminals/editors.
Verified Flutter 3.50.3 and Dart 3.14.3. Source revision:
`493b58a7f990b9f69491a0116208c713946ece77` from the official Flutter stable branch.

Flutter uses `D:\AndroidSDK` and `D:\AndroidStudio\jbr` (JDK 25) through Flutter's
own configuration. Android toolchain, existing license acceptance, network checks
and connected Samsung device passed `flutter doctor -v`. Visual Studio is absent;
that only affects Windows desktop builds. Analytics is disabled.

Flutter analysis passed after migrating to the current Material UI package.
The microphone-consent widget test passed after fixing its test viewport.

`flutter build apk --debug --target-platform android-arm64` passed, including
native Kotlin compilation (first successful build: 313.4 seconds). Gradle's heap
is capped at 4 GiB with two workers for this project. ADB installed the resulting
90,956,741-byte debug APK successfully. `am start -W` reported Status: ok for
`com.suman.callassistant/.MainActivity`, and the application process was running.
This validates installation/startup only; call handling and audio remain untested.
