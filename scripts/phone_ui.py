"""Read-only UI inspection helper for this app; never prints pairing credentials."""
import subprocess
import xml.etree.ElementTree as ET

ADB = 'D:/AndroidSDK/platform-tools/adb.exe'


def nodes():
    subprocess.run([ADB, 'shell', 'uiautomator', 'dump', '/data/local/tmp/suman-window.xml'], check=True, capture_output=True)
    data = subprocess.check_output([ADB, 'shell', 'cat', '/data/local/tmp/suman-window.xml'])
    root = ET.fromstring(data)
    return [node.attrib for node in root.iter('node') if node.get('package') == 'com.suman.callassistant']


if __name__ == '__main__':
    for a in nodes():
        label = a.get('text') or a.get('content-desc')
        if label:
            print(label.encode('ascii', 'backslashreplace').decode()[:500], a.get('bounds'), 'enabled='+a.get('enabled',''))
