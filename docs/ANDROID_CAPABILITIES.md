# Samsung device capability report

Report date: 2026-12-12 (Asia/Kolkata). A subsequent USB check found an authorized
Samsung SM-A146B running Android 15 (API 35), security patch 2026-05-05. This model
differs from the Galaxy F15 named in the original brief. Samsung Phone remains
the default dialer (`com.samsung.android.dialer`). Telephony calling and microphone
features are advertised by the device; this does not prove call-control/audio tests.
Flutter analysis, the consent widget test, Kotlin compilation and ARM64 debug APK
build passed. ADB installation succeeded and the app launched successfully on
the SM-A146B. No live call or microphone probe has been run yet; install/launch
success does not establish any of the call capabilities below.

PASS means a test was executed successfully, FAIL means an executed test failed,
UNSUPPORTED means no supported ordinary-app API meets the feature, and NOT TESTED
means there is no device evidence. A successful API request is not proof of its outcome.

| Feature | Result | Evidence / verification |
| --- | --- | --- |
| Detect incoming SIM call | NOT TESTED | InCallService callback; establish separately that test call used the SIM |
| Caller number when available | NOT TESTED | Call.Details handle, only when presentation is allowed |
| Ringing, active, disconnected, idle | NOT TESTED | State callbacks and final call removal are logged |
| Request default dialer role | NOT TESTED | RoleManager request plus explicit user selection |
| Bind InCallService | NOT TESTED | Manifest and service implemented; needs actual role/device |
| Programmatically answer | NOT TESTED | Manual button calls Call.answer; verify ACTIVE and two-way speech |
| Programmatically disconnect | NOT TESTED | Manual button calls Call.disconnect; verify remote end and idle |
| Locked screen | NOT TESTED | Full-screen call notification; OEM/permission restrictions need testing |
| Direct remote caller capture | UNSUPPORTED | CAPTURE_AUDIO_OUTPUT is privileged, unavailable to ordinary apps |
| Direct generated speech into telephone uplink | UNSUPPORTED | No public ordinary-app cellular injection transport implemented or established |
| Microphone during active SIM call | NOT TESTED | Consent-gated 3-second AudioRecord MIC probe; nonzero data alone does not identify source |
| Samsung restrictions/background behavior | NOT TESTED | Requires the actual F15 firmware, permission state and battery settings |

## Device test procedure

1. Build using docs/SETUP.md. Connect the F15 via USB, enable Developer options and USB debugging, and accept the computer authorization on the phone.
2. Run `D:\AndroidSDK\platform-tools\adb.exe devices -l`. Proceed only when its status is `device`, not `unauthorized`.
3. Install `mobile_app\build\app\outputs\flutter-apk\app-debug.apk` using `adb install -r`.
4. Open Suman Call Diagnostics. Read the temporary-dialer notice. Request permissions using the button and respond to Android's prompts. Refresh diagnostics.
5. Choose default dialer using the app button. Refresh and confirm `dialerRoleHeld: true`. Do not use this experimental UI as your everyday dialer.
6. With a consenting helper, call the F15's SIM number. Record CALL_ADDED, RINGING and the displayed number/presentation. Hidden numbers are not automatically a test failure.
7. Tap Answer, verify ACTIVE, and confirm ordinary speech in both directions. This proves call control, not AI audio transport.
8. During that call, obtain consent and tick the checkbox. Run the mic probe first with the local person speaking, then only the remote person speaking. Record sample count, RMS, audio route and who spoke. No samples or silence is evidence of a limitation. Nonzero RMS may be local/acoustic leakage; it is not proof of direct downlink capture.
9. Tap End call; confirm DISCONNECTED and then IDLE, and that the helper's call ends. Repeat with the helper hanging up instead.
10. Lock the phone and repeat. Check notification/full-screen permission in diagnostics. Record whether UI appears, whether tapping the notification works, and whether the keyguard prevents controls. Never mark locked-screen behavior PASS from an unlocked run.
11. Repeat after leaving the app in the background, and record Samsung battery settings. Test call waiting with two consenting test callers; the UI lists calls separately.
12. Copy the event log only if needed; it contains private numbers. Store locally under ignored `reports/private/`. Manually update this report with observed results, firmware/API version and timestamps.
13. Restore Samsung Phone: Settings → Apps → Choose default apps → Phone app. Verify normal incoming and outgoing calls afterward.

Do not make emergency calls for testing. Outgoing calls use TelecomManager.placeCall;
Android retains emergency-call routing. The app has no automated interception logic.
This feasibility UI does not implement a production dialer's hold, conference, DTMF,
video, account-selection or comprehensive accessibility features.

## Alternative transports

| Transport | Current result | Next verification |
| --- | --- | --- |
| Phone speakerphone + laptop microphone/speaker | NOT TESTED | Use existing hardware, consensual test call, check audibility both ways, echo and interruption; Windows audio host access is separate from Docker |
| Bluetooth Hands-Free Profile | NOT TESTED | Pairing alone does not establish a programmatic bidirectional HFP audio path on Windows; verify stack/profile/host audio support first |
| App-controlled WebRTC or SIP | NOT TESTED | Future prototype only; not a real SIM call and not a substitute for verified cellular audio |

No transport is currently verified. Do not enable a real cellular AI voice agent yet.

## Platform references

- [InCallService requirements and default dialer behavior](https://developer.android.com/reference/android/telecom/InCallService)
- [MediaRecorder audio sources and privileged capture permission](https://developer.android.com/reference/android/media/MediaRecorder.AudioSource)
- [Android audio input sharing](https://developer.android.com/media/platform/sharing-audio-input)

These references establish API boundaries, not device test outcomes.
