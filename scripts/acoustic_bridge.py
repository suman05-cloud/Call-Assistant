"""Windows host Acoustic Bridge for Suman's AI Call Assistant.

Bridges the laptop's microphone and speakers (e.g., positioned next to a phone
on speakerphone) to the Docker backend's authenticated WebSocket voice pipeline
with half-duplex echo gating, adaptive noise threshold, and automatic turn-taking.
Supports --watch standby mode so incoming phone calls auto-trigger conversations.
Raw audio is never written to disk.
"""
import argparse
import base64
from collections import deque
import io
import json
import queue
import threading
import time
import wave
import numpy as np
import sounddevice as sd
from websockets.sync.client import connect

from local_api import CONTEXT, HEADERS, api, request

SAMPLE_RATE = 16000
BLOCK_SAMPLES = 1600  # 100 ms frames (3200 bytes PCM16)
MAX_TURN_SECONDS = 25.0


def parse_wav(wav_bytes: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(wav_bytes), 'rb') as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise ValueError('Expected mono 16-bit PCM WAV from backend')
        rate = wav.getframerate()
        frames = wav.readframes(wav.getnframes())
    samples = np.frombuffer(frames, dtype='<i2').astype(np.float32) / 32768.0
    return samples, rate


def calibrate_noise_floor(input_device, seconds: float = 0.6) -> tuple[float, float]:
    frames = []
    count = max(1, int(seconds * SAMPLE_RATE / BLOCK_SAMPLES))
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype='int16', blocksize=BLOCK_SAMPLES, device=input_device) as stream:
        for _ in range(count):
            data, _ = stream.read(BLOCK_SAMPLES)
            pcm = data[:, 0].astype(np.float32) / 32768.0
            frames.append(float(np.sqrt(np.mean(pcm * pcm))))
    ambient = float(np.median(frames)) if frames else 0.002
    threshold = max(0.006, min(0.05, ambient * 3.0))
    return ambient, threshold


def confirm_consent(language: str) -> bool:
    print('\n=== Consent & Privacy Notice ===')
    print('This host acoustic bridge captures laptop microphone audio only in memory')
    print('and streams utterances to your local Docker backend over TLS.')
    print('Raw audio is NOT saved. Ensure everyone participating consents.')
    print(f'Language setting: {language}')
    answer = input('Type "yes" to confirm consent and start listening: ').strip().lower()
    return answer in ('y', 'yes')


def print_summary(record: dict):
    summary = record.get('summary', {})
    print('\n=== Conversation Summary Saved ===')
    print(f"Caller:             {summary.get('caller', 'Unknown')}")
    print(f"Purpose:            {summary.get('purpose', '')}")
    print(f"Message:            {summary.get('message', '')}")
    print(f"Urgency (advisory): {summary.get('urgency', 'Normal')}")
    print(f"Callback requested: {summary.get('callback_requested', False)}")
    print(f"Language:           {summary.get('language', 'unknown')}")
    print(f"Session ID:         {record.get('id', '')}")


def fetch_greeting_wav(text: str, language: str) -> bytes:
    with request('POST', '/speech/synthesize', {'text': text, 'language': language}) as resp:
        return resp.read()


def run_self_test(args) -> int:
    devices = sd.query_devices()
    in_dev = sd.query_devices(args.input_device, 'input')
    out_dev = sd.query_devices(args.output_device, 'output')
    print(f"Input device:  {in_dev['name']}")
    print(f"Output device: {out_dev['name']}")
    print(f'Total audio devices detected: {len(devices)}')

    orig = api('GET', '/assistant/status')
    print('Backend speech status:', json.dumps(orig['speech']))
    api('POST', '/assistant/enable')
    session_id = None
    try:
        started = api('POST', '/conversation/start', {
            'consent': True,
            'caller_name': args.caller,
            'language': args.language,
            'transport': 'acoustic-bridge',
        })
        session_id = started['session_id']
        wav = fetch_greeting_wav(started['greeting'], args.language)
        samples, rate = parse_wav(wav)
        print(f"Greeting WAV ({args.language}): {len(wav)} bytes, {rate} Hz, {len(samples)/rate:.2f}s")
        with connect('wss://127.0.0.1:8443/ws/audio', ssl=CONTEXT, additional_headers=HEADERS, max_size=8000000, open_timeout=10) as ws:
            ws.send(json.dumps({'type': 'start', 'session_id': session_id, 'stream_audio': True}))
            ready = json.loads(ws.recv(timeout=10))
            assert ready['type'] == 'ready', ready
        record = api('POST', '/conversation/end', {'session_id': session_id})
        session_id = None
        api('DELETE', f"/calls/{record['id']}")
        print('PASS: Acoustic bridge self-test succeeded (cleaned up test record).')
        return 0
    finally:
        if session_id:
            try:
                api('POST', '/conversation/end', {'session_id': session_id})
            except Exception:
                pass
        if not orig['enabled']:
            api('POST', '/assistant/disable')


def run_conversation(args, caller_name: str, language: str, custom_greeting: str | None = None,
                     stop_event: threading.Event | None = None, manage_enabled: bool = True) -> int:
    orig = api('GET', '/assistant/status')
    if manage_enabled:
        if args.mode:
            api('POST', '/assistant/mode', {'name': args.mode, 'duration_minutes': args.duration, 'greeting': ''})
        api('POST', '/assistant/enable')

    session_id = None
    try:
        started = api('POST', '/conversation/start', {
            'consent': True,
            'caller_name': caller_name,
            'language': language,
            'transport': 'acoustic-bridge',
        })
        session_id = started['session_id']
        greeting = custom_greeting or started['greeting']
        print(f"\nAssistant ({started['transport']}): {greeting}")

        playing_until = 0.0
        play_queue: queue.Queue[tuple[np.ndarray, int] | None] = queue.Queue()

        def player_worker():
            while True:
                item = play_queue.get()
                if item is None:
                    break
                samples, rate = item
                sd.play(samples, samplerate=rate, device=args.output_device, blocking=True)

        player_thread = threading.Thread(target=player_worker, daemon=True)
        player_thread.start()

        def enqueue_wav(wav_bytes: bytes):
            nonlocal playing_until
            samples, rate = parse_wav(wav_bytes)
            duration = len(samples) / rate
            base = max(time.monotonic(), playing_until - (args.tail_ms / 1000.0))
            playing_until = base + duration + (args.tail_ms / 1000.0)
            play_queue.put((samples, rate))

        try:
            enqueue_wav(fetch_greeting_wav(greeting, language))
        except Exception as exc:
            print(f'[warn] Greeting playback failed: {exc}')

        if args.threshold is not None:
            ambient_rms, threshold = 0.0, args.threshold
        else:
            ambient_rms, threshold = calibrate_noise_floor(args.input_device)
            if ambient_rms < 0.0002:
                print('[warn] Laptop microphone input is near digital zero (RMS < 0.0002). Check Windows microphone volume / mute key or try --input-device.')
        barge_threshold = max(threshold * 2.5, 0.06)
        print(f'Listening... (ambient={ambient_rms:.5f}, threshold={threshold:.4f}, half-duplex={"OFF" if args.barge_in else "ON"}, Ctrl+C to end)')

        audio_queue: queue.Queue[bytes] = queue.Queue(maxsize=100)

        def callback(indata, frames, time_info, status):
            if status:
                return
            try:
                audio_queue.put_nowait(bytes(indata))
            except queue.Full:
                pass

        try:
            with connect('wss://127.0.0.1:8443/ws/audio', ssl=CONTEXT, additional_headers=HEADERS, max_size=8000000, open_timeout=10) as ws:
                ws.send(json.dumps({'type': 'start', 'session_id': session_id, 'stream_audio': True}))
                ready = json.loads(ws.recv(timeout=10))
                if ready.get('type') != 'ready':
                    raise RuntimeError(f'Unexpected WebSocket handshake: {ready}')

                with sd.RawInputStream(
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype='int16',
                    blocksize=BLOCK_SAMPLES,
                    device=args.input_device,
                    callback=callback,
                ):
                    pre_roll: deque[bytes] = deque(maxlen=6)
                    speaking = False
                    speech_started_at = 0.0
                    last_speech_at = 0.0

                    while not (stop_event and stop_event.is_set()):
                        try:
                            frame = audio_queue.get(timeout=0.2)
                        except queue.Empty:
                            continue

                        arr = np.frombuffer(frame, dtype='<i2').astype(np.float32) / 32768.0
                        rms = float(np.sqrt(np.mean(arr * arr)))
                        now = time.monotonic()

                        if now < playing_until:
                            if args.barge_in and rms >= barge_threshold:
                                while not play_queue.empty():
                                    try:
                                        play_queue.get_nowait()
                                    except queue.Empty:
                                        break
                                sd.stop()
                                ws.send(json.dumps({'type': 'interrupt'}))
                                while True:
                                    evt = json.loads(ws.recv(timeout=10))
                                    if evt.get('type') == 'ready':
                                        break
                                playing_until = 0.0
                                print('\n[Interrupted assistant playback]')
                            else:
                                pre_roll.clear()
                                speaking = False
                                continue

                        if not speaking:
                            pre_roll.append(frame)
                            if rms >= threshold:
                                speaking = True
                                speech_started_at = now
                                last_speech_at = now
                                print('\n[Speech detected...]', end='', flush=True)
                                for buffered in pre_roll:
                                    ws.send(buffered)
                                pre_roll.clear()
                        else:
                            ws.send(frame)
                            if rms >= threshold * 0.75:
                                last_speech_at = now
                            silence_elapsed = (now - last_speech_at) * 1000.0
                            turn_elapsed = now - speech_started_at
                            if silence_elapsed >= args.silence_ms or turn_elapsed >= MAX_TURN_SECONDS:
                                speaking = False
                                ws.send(json.dumps({'type': 'commit'}))
                                print(' [Processing]')
                                while True:
                                    evt = json.loads(ws.recv(timeout=180))
                                    kind = evt.get('type')
                                    if kind == 'transcript':
                                        text = evt.get('text', '')
                                        lang = evt.get('language', '?')
                                        if text:
                                            print(f'Caller ({lang}): {text}')
                                            print('Assistant: ', end='', flush=True)
                                    elif kind == 'token':
                                        print(evt.get('text', ''), end='', flush=True)
                                    elif kind == 'done':
                                        print(f"  [urgency: {evt.get('urgency', 'Normal')}]")
                                    elif kind == 'audio':
                                        enqueue_wav(base64.b64decode(evt['wav_base64']))
                                        if evt.get('final', True):
                                            ttfa = evt.get('ttfa_seconds')
                                            e2e = evt.get('end_to_end_seconds')
                                            if isinstance(ttfa, (int, float)) and isinstance(e2e, (int, float)):
                                                print(f'[Latency -> TTFA: {ttfa:.2f}s | Total: {e2e:.2f}s]')
                                            break
                                    elif kind == 'audio_end':
                                        ttfa = evt.get('ttfa_seconds')
                                        e2e = evt.get('end_to_end_seconds')
                                        if isinstance(ttfa, (int, float)) and isinstance(e2e, (int, float)):
                                            print(f'[Latency -> TTFA: {ttfa:.2f}s | Total: {e2e:.2f}s]')
                                        break
                                    elif kind == 'ready':
                                        print('[No speech recognized; listening again]')
                                        break
                                    elif kind == 'error':
                                        print(f"[Backend error: {evt.get('message')}]")
                                        break
                                while not audio_queue.empty():
                                    try:
                                        audio_queue.get_nowait()
                                    except queue.Empty:
                                        break
        finally:
            play_queue.put(None)
            player_thread.join(timeout=1)
    except KeyboardInterrupt:
        print('\nEnding conversation and generating summary...')
        raise
    finally:
        sd.stop()
        if session_id:
            try:
                record = api('POST', '/conversation/end', {'session_id': session_id})
                print_summary(record)
            except Exception as exc:
                print(f'[warn] Could not save summary: {exc}')
        if manage_enabled and not orig['enabled']:
            try:
                api('POST', '/assistant/disable')
            except Exception:
                pass
    return 0


def run_watch(args) -> int:
    if not args.consent and not confirm_consent(args.language):
        print('Consent not confirmed. Exiting.')
        return 1

    print('Acoustic Bridge armed in STANDBY mode. Waiting for phone incoming call triggers... (Ctrl+C to exit)')
    if args.mode:
        api('POST', '/assistant/mode', {'name': args.mode, 'duration_minutes': args.duration, 'greeting': ''})
    # Warm Ollama model list once so startup stays responsive.
    try:
        api('GET', '/models')
    except Exception:
        pass

    while True:
        try:
            with connect('wss://127.0.0.1:8443/ws/events?role=bridge', ssl=CONTEXT, additional_headers=HEADERS, open_timeout=10) as ws:
                print('[Bridge connected to backend — phone auto-answer ready when app toggle is ON]')
                active_stop: threading.Event | None = None
                active_call_id: str | None = None
                active_thread: threading.Thread | None = None

                while True:
                    evt = json.loads(ws.recv(timeout=30))
                    kind = evt.get('type')
                    if kind == 'call_incoming':
                        if active_thread and active_thread.is_alive():
                            continue
                        active_call_id = evt.get('call_id')
                        active_stop = threading.Event()
                        caller = evt.get('caller_name') or evt.get('caller_number') or 'Phone caller'
                        lang = evt.get('language') or args.language
                        greeting = evt.get('greeting')
                        print(f'\n>>> Incoming phone call triggered AI ({caller}, mode={evt.get("mode", {}).get("name")}) <<<')
                        active_thread = threading.Thread(
                            target=run_conversation,
                            args=(args, caller, lang, greeting, active_stop, False),
                            daemon=True,
                        )
                        active_thread.start()
                    elif kind == 'call_ended':
                        if active_stop and evt.get('call_id') == active_call_id:
                            print('\n>>> Phone call ended; saving summary and returning to standby <<<')
                            active_stop.set()
        except KeyboardInterrupt:
            print('\nBridge standby stopped.')
            return 0
        except Exception as exc:
            print(f'[Standby reconnect in 2s: {exc}]')
            time.sleep(2)


def main():
    parser = argparse.ArgumentParser(description='Windows host Acoustic Bridge for Suman AI Call Assistant')
    parser.add_argument('--list-devices', action='store_true', help='List Windows audio input/output devices and exit')
    parser.add_argument('--watch', action='store_true', help='Standby mode: wait for phone auto-answered calls via /ws/events?role=bridge')
    parser.add_argument('--language', default='auto', choices=['auto', 'en', 'hi', 'bn'], help='Preferred conversation language')
    parser.add_argument('--mode', default='', help='Optional availability mode to activate (e.g. Sleeping, Eating, Exam, Meeting)')
    parser.add_argument('--duration', type=int, default=60, help='Mode duration in minutes')
    parser.add_argument('--caller', default='Acoustic bridge caller', help='Optional caller label')
    parser.add_argument('--consent', action='store_true', help='Confirm participant consent non-interactively')
    parser.add_argument('--input-device', type=int, default=None, help='sounddevice input index')
    parser.add_argument('--output-device', type=int, default=None, help='sounddevice output index')
    parser.add_argument('--threshold', type=float, default=None, help='Override speech RMS threshold (default: auto-calibrate)')
    parser.add_argument('--silence-ms', type=int, default=650, help='Trailing silence ms before committing utterance')
    parser.add_argument('--tail-ms', type=int, default=400, help='Echo guard ms after TTS finishes playing')
    parser.add_argument('--barge-in', action='store_true', help='Allow loud caller speech to interrupt assistant playback (use with headphones)')
    parser.add_argument('--self-test', action='store_true', help='Verify host audio devices, backend session, Piper TTS, and /ws/audio without opening mic')
    args = parser.parse_args()

    if args.list_devices:
        print(sd.query_devices())
        return 0
    if args.self_test:
        return run_self_test(args)
    if args.watch:
        return run_watch(args)
    if not args.consent and not confirm_consent(args.language):
        print('Consent not confirmed. Exiting without opening microphone.')
        return 1
    try:
        return run_conversation(args, args.caller, args.language)
    except KeyboardInterrupt:
        return 0


if __name__ == '__main__':
    raise SystemExit(main())
