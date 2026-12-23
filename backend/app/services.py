import asyncio
from dataclasses import dataclass, field
import time
import re
import uuid
from fastapi import HTTPException
from app.schemas import Mode, Settings, Summary


def urgency(text):
    """Conservative advisory fallback, never a guarantee or emergency decision."""
    text = text.casefold()
    if any(term in text for term in ['not breathing', 'unconscious', 'heart attack', 'প্রাণ', 'बेहोश', 'medical emergency', 'accident']):
        return 'Possible emergency'
    if any(term in text for term in ['urgent', 'emergency', 'জরুরি', 'জরুরী', 'आपातकाल', 'तुरंत', 'joruri', 'khub dorkar', 'bahut zaroori', 'jaldi']):
        return 'Urgent'
    if any(term in text for term in ['important', 'deadline', 'গুরুত্বপূর্ণ', 'ज़रूरी', 'dorkar', 'zaroori']):
        return 'Important'
    return 'Normal'


RANK = {'Normal': 0, 'Important': 1, 'Urgent': 2, 'Possible emergency': 3}


def explicit_callback(text):
    for sentence in re.split(r'[.!?।\n]', text.casefold()):
        if any(negative in sentence for negative in ['do not call', "don't call", 'no callback', 'ফোন করবেন না', 'फोन मत', 'call korben na']):
            continue
        if any(phrase in sentence for phrase in [
            'call me', 'call back', 'callback please', 'call korte', 'call korben',
            'phone korte', 'phone korben', 'korte bolben', 'kol kutthi', 'kurti balben',
            'আমাকে ফোন', 'আমায় ফোন', 'मुझे फोन', 'मुझे कॉल', 'call karna',
        ]):
            return True
    return False


@dataclass
class Session:
    id: str
    created: float
    caller: str
    language: str
    transport: str
    mode: dict
    duration_limit: int
    requested_language: str = 'auto'
    messages: list = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class Assistant:
    def __init__(self, db):
        self.db = db
        self.settings = Settings.model_validate(db.get_config('settings', Settings().model_dump()))
        self.enabled = False  # Fail closed on every restart.
        self.sessions = {}
        self.listeners = set()
        self.inference = asyncio.Lock()

    def mode(self):
        value = self.db.get_config('mode', {'name': 'Available', 'greeting': '', 'expires_at': None})
        if value.get('expires_at') and value['expires_at'] <= time.time():
            value = {'name': 'Available', 'greeting': '', 'expires_at': None}
            self.db.set_config('mode', value)
        return value

    def set_mode(self, mode: Mode):
        self.db.set_config('mode', {'name': mode.name, 'greeting': mode.greeting,
                                   'expires_at': time.time() + mode.duration_minutes * 60 if mode.name != 'Available' else None})
        return self.mode()

    def start(self, request):
        self.expire_sessions()
        if not request.consent:
            raise HTTPException(400, 'Obtain consent before transcription or conversation storage')
        if not self.enabled:
            raise HTTPException(409, 'Enable the prototype first')
        if len(self.sessions) >= 4:
            raise HTTPException(429, 'Too many active sessions')
        language = request.language if request.language != 'auto' else self.settings.preferred_language
        session = Session(str(uuid.uuid4()), time.time(), request.caller_name, language, request.transport,
                          self.mode(), self.settings.max_conversation_seconds, requested_language=language)
        self.sessions[session.id] = session
        return session

    def expire_sessions(self):
        for identifier, session in list(self.sessions.items()):
            if time.time() - session.created > session.duration_limit and not session.lock.locked():
                self.sessions.pop(identifier, None)

    def session(self, identifier):
        session = self.sessions.get(identifier)
        if not session:
            raise HTTPException(404, 'Session not found or expired')
        if time.time() - session.created > session.duration_limit:
            self.sessions.pop(identifier, None)
            raise HTTPException(410, 'Conversation time limit reached; start a new session')
        if not self.enabled:
            raise HTTPException(409, 'Prototype disabled')
        return session

    def publish(self, event):
        for queue in list(self.listeners):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(event)

    def save(self, session, summary: Summary, summary_source):
        caller_text = ' '.join(m['content'] for m in session.messages if m['role'] == 'user')
        advisory = urgency(caller_text)
        if explicit_callback(caller_text):
            summary.callback_requested = True
        if summary.language == 'unknown' and session.language != 'auto':
            summary.language = session.language
        if RANK[advisory] > RANK[summary.urgency]:
            summary.urgency = advisory
        record = {'id': session.id, 'created': session.created, 'duration_seconds': round(time.time()-session.created),
                  'transport': session.transport, 'mode': session.mode, 'summary': summary.model_dump(),
                  'summary_source': summary_source, 'read': False,
                  'transcript': session.messages if self.settings.store_transcripts else None}
        self.db.save_call(record)
        self.sessions.pop(session.id, None)
        self.publish({'type': 'summary', 'id': session.id, 'urgency': summary.urgency})
        return record
