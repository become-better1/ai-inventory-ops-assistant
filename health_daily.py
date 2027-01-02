"""Daily Health Auto Export summaries. Private revision history outside the business DB."""
import datetime as dt
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

ZONE = dt.timezone(dt.timedelta(hours=8))
LIMITS = {'sleep_minutes': 1440, 'steps': 500000, 'distance_m': 500000}


def validate(row):
    if not isinstance(row, dict) or set(row) != {'day', *LIMITS}:
        raise ValueError('Unexpected health fields')
    day = dt.date.fromisoformat(row['day'])
    if day.isoformat() != row['day'] or day > dt.datetime.now(ZONE).date():
        raise ValueError('Invalid observation date')
    for field, limit in LIMITS.items():
        value = row[field]
        if value is not None and (type(value) is not int or not 0 <= value <= limit):
            raise ValueError('Invalid health measurement')
    if all(row[k] is None for k in LIMITS):
        raise ValueError('Empty observation')


def cache(db):
    return Path(str(db) + '.health.sqlite3')


def ingest(db, rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 31:
        raise ValueError('Invalid batch')
    for row in rows:
        validate(row)
    if len({r['day'] for r in rows}) != len(rows):
        raise ValueError('Duplicate date')
    with closing(sqlite3.connect(cache(db))) as c, c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('''CREATE TABLE IF NOT EXISTS daily (
            day TEXT, version INTEGER, payload TEXT, received TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(day,version))''')
        count = 0
        for row in rows:
            old = c.execute('SELECT version,payload FROM daily WHERE day=? ORDER BY version DESC LIMIT 1',
                            (row['day'],)).fetchone()
            if old:
                previous = json.loads(old[1])
                if row == previous:
                    continue
                if any(previous[k] is not None and row[k] is None for k in LIMITS):
                    raise ValueError('Incomplete update; previous summary retained')
            c.execute('INSERT INTO daily(day,version,payload) VALUES(?,?,?)',
                      (row['day'],old[0]+1 if old else 1,json.dumps(row)))
            count += 1
        return count


def restore(db, day, version, expected):
    with closing(sqlite3.connect(cache(db).resolve().as_uri()+'?mode=rw',uri=True)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        current = c.execute('SELECT max(version) FROM daily WHERE day=?',(day,)).fetchone()[0]
        if not current or current != expected or not 1 <= version < current:
            raise ValueError('Invalid or stale revision')
        c.execute('INSERT INTO daily(day,version,payload) SELECT day,?,payload FROM daily '
                  'WHERE day=? AND version=?',(current+1,day,version))


def read(db, req):
    if (req.domains != ['memory'] or 'memory' not in req.authorized_domains
            or not req.sensitive_confirmed or req.case_topic or req.topic or req.status or req.updated_since):
        raise ValueError('Health summary requires explicit confirmed access')
    if req.query and dt.date.fromisoformat(req.query).isoformat() != req.query:
        raise ValueError('Use YYYY-MM-DD')
    path = cache(db)
    rows = []
    if path.is_file():
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as c:
            rows = c.execute('''SELECT d.payload,d.version,d.received FROM daily d
                WHERE (? IS NULL OR d.day=?) AND d.version=(
                SELECT max(version) FROM daily WHERE day=d.day)
                ORDER BY d.day DESC LIMIT ? OFFSET ?''',
                (req.query,req.query,req.limit+1,req.offset)).fetchall()
    items = []
    for payload, version, stamp in rows[:req.limit]:
        row = json.loads(payload)
        validate(row)
        items.append(dict(domain='memory',kind='health_daily',details=row,version=version,
                          received_utc=stamp,partial_day=row['day']==str(dt.datetime.now(ZONE).date())))
    return dict(items=items,has_more=len(rows)>req.limit,timezone='UTC+08:00',
                guidance='睡眠分钟按醒来日，步数与步行跑步米数按活动日。当天未结束，缺失未知。'
                         '仅是导出摘要，不能判断疾病、睡眠原因或自动判定目标完成。')


def receive(path, checksum, key, db):
    if path.stat().st_size > 32768:
        raise ValueError('Oversized batch')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != checksum:
        raise ValueError('Transfer mismatch')
    result = subprocess.run(['openssl','cms','-decrypt','-binary','-inform','DER','-inkey',str(key)],
                            input=raw,capture_output=True,check=True,timeout=10)
    return ingest(db,json.loads(result.stdout))


if __name__ == '__main__':
    os.umask(0o077)
    count = receive(Path(sys.argv[1]),sys.argv[2],Path.home()/'.life-health/key.pem','data/personal.sqlite3')
    print('HEALTH_OK',count,sys.argv[2])
