"""Run from the Mac, alongside apple-health-mcp/health_reader.py. Preview by default."""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import uuid

HOME = Path.home()
STATE = HOME / 'Library/Application Support/LifeHealthSync'
ZONE = dt.timezone(dt.timedelta(hours=8))
TARGET = '/home/admin/personal-assistant'
METRICS = {'sleep_analysis':'sleep_minutes','step_count':'steps','walking_running_distance':'distance_m'}
OPENSSL = next((p for p in ('/opt/homebrew/bin/openssl','/usr/local/bin/openssl') if Path(p).is_file()),'openssl')


def instant(raw):
    if not isinstance(raw,str):
        raise ValueError('Missing timestamp')
    text = raw.strip().replace('Z','+00:00')
    for fmt in ('%Y-%m-%d %H:%M:%S %z','%Y-%m-%d %H:%M:%S.%f %z','%Y-%m-%d'):
        try:
            value = dt.datetime.strptime(text,fmt)
            break
        except ValueError:
            continue
    else:
        value = dt.datetime.fromisoformat(text)
    return value.astimezone(ZONE) if value.tzinfo else value.replace(tzinfo=ZONE)


def measurement(name, units, point):
    if name == 'sleep_analysis':
        start,end = instant(point.get('sleepStart')),instant(point.get('sleepEnd'))
        if not start < end <= start+dt.timedelta(days=1):
            raise ValueError('Invalid sleep interval')
        day = end.date()
        raw = point.get('totalSleep')
        if raw is None:
            raw = point.get('asleep')
        factor = {'hr':60,'h':60,'min':1}.get(units)
    else:
        stamp = instant(point.get('date'))
        if stamp.time()!=dt.time() or point.get('endDate'):
            raise ValueError('Expected daily activity aggregates')
        day,raw = stamp.date(),point.get('qty')
        factor = ({'count':1} if name=='step_count' else {'km':1000,'m':1}).get(units)
    if factor is None or type(raw) not in (float,int) or not math.isfinite(raw) or raw<0:
        raise ValueError('Invalid metric or unit')
    if name=='sleep_analysis' and (raw<=0 or raw*factor > (end-start).total_seconds()/60+1):
        raise ValueError('Sleep duration outside interval')
    if name=='step_count' and int(raw)!=raw:
        raise ValueError('Expected integral step count')
    return day, round(raw*factor)


def collect(files, start, today):
    # Accept only daily aggregates, never sum competing sources or overlapping exports.
    rows = {}
    for filename in files:
        obj = json.loads(filename.read_bytes())
        metrics = obj.get('data',obj).get('metrics',[])
        for metric in metrics:
            name = metric.get('name')
            if name not in METRICS:
                continue
            for point in metric['data']:
                day,value = measurement(name,metric['units'],point)
                if day < start or day > today:
                    continue
                key=METRICS[name]
                row=rows.setdefault(day,dict(day=str(day),sleep_minutes=None,steps=None,distance_m=None))
                if row[key] is not None and row[key]!=value:
                    raise ValueError('Conflicting daily totals; reconcile exports locally')
                row[key]=value
    if not rows:
        raise ValueError('No recent daily summaries; verify iCloud export')
    return [rows[k] for k in sorted(rows)]


def encrypt(rows, cert):
    raw = json.dumps(rows,sort_keys=True).encode()
    return subprocess.run([OPENSSL,'cms','-encrypt','-binary','-aes-256-gcm','-outform','DER',str(cert)],
                          input=raw,capture_output=True,timeout=15,check=True).stdout


def send(rows):
    target_id=(HOME/'.config/deploy-life-assistant/instance-id').read_text().strip()
    if not re.fullmatch('[0-9a-f]{32}',target_id):
        raise ValueError('Invalid target')
    opts=['--profile','life','--product','swas','-i',target_id,'-r','ap-southeast-1','--user-name','admin']
    def call(mode,*args):
        cmd=[str(HOME/'.local/bin/workbench'),mode]
        cmd+=list(args)+opts if mode=='upload' else opts+['--timeout','60','-c',args[0]]
        result=subprocess.run(cmd,capture_output=True,timeout=120)
        if result.returncode:
            raise RuntimeError('Workbench '+mode+' failed; verify session')
        return result.stdout.decode(errors='replace')
    with tempfile.TemporaryDirectory() as folder:
        file=Path(folder)/('health-'+uuid.uuid4().hex+'.der')
        raw=encrypt(rows,STATE/'recipient.pem')
        file.write_bytes(raw)
        digest=hashlib.sha256(raw).hexdigest()
        dest=TARGET+'/data/health-inbox/'
        if 'READY' not in call('exec',f'cd {TARGET} && test -f health_daily.py && test -d {dest} && echo READY'):
            raise RuntimeError('Receiver unavailable')
        try:
            call('upload',str(file),dest)
            result=call('exec',f'cd {TARGET} && .venv/bin/python -B health_daily.py {dest}{file.name} {digest}')
            match=re.search(r'HEALTH_OK (\d+) '+digest,result)
            if not match:
                raise RuntimeError('No verified receipt; checkpoint unchanged')
            return int(match[1])
        finally:
            call('exec',f'rm -f -- {dest}{file.name}')


def sync(files, today, upload=False, force=False):
    checkpoint=STATE/'checkpoint.json'
    state=json.loads(checkpoint.read_bytes()) if checkpoint.exists() else {}
    first=dt.date.fromisoformat(state.get('first',str(today-dt.timedelta(days=1))))
    last=dt.date.fromisoformat(state.get('last',str(first)))
    start=max(first,today-dt.timedelta(days=30),min(last,today-dt.timedelta(days=7)))
    rows=collect(files,start,today)
    if dt.date.fromisoformat(rows[-1]['day']) < today-dt.timedelta(days=1):
        raise ValueError('Export stale; check Health Auto Export')
    hashes=state.get('hashes',{})
    delta=[]
    for row in rows:
        digest=hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()
        if force or hashes.get(row['day'])!=digest:
            delta.append(row)
        hashes[row['day']]=digest
    print('days',len(rows),'delta',len(delta))
    if upload:
        count=send(delta) if delta else 0
        tmp=STATE/'checkpoint.tmp'
        tmp.write_text(json.dumps(dict(first=str(first),last=str(today),hashes=hashes)))
        tmp.replace(checkpoint)
        print('accepted changes',count)


if __name__ == '__main__':
    import health_reader
    parser=argparse.ArgumentParser()
    parser.add_argument('--send',action='store_true')
    parser.add_argument('--force',action='store_true')
    args=parser.parse_args()
    os.umask(0o077)
    STATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (STATE/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        _,files,pending,errors=health_reader._discover_files()
        if errors or pending or not files:
            raise RuntimeError('Incomplete local exports; not syncing')
        sync(files,dt.datetime.now(ZONE).date(),args.send,args.force)
