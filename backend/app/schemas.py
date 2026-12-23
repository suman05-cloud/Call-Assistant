from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

Language = Literal['auto', 'en', 'hi', 'bn']
Urgency = Literal['Normal', 'Important', 'Urgent', 'Possible emergency']


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Mode(StrictModel):
    name: Literal['Available', 'Busy', 'Meeting', 'Exam', 'Sleeping', 'Eating', 'Driving', 'Studying', 'Do Not Disturb', 'Custom'] = 'Available'
    duration_minutes: int = Field(default=60, ge=1, le=1440)
    greeting: str = Field(default='', max_length=400)


class Settings(StrictModel):
    preferred_language: Language = 'auto'
    retention_days: int = Field(default=7, ge=1, le=365)
    store_transcripts: bool = False
    max_conversation_seconds: int = Field(default=600, ge=30, le=1800)
    answer_delay_seconds: int = Field(default=3, ge=1, le=20)


class IncomingCall(StrictModel):
    call_id: str = Field(min_length=1, max_length=64)
    caller_name: str = Field(default='', max_length=100)
    caller_number: str = Field(default='', max_length=40)
    speakerphone_active: bool = True


class CallEnded(StrictModel):
    call_id: str = Field(min_length=1, max_length=64)


class Start(StrictModel):
    consent: bool
    caller_name: str = Field(default='', max_length=100)
    language: Language = 'auto'
    transport: Literal['microphone-demo', 'text-demo', 'acoustic-bridge'] = 'microphone-demo'


class Chat(StrictModel):
    session_id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=2000)


class End(StrictModel):
    session_id: str = Field(min_length=1, max_length=64)


class Speech(StrictModel):
    text: str = Field(min_length=1, max_length=1500)
    language: Language = 'auto'


class Transcribe(StrictModel):
    audio_base64: str = Field(min_length=1, max_length=1300000)
    consent: bool
    language: Language = 'auto'


class Summary(StrictModel):
    caller: str = Field(default='Unknown', max_length=100)
    purpose: str = Field(default='', max_length=300)
    message: str = Field(default='', max_length=1200)
    urgency: Urgency = 'Normal'
    callback_requested: bool = False
    language: str = Field(default='unknown', max_length=30)


class Contact(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    number: str = Field(min_length=1, max_length=40, pattern=r'^[+0-9 ()-]+$')
    policy: Literal['normal', 'priority', 'bypass', 'blocked'] = 'normal'
