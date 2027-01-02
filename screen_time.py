"""Daily observations only. Separate, revisioned cache, never a goal or memory write."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from contextlib import closing

ZONE = dt.timezone(dt.timedelta(hours=8))
FIELDS = {'day', 'device', 'seconds', 'after_23', 'flags', 'apple_minutes'}
FLAGS = {'unpaired', 'switch_gap', 'overlap', 'long_session', 'synced_late', 'partial_day',
         'missing', 'coverage', 'mismatch', 'in_progress'}


def validate(r):
    if not isinstance(r, dict) or set(r) != FIELDS or r['device'] not in ('mac', 'iphone'):
        raise ValueError('Invalid daily aggregate')
    day = dt.date.fromisoformat(r['day'])
    if day.isoformat() != r['day'] or day > dt.datetime.now(ZONE).date():
        raise ValueError('Invalid day')
    flags = r['flags']
    if not isinstance(flags, list) or not set(flags) <= FLAGS or flags != sorted(set(flags)):
        raise ValueError('Invalid quality flags')
    m = r['apple_minutes']
    if m is not None and (type(m) is not int or not 0 <= m <= 1440):
        raise ValueError('Invalid Apple duration')
    n, late = r['seconds'], r['after_23']
    if 'missing' in flags:
        if n is not None or late is not None:
            raise ValueError('Missing durations must be null')
    elif (type(n) is not int or type(late) is not int or
          not 0 <= late <= min(n, 3600) or not 0 < n <= 86400):
        raise ValueError('Invalid observed duration')


def digest(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()


def cache_path(db):
    return Path(str(db) + '.screen.sqlite3')


def ingest(db, batch):
    if not isinstance(batch, list) or not 1 <= len(batch) <= 64:
        raise ValueError('Invalid batch')
    for row in batch:
        validate(row)
    if len({(r['day'], r['device']) for r in batch}) != len(batch):
        raise ValueError('Duplicate observation')
    with closing(sqlite3.connect(cache_path(db))) as c, c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('''CREATE TABLE IF NOT EXISTS daily (
            day TEXT, device TEXT, version INTEGER, hash TEXT, payload TEXT,
            received TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(day,device,version))''')
        changed = 0
        for r in batch:
            key = r['day'], r['device']
            prev = c.execute('SELECT version,hash,payload FROM daily WHERE day=? AND device=? '
                             'ORDER BY version DESC LIMIT 1', key).fetchone()
            if prev and prev[1] == digest(r):
                continue
            if prev:
                old = json.loads(prev[2])
                if old['seconds'] is not None and r['seconds'] is None:
                    raise ValueError('Refusing to replace observation with missing data')
                if old['apple_minutes'] is not None and r['apple_minutes'] is None:
                    raise ValueError('Missing manual reference')
            c.execute('INSERT INTO daily(day,device,version,hash,payload) VALUES(?,?,?,?,?)',
                      (*key, prev[0]+1 if prev else 1, digest(r), json.dumps(r)))
            changed += 1
        return changed


def restore(db, day, device, version, expected):
    """Operator rollback. Append an existing revision under an optimistic lock."""
    path = cache_path(db)
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=rw', uri=True)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        args = day, device
        latest = c.execute('SELECT max(version) FROM daily WHERE day=? AND device=?',args).fetchone()[0]
        if latest != expected or not 1 <= version < latest:
            raise ValueError('Invalid version')
        c.execute('INSERT INTO daily(day,device,version,hash,payload) '
                  'SELECT day,device,?,hash,payload FROM daily WHERE day=? AND device=? AND version=?',
                  (expected+1,*args,version))


def read(db, req):
    if (req.domains != ['memory'] or not req.sensitive_confirmed or req.case_topic
            or req.topic or req.status or req.updated_since):
        raise ValueError('Screen time requires separate confirmed memory access')
    if req.query and dt.date.fromisoformat(req.query).isoformat() != req.query:
        raise ValueError('Use YYYY-MM-DD')
    rows = []
    path = cache_path(db)
    if path.is_file():
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as c:
            rows = c.execute('''SELECT d.payload,d.version,d.received FROM daily d
                WHERE (? IS NULL OR d.day=?) AND d.version=(
                  SELECT max(version) FROM daily WHERE day=d.day AND device=d.device)
                ORDER BY d.day DESC,d.device LIMIT ? OFFSET ?''',
                (req.query, req.query, req.limit+1, req.offset)).fetchall()
    items = []
    for payload, version, stamp in rows[:req.limit]:
        row = json.loads(payload)
        validate(row)
        items.append(dict(domain='memory', kind='screen_time_observation', version=version,
                          received_utc=stamp, details=row))
    return dict(items=items, has_more=len(rows)>req.limit, timezone='UTC+08:00',
                guidance='分设备展示。apple_minutes 是手动核对的官方分钟数，优先用于当天总量。'
                'seconds 和 after_23 是前台估算秒数。缺失未知，未结束日不比较，不推断睡眠、动机或完成。')


if __name__ == '__main__':
    os.umask(0o077)
    incoming = Path(sys.argv[1])
    if incoming.stat().st_size > 32768:
        raise ValueError('Oversized batch')
    raw = incoming.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sys.argv[2]:
        raise ValueError('Transfer mismatch')
    count = ingest('data/personal.sqlite3', json.loads(raw))
    print('SCREEN_OK', count, sys.argv[2])
