# Architecture and phase boundary

Owner: Suman. All planned inference stays local. The original requirements,
corrected for the owner and Docker availability, are in PROJECT_BRIEF.md.

Current implementation:

- Flutter diagnostics UI → MethodChannel → Kotlin RoleManager, Telecom Call and microphone probe.
- InCallService → bounded in-memory event buffer → EventChannel → private diagnostics UI.
- Docker FastAPI health/status service → host Ollama model inventory over local HTTP.

Phone diagnostics do not depend on the backend. There is no cellular audio stream,
automatic answering, background microphone service, raw audio recording or remote
AI dependency. The microphone probe computes sample counts/RMS then discards samples.

Next phases, after device evidence: local STT/VAD/TTS and Ollama chat adapters;
host microphone prototype; authenticated TLS/WebSocket audio transport; persisted
summaries, availability modes and notifications; verified cellular bridge; benchmarks.
STT/VAD/lightweight TTS should initially use CPU to leave VRAM for Qwen.

The 1–3 second latency target is unmeasured. Docker health is not model readiness,
and model presence is not proof that inference fits within available memory.
