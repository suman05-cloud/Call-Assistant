"""Synthetic local end-to-end checks; never records the microphone or real calls."""
import base64
import io
import json
import subprocess
import time
import wave
import numpy as np
from websockets.sync.client import connect
from local_api import api, request, CONTEXT, HEADERS, ROOT


def pcm16k(wav_bytes):
    with wave.open(io.BytesIO(wav_bytes), 'rb') as wav:
        assert wav.getsampwidth() == 2 and wav.getnchannels() == 1
        source = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2')
        rate = wav.getframerate()
    count = round(len(source)*16000/rate)
    converted = np.interp(np.arange(count)*rate/16000, np.arange(len(source)), source).astype('<i2').tobytes()
    # Trailing silence makes endpoint/silence handling measurable.
    converted += b'\0'*16000
    output = io.BytesIO()
    with wave.open(output,'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000); wav.writeframes(converted)
    return converted, output.getvalue()


def main():
    report = {'synthetic_test': True, 'raw_audio_saved': False, 'checks': {}, 'languages': {}}
    original = api('GET','/assistant/status')
    identifiers = []
    api('POST','/assistant/enable')
    try:
        report['checks']['model_present'] = api('GET','/models')['installed']
        texts = {'en': 'Hello. My name is Rahul. Please ask Suman to call me tomorrow about the college assignment.',
                 'hi': 'नमस्ते। मेरा नाम राहुल है। सुमन को कल मुझे फोन करने के लिए कहिए।',
                 'bn': 'নমস্কার। আমার নাম রাহুল। সুমনকে কাল আমাকে ফোন করতে বলবেন।'}
        english_pcm = None
        for language, text in texts.items():
            started = time.monotonic()
            with request('POST','/speech/synthesize',{'text':text,'language':language}) as response:
                audio = response.read()
            elapsed = time.monotonic()-started
            pcm, wav = pcm16k(audio)
            if language == 'en': english_pcm = pcm
            transcription = api('POST','/speech/transcribe',{'audio_base64':base64.b64encode(wav).decode(),'consent':True,'language':language})
            report['languages'][language] = {'tts_seconds': elapsed, **transcription}
            report['languages'][language]['nonempty_recognition'] = bool(transcription['text'])
        silent = io.BytesIO()
        with wave.open(silent,'wb') as wav:
            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000); wav.writeframes(b'\0'*32000)
        result = api('POST','/speech/transcribe',{'audio_base64':base64.b64encode(silent.getvalue()).decode(),'consent':True})
        assert result['text'] == '' and result['speech_detected'] is False
        report['checks']['vad_rejects_silence'] = True
        started = api('POST','/conversation/start',{'consent':True,'caller_name':'Synthetic benchmark','transport':'microphone-demo'})
        identifier = started['session_id']; identifiers.append(identifier)
        first = None; begin = time.monotonic(); reply = ''
        with request('POST','/chat/stream',{'session_id':identifier,'text':'Hello, I am Rahul. Please ask Suman to call me tomorrow about the college assignment.'}) as response:
            for line in response:
                event = json.loads(line)
                assert event['type'] != 'error', event
                if event['type'] == 'token':
                    first = first if first is not None else time.monotonic()-begin
                    reply += event['text']
                if event['type'] == 'done': report['llm_metrics'] = event['metrics']
        assert reply
        report['llm_reply'] = reply
        report['client_ttft_seconds'] = first
        with connect('wss://127.0.0.1:8443/ws/audio', ssl=CONTEXT, additional_headers=HEADERS, max_size=8000000, open_timeout=10) as socket:
            socket.send(json.dumps({'type':'start','session_id':identifier}))
            assert json.loads(socket.recv(timeout=10))['type'] == 'ready'
            for offset in range(0,len(english_pcm),16000): socket.send(english_pcm[offset:offset+16000])
            socket.send(json.dumps({'type':'commit'}))
            while True:
                event = json.loads(socket.recv(timeout=240))
                assert event['type'] != 'error', event
                if event['type'] == 'transcript': report['websocket_transcript'] = event['text']
                if event['type'] == 'audio':
                    assert base64.b64decode(event['wav_base64']).startswith(b'RIFF')
                    report['voice_pipeline'] = {k:v for k,v in event.items() if k!='wav_base64'}
                    break
            socket.send(json.dumps({'type':'interrupt'}))
            assert json.loads(socket.recv(timeout=10))['type']=='ready'
        record = api('POST','/conversation/end',{'session_id':identifier})
        assert record['summary']['message'] and record['summary_source']=='ollama'
        report['summary'] = record['summary']
        assert api('GET',f'/calls/{identifier}')['id'] == identifier
        report['checks']['saved_summary'] = True
        report['system'] = api('GET','/system/status')
        gpu = subprocess.run(['nvidia-smi','--query-gpu=name,memory.used,memory.total,utilization.gpu','--format=csv,noheader'],capture_output=True,text=True,timeout=10)
        report['host_gpu_after_test'] = gpu.stdout.strip()
        report['checks']['complete'] = True
    finally:
        for identifier in identifiers:
            try: api('DELETE',f'/calls/{identifier}')
            except Exception: pass
        if not original['enabled']: api('POST','/assistant/disable')
        (ROOT/'reports').mkdir(exist_ok=True)
        (ROOT/'reports/benchmark.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'checks':report['checks'],'languages':list(report['languages']),'report':'reports/benchmark.json'},ensure_ascii=False))


if __name__=='__main__': main()
