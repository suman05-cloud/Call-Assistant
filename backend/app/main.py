import asyncio
import base64
import binascii
from contextlib import asynccontextmanager
import hmac
import json
import os
import time
import httpx
import numpy as np
import psutil
from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from app.ai.llm import LLM, default_greeting
from app.ai.speech import SpeechEngines, decode_wav
from app.ai.tts import detect_text_language
from app.database import Database
from app.schemas import CallEnded, Chat, Contact, End, IncomingCall, Mode, Settings, Speech, Start, Summary, Transcribe
from app.services import Assistant, urgency


@asynccontextmanager
async def lifespan(app):
    token = os.environ.get('ASSISTANT_API_TOKEN', '')
    if len(token) < 32:
        raise RuntimeError('Set ASSISTANT_API_TOKEN to a random token of at least 32 characters')
    app.state.token = token
    app.state.db = Database(os.environ.get('DATABASE_PATH', '/data/assistant.db'))
    app.state.assistant = Assistant(app.state.db)
    app.state.speech = SpeechEngines()
    app.state.requests = {}
    app.state.audio_clients = 0
    app.state.bridge_clients = 0
    async with httpx.AsyncClient(base_url=os.environ.get('OLLAMA_BASE_URL', 'http://127.0.0.1:11434'), timeout=180, trust_env=False) as client:
        app.state.ollama = client
        async def maintenance():
            while True:
                app.state.assistant.expire_sessions()
                app.state.db.prune(app.state.assistant.settings.retention_days)
                await asyncio.sleep(60)
        task = asyncio.create_task(maintenance())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


app = FastAPI(title="Suman's Local Voice Assistant", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
bearer = HTTPBearer(auto_error=False)


def authenticated(value):
    return bool(value and hmac.compare_digest(value, app.state.token))


def authenticate(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if not credentials or not authenticated(credentials.credentials):
        raise HTTPException(401, 'Invalid bearer token', headers={'WWW-Authenticate': 'Bearer'})


private = [Depends(authenticate)]


@app.middleware('http')
async def bound_requests(request: Request, call_next):
    data = bytearray()
    async for part in request.stream():
        data.extend(part)
        if len(data) > 1400000:
            return Response('Request too large', 413)
    request._body = bytes(data)
    key = request.client.host if request.client else 'local'
    now = time.monotonic()
    hits = [t for t in app.state.requests.get(key, []) if now-t < 60]
    if len(hits) >= 120:
        return Response('Rate limit exceeded', 429)
    hits.append(now)
    app.state.requests[key] = hits
    return await call_next(request)


def assistant():
    return app.state.assistant


def llm():
    return LLM(app.state.ollama, os.environ.get('OLLAMA_MODEL', 'qwen3.5:9b'))


@app.get('/health')
async def health():
    return {'status': 'ok', 'phase': 'local-voice-prototype'}


@app.get('/assistant/status', dependencies=private)
async def status():
    a = assistant()
    mode = a.mode()
    bridge = app.state.bridge_clients > 0
    return {
        'owner': 'Suman',
        'enabled': a.enabled,
        'audio_transport': 'acoustic-bridge' if bridge else 'microphone-demo',
        'cellular_audio_verified': False,
        'automatic_sim_answering': False,
        'bridge_connected': bridge,
        'acoustic_bridge_ready': a.enabled and bridge,
        'greeting_preview': default_greeting(mode, a.settings.preferred_language),
        'mode': mode,
        'settings': a.settings.model_dump(),
        'speech': app.state.speech.status(),
        'active_sessions': len(a.sessions),
    }


@app.post('/assistant/enable', dependencies=private)
async def enable():
    assistant().enabled = True
    assistant().publish({'type': 'assistant_status', 'enabled': True})
    return await status()


@app.post('/assistant/disable', dependencies=private)
async def disable():
    assistant().enabled = False
    assistant().sessions.clear()
    assistant().publish({'type': 'assistant_status', 'enabled': False})
    return await status()


@app.post('/call/incoming', dependencies=private)
async def incoming_call(value: IncomingCall):
    a = assistant()
    if not a.enabled:
        raise HTTPException(409, 'Assistant toggle is OFF; call stays manual')
    mode = a.mode()
    greeting = default_greeting(mode, a.settings.preferred_language)
    payload = {
        'type': 'call_incoming',
        'call_id': value.call_id,
        'caller_name': value.caller_name,
        'caller_number': value.caller_number,
        'speakerphone_active': value.speakerphone_active,
        'greeting': greeting,
        'mode': mode,
        'language': a.settings.preferred_language,
    }
    a.publish(payload)
    return {'triggered': True, 'bridge_connected': app.state.bridge_clients > 0, 'greeting': greeting}


@app.post('/call/ended', dependencies=private)
async def ended_call(value: CallEnded):
    assistant().publish({'type': 'call_ended', 'call_id': value.call_id})
    return {'notified': True}


@app.post('/assistant/mode', dependencies=private)
async def set_mode(value: Mode):
    return assistant().set_mode(value)


@app.post('/assistant/settings', dependencies=private)
async def settings(value: Settings):
    assistant().settings = value
    app.state.db.set_config('settings', value.model_dump())
    app.state.db.prune(value.retention_days)
    return value


@app.get('/models', dependencies=private)
async def models():
    try:
        response = await app.state.ollama.get('/api/tags', timeout=5)
        response.raise_for_status()
        names = [entry['name'] for entry in response.json()['models']]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(503, 'Local Ollama unavailable or returned invalid model data') from None
    selected = os.environ.get('OLLAMA_MODEL', 'qwen3.5:9b')
    return {'selected': selected, 'installed': selected in names, 'models': names}


@app.get('/system/status', dependencies=private)
async def system_status():
    memory = psutil.virtual_memory()
    try:
        response = await app.state.ollama.get('/api/ps', timeout=5)
        response.raise_for_status()
        loaded = response.json().get('models', [])
    except (httpx.HTTPError, ValueError):
        loaded = []
    return {'memory_scope': 'backend container', 'memory_total': memory.total, 'memory_available': memory.available,
            'cpu_percent': psutil.cpu_percent(), 'ollama_loaded_models': loaded, 'speech': app.state.speech.status()}


@app.post('/conversation/start', dependencies=private)
async def start(value: Start):
    session = assistant().start(value)
    greeting = default_greeting(session.mode, session.language)
    session.messages.append({'role': 'assistant', 'content': greeting})
    return {'session_id': session.id, 'greeting': greeting, 'transport': session.transport}


async def turn(session_id, text, language=None):
    a = assistant()
    session = a.session(session_id)
    if session.lock.locked() or a.inference.locked():
        raise HTTPException(429, 'Local model is busy; retry after the current turn')
    if len(session.messages) >= 60:
        raise HTTPException(409, 'Conversation turn limit reached; end this session')
    async with session.lock, a.inference:
        effective = language or session.requested_language
        if effective == 'auto':
            effective = detect_text_language(text, fallback='en')
        if effective in ('en', 'hi', 'bn'):
            session.language = effective
        user = {'role': 'user', 'content': text}
        reply, metrics = '', {}
        async for event in llm().stream(session.messages + [user], session.mode, effective):
            a.session(session_id)
            if event['type'] == 'token':
                reply += event['text']
                yield event
            else:
                metrics = event
        if not reply.strip():
            raise RuntimeError('Local model returned an empty reply')
        session.messages.extend([user, {'role': 'assistant', 'content': reply}])
        severity = urgency(text)
        if severity in ('Urgent', 'Possible emergency'):
            a.publish({'type': 'urgency', 'session_id': session.id, 'urgency': severity, 'advisory': True})
        yield {'type': 'done', 'reply': reply, 'urgency': severity, 'metrics': metrics}


@app.post('/chat', dependencies=private)
async def chat(value: Chat):
    try:
        async for event in turn(value.session_id, value.text):
            if event['type'] == 'done':
                return event
    except (httpx.HTTPError, RuntimeError, ValueError):
        raise HTTPException(503, 'Local model unavailable; retry or end the conversation') from None


@app.post('/chat/stream', dependencies=private)
async def chat_stream(value: Chat):
    assistant().session(value.session_id)
    async def stream():
        try:
            async for event in turn(value.session_id, value.text):
                yield json.dumps(event, ensure_ascii=False) + '\n'
        except (httpx.HTTPError, RuntimeError, ValueError, HTTPException):
            yield json.dumps({'type': 'error', 'message': 'Turn interrupted or local model unavailable'}) + '\n'
    return StreamingResponse(stream(), media_type='application/x-ndjson')


@app.post('/conversation/end', dependencies=private)
async def end(value: End):
    a = assistant()
    session = a.session(value.session_id)
    if session.lock.locked() or a.inference.locked():
        raise HTTPException(409, 'Wait for the active turn or interrupt it before ending')
    async with session.lock, a.inference:
        source = 'ollama'
        try:
            summary = await llm().summarize(session.messages, session.language)
        except (httpx.HTTPError, ValueError, KeyError):
            source = 'fallback-extract'
            text = ' '.join(m['content'] for m in session.messages if m['role'] == 'user')
            summary = Summary(caller=session.caller or 'Unknown', purpose='Summary model unavailable', message=text[:1200], language=session.language)
        if session.caller:
            summary.caller = session.caller
        return a.save(session, summary, source)


@app.post('/speech/transcribe', dependencies=private)
async def transcribe(value: Transcribe):
    if not value.consent:
        raise HTTPException(400, 'Consent required')
    try:
        audio = decode_wav(base64.b64decode(value.audio_base64, validate=True))
    except (ValueError, binascii.Error):
        raise HTTPException(422, 'Expected a valid 16 kHz mono PCM16 WAV of at most 30 seconds') from None
    try:
        started = time.monotonic()
        result = await asyncio.to_thread(app.state.speech.transcribe, audio, value.language)
        return {**result, 'stt_seconds': time.monotonic()-started}
    except Exception:
        raise HTTPException(503, 'Local speech model unavailable; run the model preparation script') from None


@app.post('/speech/synthesize', dependencies=private)
async def synthesize(value: Speech):
    try:
        audio = await asyncio.to_thread(app.state.speech.synthesize, value.text, value.language)
        return Response(audio, media_type='audio/wav')
    except Exception:
        raise HTTPException(503, 'Local speech synthesis unavailable') from None


@app.get('/calls', dependencies=private)
async def calls(q: str = '', urgency: str = ''):
    app.state.db.prune(assistant().settings.retention_days)
    return [r for r in app.state.db.calls() if (not q or q.casefold() in json.dumps(r['summary'], ensure_ascii=False).casefold())
            and (not urgency or r['summary']['urgency'] == urgency)]


@app.get('/calls/{identifier}', dependencies=private)
async def call(identifier: str):
    app.state.db.prune(assistant().settings.retention_days)
    record = app.state.db.call(identifier)
    if not record:
        raise HTTPException(404, 'Conversation not found')
    return record


@app.post('/calls/{identifier}/read', dependencies=private)
async def read(identifier: str):
    record = await call(identifier)
    record['read'] = True
    app.state.db.save_call(record)
    return record


@app.delete('/calls/{identifier}', dependencies=private)
async def delete_call(identifier: str):
    app.state.db.delete(identifier)
    return {'deleted': True}


@app.delete('/calls', dependencies=private)
async def delete_all():
    app.state.db.delete()
    return {'deleted': True}


@app.get('/contacts', dependencies=private)
async def contacts():
    return app.state.db.contacts()


@app.post('/contacts', dependencies=private)
async def contact(value: Contact):
    app.state.db.contact(value.model_dump())
    return value


@app.delete('/contacts/{number}', dependencies=private)
async def delete_contact(number: str):
    app.state.db.delete_contact(number)
    return {'deleted': True}


async def authorize_socket(ws):
    header = ws.headers.get('authorization', '')
    if not header.startswith('Bearer ') or not authenticated(header[7:]):
        await ws.close(code=1008)
        return False
    return True


@app.websocket('/ws/events')
async def events(ws: WebSocket, role: str = ''):
    if not await authorize_socket(ws):
        return
    a = assistant()
    if len(a.listeners) >= 8:
        await ws.close(code=1013)
        return
    await ws.accept()
    is_bridge = role == 'bridge'
    if is_bridge:
        app.state.bridge_clients += 1
        a.publish({'type': 'bridge_status', 'bridge_connected': True})
    queue = asyncio.Queue(maxsize=32)
    a.listeners.add(queue)
    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=15)
            except TimeoutError:
                event = {'type': 'heartbeat'}
            await ws.send_json(event)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        a.listeners.discard(queue)
        if is_bridge:
            app.state.bridge_clients = max(0, app.state.bridge_clients - 1)
            a.publish({'type': 'bridge_status', 'bridge_connected': app.state.bridge_clients > 0})


@app.websocket('/ws/audio')
async def audio_socket(ws: WebSocket):
    if not await authorize_socket(ws):
        return
    if app.state.audio_clients >= 2:
        await ws.close(code=1013)
        return
    app.state.audio_clients += 1
    await ws.accept()
    task = None
    buffer = bytearray()
    session_id = None
    frame_times = []
    generation = 0
    last_vad_size = 0
    endpoint_sent = False
    stream_audio = False
    async def process(pcm, generation_id):
        try:
            session = assistant().session(session_id)
            started = time.monotonic()
            samples = np.frombuffer(pcm, dtype='<i2').astype(np.float32)/32768.0
            transcript = await asyncio.to_thread(app.state.speech.transcribe, samples, session.requested_language)
            if generation_id != generation:
                return
            await ws.send_json({'type': 'transcript', **transcript, 'stt_seconds': time.monotonic()-started})
            if not transcript['text']:
                await ws.send_json({'type': 'ready', 'message': 'No speech detected'})
                return
            turn_lang = transcript['language'] if transcript['language'] in ('en', 'hi', 'bn') else session.language
            if turn_lang in ('en', 'hi', 'bn'):
                session.language = turn_lang
            pending = ''
            chunk_index = 0
            ttfa_seconds = None
            async for event in turn(session_id, transcript['text'], language=turn_lang):
                if generation_id != generation:
                    return
                await ws.send_json(event)
                if stream_audio and event['type'] == 'token':
                    pending += event['text']
                    if len(pending.strip()) >= 18 and pending.rstrip().endswith(('.', '!', '?', '।')):
                        phrase = pending.strip()
                        pending = ''
                        tts_start = time.monotonic()
                        wav = await asyncio.to_thread(app.state.speech.synthesize, phrase, turn_lang)
                        if generation_id == generation:
                            now = time.monotonic()
                            if ttfa_seconds is None:
                                ttfa_seconds = now - started
                            await ws.send_json({
                                'type': 'audio', 'chunk': chunk_index, 'final': False,
                                'wav_base64': base64.b64encode(wav).decode(),
                                'tts_seconds': now - tts_start,
                                'ttfa_seconds': ttfa_seconds,
                                'end_to_end_seconds': now - started,
                            })
                            chunk_index += 1
                if event['type'] == 'done':
                    tail = pending.strip() if stream_audio else event['reply']
                    if tail or chunk_index == 0:
                        tts_start = time.monotonic()
                        wav = await asyncio.to_thread(app.state.speech.synthesize, tail or event['reply'], turn_lang)
                        if generation_id == generation:
                            now = time.monotonic()
                            if ttfa_seconds is None:
                                ttfa_seconds = now - started
                            await ws.send_json({
                                'type': 'audio', 'chunk': chunk_index, 'final': True,
                                'wav_base64': base64.b64encode(wav).decode(),
                                'tts_seconds': now - tts_start,
                                'ttfa_seconds': ttfa_seconds,
                                'end_to_end_seconds': now - started,
                            })
                    elif generation_id == generation:
                        await ws.send_json({'type': 'audio_end', 'ttfa_seconds': ttfa_seconds, 'end_to_end_seconds': time.monotonic() - started})
        except asyncio.CancelledError:
            raise
        except Exception:
            if generation_id == generation:
                await ws.send_json({'type': 'error', 'message': 'Voice turn failed or session expired. Retry or check backend status.'})
    try:
        while True:
            item = await asyncio.wait_for(ws.receive(), timeout=90)
            if item['type'] == 'websocket.disconnect':
                break
            if item.get('bytes') is not None:
                frame = item['bytes']
                now = time.monotonic()
                frame_times = [t for t in frame_times if now-t < 1]
                frame_times.append(now)
                if len(frame_times) > 100 or not session_id or len(frame) > 32000 or len(frame) % 2:
                    await ws.close(code=1008)
                    break
                if task and not task.done():
                    await ws.send_json({'type': 'error', 'message': 'Interrupt before recording a new turn'})
                    continue
                buffer.extend(frame)
                if len(buffer) > 960000:
                    await ws.close(code=1009)
                    break
                if not endpoint_sent and len(buffer) >= 32000 and len(buffer)-last_vad_size >= 16000:
                    last_vad_size = len(buffer)
                    samples = np.frombuffer(bytes(buffer), dtype='<i2').astype(np.float32)/32768.0
                    regions = await asyncio.to_thread(app.state.speech.speech_regions, samples)
                    if regions and len(samples)-regions[-1]['end'] >= 19200:
                        endpoint_sent = True
                        await ws.send_json({'type': 'endpoint', 'message': 'End of speech detected'})
            elif item.get('text') is not None:
                if len(item['text']) > 4096:
                    await ws.close(code=1009)
                    break
                command = json.loads(item['text'])
                kind = command.get('type')
                if kind == 'start':
                    if session_id is not None:
                        raise ValueError('Session already attached')
                    session_id = command.get('session_id')
                    stream_audio = bool(command.get('stream_audio', False))
                    assistant().session(session_id)
                    await ws.send_json({'type': 'ready', 'format': 'pcm_s16le', 'rate': 16000, 'max_seconds': 30})
                elif kind == 'commit' and session_id:
                    if task and not task.done():
                        continue
                    if len(buffer) < 3200:
                        buffer.clear()
                        await ws.send_json({'type': 'error', 'message': 'Record at least 0.1 seconds'})
                        continue
                    task = asyncio.create_task(process(bytes(buffer), generation))
                    buffer.clear()
                    last_vad_size = 0
                    endpoint_sent = False
                elif kind == 'interrupt':
                    generation += 1
                    buffer.clear()
                    last_vad_size = 0
                    endpoint_sent = False
                    if task:
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                    await ws.send_json({'type': 'ready', 'message': 'Interrupted'})
                else:
                    await ws.close(code=1008)
                    break
    except (WebSocketDisconnect, RuntimeError, TimeoutError, ValueError, HTTPException):
        pass
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        app.state.audio_clients -= 1
