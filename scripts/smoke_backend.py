import urllib.error
from local_api import api, request

assert api('GET','/health')['phase']=='local-voice-prototype'
print('PASS: HTTPS health with explicit certificate trust')
try:
    request('GET','/assistant/status',authenticated=False)
    raise AssertionError('Anonymous status access unexpectedly allowed')
except urllib.error.HTTPError as error:
    assert error.code==401
print('PASS: anonymous access denied')
status=api('GET','/assistant/status')
assert status['owner']=='Suman' and not status['automatic_sim_answering']
print('PASS: Suman status and cellular automation disabled')
assert api('GET','/models')['installed']
print('PASS: existing Qwen model available')
