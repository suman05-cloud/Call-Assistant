import asyncio
import base64
import io
import json
import time
import wave
import numpy as np
import pytest
from starlette.websockets import WebSocketDisconnect
from app.main import app
from app.database import Database
from app.ai.llm import default_greeting
from app.ai.speech import decode_wav, normalize_audio
from app.ai.tts import PluggableTTS, clean_for_speech, detect_text_language
from app.schemas import Summary
from app.services import urgency, explicit_callback
from test_api import client, TOKEN

HEADERS = {'Authorization': f'Bearer {TOKEN}'}


def post(client, path, value=None):
    return client.post(path, json=value, headers=HEADERS)


def session(client):
    assert post(client, '/assistant/enable').status_code == 200
    return post(client, '/conversation/start', {'consent': True, 'transport': 'text-demo'}).json()['session_id']


def test_start_requires_consent_and_enable(client):
    assert post(client, '/conversation/start', {'consent': True}).status_code == 409
    post(client, '/assistant/enable')
    assert post(client, '/conversation/start', {'consent': False}).status_code == 400


def test_mode_expiration(client):
    post(client, '/assistant/mode', {'name': 'Exam', 'duration_minutes': 1})
    assert client.get('/assistant/status', headers=HEADERS).json()['mode']['name'] == 'Exam'
    app.state.db.set_config('mode', {'name': 'Exam', 'expires_at': time.time()-1})
    assert client.get('/assistant/status', headers=HEADERS).json()['mode']['name'] == 'Available'


def test_session_timeout_and_disable(client):
    identifier = session(client)
    app.state.assistant.sessions[identifier].created -= 2000
    assert post(client, '/chat', {'session_id': identifier, 'text': 'hello'}).status_code == 410
    identifier = session(client)
    post(client, '/assistant/disable')
    assert post(client, '/chat', {'session_id': identifier, 'text': 'hello'}).status_code == 404


def test_chat_and_summary_lifecycle(client, monkeypatch):
    class FakeLLM:
        async def stream(self, messages, mode, language):
            assert messages[-1]['content'] == 'Please call me back, it is urgent'
            yield {'type': 'token', 'text': 'I will flag your message.'}
            yield {'type': 'metrics', 'llm_seconds': 1}
        async def summarize(self, messages, language='auto'):
            return Summary(caller='Test', message='Requested a callback', callback_requested=True)
    monkeypatch.setattr('app.main.llm', FakeLLM)
    identifier = session(client)
    response = post(client, '/chat', {'session_id': identifier, 'text': 'Please call me back, it is urgent'})
    assert response.json()['urgency'] == 'Urgent'
    record = post(client, '/conversation/end', {'session_id': identifier}).json()
    assert record['summary']['callback_requested'] is True
    assert record['transcript'] is None
    assert record['summary']['urgency'] == 'Urgent'
    assert len(client.get('/calls?q=callback', headers=HEADERS).json()) == 1
    assert post(client, f'/calls/{identifier}/read').json()['read']
    assert Database(app.state.db.path).call(identifier)['summary']['message'] == 'Requested a callback'
    client.delete(f'/calls/{identifier}', headers=HEADERS)
    assert client.get(f'/calls/{identifier}', headers=HEADERS).status_code == 404


def test_failed_turn_does_not_commit_messages(client, monkeypatch):
    class BrokenLLM:
        async def stream(self, *args):
            yield {'type': 'token', 'text': 'Partial'}
            raise RuntimeError('offline')
    monkeypatch.setattr('app.main.llm', BrokenLLM)
    identifier = session(client)
    assert post(client, '/chat', {'session_id': identifier, 'text': 'hello'}).status_code == 503
    assert len(app.state.assistant.sessions[identifier].messages) == 1


def test_summary_fallback_is_labeled(client, monkeypatch):
    class BrokenLLM:
        async def summarize(self, messages, language='auto'):
            raise ValueError('invalid JSON')
    monkeypatch.setattr('app.main.llm', BrokenLLM)
    identifier = session(client)
    record = post(client, '/conversation/end', {'session_id': identifier}).json()
    assert record['summary_source'] == 'fallback-extract'


def test_settings_and_retention(client):
    value = {'preferred_language': 'bn', 'retention_days': 1, 'store_transcripts': True, 'max_conversation_seconds': 90, 'answer_delay_seconds': 5}
    assert post(client, '/assistant/settings', value).status_code == 200
    assert app.state.db.get_config('settings', {}) == value
    app.state.db.save_call({'id': 'old', 'created': time.time()-172800})
    assert client.get('/calls', headers=HEADERS).json() == []
    assert post(client, '/assistant/settings', {'retention_days': 0}).status_code == 422


def test_eating_mode_and_call_triggers(client):
    assert post(client, '/call/incoming', {'call_id': '1', 'caller_name': 'Mom'}).status_code == 409
    post(client, '/assistant/enable')
    post(client, '/assistant/mode', {'name': 'Eating', 'duration_minutes': 30})
    status = client.get('/assistant/status', headers=HEADERS).json()
    assert status['mode']['name'] == 'Eating'
    assert 'eating right now' in status['greeting_preview']
    assert status['bridge_connected'] is False

    with client.websocket_connect('/ws/events?role=bridge', headers=HEADERS) as bridge_ws:
        assert client.get('/assistant/status', headers=HEADERS).json()['bridge_connected'] is True
        res = post(client, '/call/incoming', {'call_id': '42', 'caller_name': 'Rahul', 'caller_number': '+919999999999'})
        assert res.status_code == 200 and res.json()['triggered'] is True
        # Drain bridge_status and check call_incoming arrived
        received = [bridge_ws.receive_json(), bridge_ws.receive_json()]
        incoming = next(e for e in received if e['type'] == 'call_incoming')
        assert incoming['call_id'] == '42' and 'eating right now' in incoming['greeting']
        assert post(client, '/call/ended', {'call_id': '42'}).status_code == 200
        assert bridge_ws.receive_json()['type'] == 'call_ended'


def test_contacts_and_delete_all(client):
    assert post(client, '/contacts', {'name': 'Test', 'number': '+910000000000', 'policy': 'bypass'}).status_code == 200
    assert client.get('/contacts', headers=HEADERS).json()[0]['policy'] == 'bypass'
    client.delete('/contacts/+910000000000', headers=HEADERS)
    assert client.get('/contacts', headers=HEADERS).json() == []
    assert client.delete('/calls', headers=HEADERS).json()['deleted']


def test_body_limit_and_audio_validation(client):
    assert client.post('/speech/transcribe', content=b'x'*1400001, headers=HEADERS).status_code == 413
    assert post(client, '/speech/transcribe', {'audio_base64': 'garbage', 'consent': True}).status_code == 422
    assert post(client, '/speech/transcribe', {'audio_base64': 'AAAA', 'consent': False}).status_code == 400


@pytest.mark.parametrize('route', ['/ws/audio', '/ws/events'])
def test_socket_authentication(client, route):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(route):
            pass


def test_socket_frame_bounds_and_session(client):
    identifier = session(client)
    with client.websocket_connect('/ws/audio', headers=HEADERS) as ws:
        ws.send_json({'type': 'start', 'session_id': identifier})
        assert ws.receive_json()['type'] == 'ready'
        ws.send_bytes(b'x'*32002)
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_silent_audio_socket(client, monkeypatch):
    monkeypatch.setattr(app.state.speech, 'transcribe', lambda *args: {'text': '', 'language': 'en', 'speech_detected': False})
    identifier = session(client)
    with client.websocket_connect('/ws/audio', headers=HEADERS) as ws:
        ws.send_json({'type': 'start', 'session_id': identifier})
        ws.receive_json()
        ws.send_bytes(b'\0'*3200)
        ws.send_json({'type': 'commit'})
        assert ws.receive_json()['speech_detected'] is False
        assert ws.receive_json()['type'] == 'ready'


def test_pcm_validation():
    target = io.BytesIO()
    with wave.open(target, 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)
        wav.writeframes(b'\0'*3200)
    samples = decode_wav(target.getvalue())
    assert samples.shape == (1600,) and not np.any(samples)
    with pytest.raises(ValueError):
        decode_wav(b'not wave')


@pytest.mark.parametrize('text,expected', [('urgent','Urgent'), ('জরুরি','Urgent'), ('आपातकाल','Urgent'), ('not breathing','Possible emergency'), ('hello','Normal')])
def test_advisory_urgency(text, expected):
    assert urgency(text) == expected


def test_callback_confirmation():
    assert explicit_callback('Please ask Suman to call me tomorrow.')
    assert not explicit_callback('Do not call me.')
    assert explicit_callback('আমাকে ফোন করতে বলবেন।')


def test_bengali_and_tts_routing(client, tmp_path, monkeypatch):
    assert detect_text_language('নমস্কার, আমি রাহুল বলছি।') == 'bn'
    assert detect_text_language('नमस्ते, मैं राहुल हूँ।') == 'hi'
    assert detect_text_language('Hello Suman') == 'en'
    assert clean_for_speech('**নমস্কার** `hi`') == 'নমস্কার hi'
    assert 'সুমন' in default_greeting({}, 'bn')

    tts = PluggableTTS(voices_dir=tmp_path)
    assert tts.engines() == {'en': 'espeak-ng', 'hi': 'espeak-ng', 'bn': 'espeak-ng'}
    monkeypatch.setattr(tts.piper, 'available', lambda lang: lang == 'bn')
    monkeypatch.setattr(tts.piper, 'synthesize', lambda text, lang: b'RIFFpiper-bn')
    assert tts.synthesize('নমস্কার', 'auto') == b'RIFFpiper-bn'

    assert post(client, '/assistant/enable').status_code == 200
    started = post(client, '/conversation/start', {'consent': True, 'language': 'bn', 'transport': 'acoustic-bridge'})
    assert started.status_code == 200
    assert 'সুমন' in started.json()['greeting']
    assert started.json()['transport'] == 'acoustic-bridge'


def test_normalize_audio():
    silence = np.zeros(1600, dtype=np.float32)
    assert not np.any(normalize_audio(silence))
    quiet = np.sin(np.linspace(0, 20, 1600, dtype=np.float32)) * 0.04
    boosted = normalize_audio(quiet)
    assert float(np.max(np.abs(boosted))) > 0.55


def test_banglish_mixed_and_per_turn_auto(client, monkeypatch):
    assert detect_text_language('Amar kal urgent assignment ache, Suman ke call korte bolben') == 'bn'
    assert detect_text_language('Mera naam Rahul hai, kal call karna') == 'hi'
    assert urgency('Bhai eta khub dorkar ache') == 'Urgent'
    assert explicit_callback('Suman ke kal call korte bolben')

    seen_languages = []

    class MultiLangLLM:
        async def stream(self, messages, mode, language='auto'):
            seen_languages.append(language)
            yield {'type': 'token', 'text': 'First short sentence. '}
            yield {'type': 'token', 'text': 'Second sentence.'}
            yield {'type': 'metrics', 'llm_seconds': 0.5}

    monkeypatch.setattr('app.main.llm', MultiLangLLM)
    monkeypatch.setattr(app.state.speech, 'synthesize', lambda text, lang='auto': b'RIFF' + text.encode('utf-8'))

    transcriptions = iter([
        {'text': 'Hello Suman', 'language': 'en', 'speech_detected': True},
        {'text': 'Amar kal college assignment ache, call korte bolben', 'language': 'bn', 'speech_detected': True},
    ])
    monkeypatch.setattr(app.state.speech, 'transcribe', lambda samples, lang='auto': (
        assert_auto(lang), next(transcriptions)
    )[1])

    def assert_auto(lang):
        assert lang == 'auto'

    assert post(client, '/assistant/enable').status_code == 200
    sid = post(client, '/conversation/start', {'consent': True, 'language': 'auto', 'transport': 'acoustic-bridge'}).json()['session_id']
    with client.websocket_connect('/ws/audio', headers=HEADERS) as ws:
        ws.send_json({'type': 'start', 'session_id': sid, 'stream_audio': True})
        assert ws.receive_json()['type'] == 'ready'

        ws.send_bytes(b'\x01\x00' * 1600)
        ws.send_json({'type': 'commit'})
        chunks = []
        while True:
            evt = ws.receive_json()
            if evt['type'] == 'audio':
                chunks.append(evt)
                if evt['final']:
                    break
        assert len(chunks) == 2 and not chunks[0]['final'] and chunks[1]['final']

        ws.send_bytes(b'\x01\x00' * 1600)
        ws.send_json({'type': 'commit'})
        while True:
            evt = ws.receive_json()
            if evt['type'] == 'audio' and evt['final']:
                break

    assert seen_languages == ['en', 'bn']
    assert app.state.assistant.sessions[sid].requested_language == 'auto'
