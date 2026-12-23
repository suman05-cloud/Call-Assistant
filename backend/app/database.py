import json
import sqlite3
import time
from pathlib import Path


class Database:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS calls (id TEXT PRIMARY KEY, created REAL NOT NULL, record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS contacts (number TEXT PRIMARY KEY, record TEXT NOT NULL);
            ''')

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def get_config(self, key, default):
        with self.connect() as db:
            row = db.execute('SELECT value FROM config WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_config(self, key, value):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO config VALUES (?,?)', (key, json.dumps(value)))

    def save_call(self, record):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO calls VALUES (?,?,?)',
                       (record['id'], record['created'], json.dumps(record, ensure_ascii=False)))

    def prune(self, days):
        with self.connect() as db:
            db.execute('DELETE FROM calls WHERE created < ?', (time.time() - days * 86400,))

    def calls(self):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute('SELECT record FROM calls ORDER BY created DESC LIMIT 500')]

    def call(self, identifier):
        with self.connect() as db:
            row = db.execute('SELECT record FROM calls WHERE id=?', (identifier,)).fetchone()
        return json.loads(row[0]) if row else None

    def delete(self, identifier=None):
        with self.connect() as db:
            if identifier is None:
                db.execute('DELETE FROM calls')
            else:
                db.execute('DELETE FROM calls WHERE id=?', (identifier,))

    def contacts(self):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute('SELECT record FROM contacts ORDER BY number')]

    def contact(self, record):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO contacts VALUES (?,?)', (record['number'], json.dumps(record)))

    def delete_contact(self, number):
        with self.connect() as db:
            db.execute('DELETE FROM contacts WHERE number=?', (number,))
