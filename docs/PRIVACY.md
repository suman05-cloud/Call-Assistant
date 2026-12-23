# Privacy in the feasibility tester

The diagnostics app stores call events in memory only, capped at 100 entries.
They may contain phone numbers. Android process termination clears them; clearing
the on-screen log alone does not erase the native replay buffer until process exit.
Clipboard export is a deliberate user action and can expose numbers to clipboard
history or other apps. No automatic upload occurs. Android backup is disabled.

The microphone probe requires an explicit consent checkbox and Android permission.
It measures three seconds of audio in memory, returns sample count and RMS only,
and discards PCM. Everyone involved should consent before each test. No transcripts
or raw recordings are created. The backend logs no authorization headers or call data.

Future transcription, retention and deletion controls remain unimplemented.
Never commit `.env`, private diagnostic exports or phone numbers.
