"""Provision the authorized debug app over USB; never prints the bearer token."""
import json
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parents[1]
adb = 'D:/AndroidSDK/platform-tools/adb.exe'
devices = subprocess.check_output([adb, 'devices'], text=True)
ready = [line.split()[0] for line in devices.splitlines()[1:] if line.endswith('\tdevice')]
if len(ready) != 1:
    raise SystemExit('Connect exactly one authorized phone with USB debugging enabled')
command = [adb, '-s', ready[0]]
settings = {}
for line in (root/'.env').read_text(encoding='utf-8-sig').splitlines():
    if line and not line.startswith('#'):
        key, value = line.split('=', 1)
        settings[key] = value
payload = json.dumps({'url': 'https://127.0.0.1:8443', 'token': settings['ASSISTANT_API_TOKEN'],
                      'certificate': (root/'certs/server.crt').read_text()}).encode()
subprocess.run(command+['reverse', 'tcp:8443', 'tcp:8443'], check=True)
subprocess.run(command+['shell', 'run-as', 'com.suman.callassistant', 'mkdir', '-p', 'files'], check=True)
subprocess.run(command+['shell', 'run-as', 'com.suman.callassistant', 'sh', '-c', "'cat > files/pairing.json'"], input=payload, check=True)
print('Paired credentials delivered privately. Reconnect in the app to import them into Android Keystore storage.')
