# Troubleshooting

- **Docker CLI exists but access denied:** the coding sandbox may block the Docker named pipe. Verify `docker version` from ordinary PowerShell before concluding Docker is stopped.
- **Ollama responds slowly:** startup took time during inspection. Run `ollama list` and check `/api/tags`; never download a replacement just because an initial probe timed out.
- **Flutter not recognized:** add your Flutter SDK `bin` to PATH, open a new shell and run `flutter doctor -v`.
- **No ADB devices:** connect USB, enable debugging, accept the device authorization and check the cable/data mode.
- **Default dialer unavailable:** verify Android 10+, telephony support, the ACTION_DIAL filters and InCallService declaration. Record the actual result instead of granting privileged permissions.
- **Locked-screen UI missing:** inspect notification permission, call channel settings and full-screen intent access. Open the app manually for initial tests; do not mark lock-screen behavior passed.
- **Mic probe returns silence/errors:** a live SIM call may own the microphone. This is a test result, not a reason to use undocumented APIs.
- **Caller cannot hear generated audio:** phone/laptop speaker playback does not prove telephone uplink injection. No outgoing AI audio transport is currently implemented.
