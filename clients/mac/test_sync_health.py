import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sync_health as h


class ExportTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.day=dt.date(2025,2,2)
        self.sleep=dict(sleepStart='2025-02-01 22:00:00 +0800',sleepEnd='2025-02-02 06:00:00 +0800',
                        totalSleep=7.5,source='excluded',date='2025-02-01')

    def write(self,name,steps):
        f=self.root/name
        f.write_text(json.dumps(dict(data=dict(metrics=[
            dict(name='sleep_analysis',units='hr',data=[self.sleep]),
            dict(name='step_count',units='count',data=[dict(date=str(self.day),qty=steps)]),
            dict(name='walking_running_distance',units='km',data=[dict(date=str(self.day),qty=1.2)]),
            dict(name='heart_rate',units='count/min',data=[dict(qty=77)])]))))
        return f

    def test_wake_day_and_allowlist(self):
        a,b=self.write('a',3500),self.write('b',3500)
        self.assertEqual(h.collect([a,b],self.day,self.day),
                         [dict(day=str(self.day),sleep_minutes=450,steps=3500,distance_m=1200)])

    def test_conflicting_export(self):
        with self.assertRaises(ValueError):
            h.collect([self.write('a',1),self.write('b',2)],self.day,self.day)

    def test_invalid_units_interval(self):
        for unit,duration in [('hr',10),('x',1),('min',-1)]:
            with self.assertRaises(ValueError):
                h.measurement('sleep_analysis',unit,dict(self.sleep,totalSleep=duration))

    def test_missing_and_zero(self):
        f=self.write('a',0)
        data=json.loads(f.read_text())
        data['data']['metrics']=data['data']['metrics'][1:2]
        f.write_text(json.dumps(data))
        row,=h.collect([f],self.day,self.day)
        self.assertIsNone(row['sleep_minutes'])
        self.assertEqual(row['steps'],0)
        self.assertIsNone(row['distance_m'])

    def test_checkpoint_and_retry(self):
        with patch.object(h,'STATE',self.root),patch.object(h,'send',side_effect=[RuntimeError,1,1]) as send:
            f=self.write('a',1)
            with self.assertRaises(RuntimeError):
                h.sync([f],self.day,True)
            self.assertFalse((self.root/'checkpoint.json').exists())
            h.sync([f],self.day,True)
            h.sync([f],self.day,True)
            h.sync([self.write('a',2)],self.day,True)
            self.assertEqual(send.call_count,3)
