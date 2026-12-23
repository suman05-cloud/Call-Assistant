# Implemented API — feasibility phase

| Method/path | Authentication | Response |
| --- | --- | --- |
| GET /health | None | Process status and `cellular-feasibility` phase |
| GET /assistant/status | Bearer token | Owner Suman, enabled=false, audio_transport=unverified |
| GET /models | Bearer token | Configured model, installed boolean and host Ollama model names; 503 if unreachable |

Private routes return 401 for missing/incorrect bearer tokens. Startup fails when
the configured token is fewer than 32 characters. API docs/OpenAPI routes are disabled.
There are no enable, chat, speech, history or WebSocket endpoints yet. Consult
PROJECT_BRIEF.md for the future API, not for implemented route availability.
