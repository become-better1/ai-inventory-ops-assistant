from contextlib import closing
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import guidance
from database import connect
from service import Assistant


class AdaptiveChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.api = Assistant(self.root/'fixture.sqlite3')
        self.memory = dict(request_key='a', authorized=True, kind='preference', scope='学习',
                           source='user', content='喜欢安静', tags=['环境'])
        self.query = dict(purpose='学习', domains=['memory'], authorized_domains=['memory'])

    def test_modules(self):
        api = self.api
        self.assertFalse(api.list_guidance()['invalid'])
        entries = api.get_guidance(names=['growth','maslow'])['modules']
        self.assertEqual([e['name'] for e in entries], ['maslow','fogg','growth'])
        known = {'growth':entries[-1]['revision']}
        page = api.get_guidance(names=['growth'], offset=2, known=known)
        self.assertTrue(page['modules'][0]['reuse_full'])
        self.assertNotIn('## 案例', api.get_guidance(names=['growth'], detail='method')['modules'][-1]['body'])
        with self.assertRaises(ValueError):
            api.get_guidance(names=['../service'])

    def test_invalid_dependency_rolls_back(self):
        root = shutil.copytree(guidance.ROOT, self.root/'modules')
        path = root/'memory.md'
        path.write_text(path.read_text().replace('"dependencies": []','"dependencies": ["memory"]'))
        with patch.object(guidance,'ROOT',root):
            self.assertIn('memory', self.api.list_guidance()['invalid'])
            self.assertTrue(self.api.get_guidance(names=['purchase'])['modules'])
            with self.assertRaises(ValueError):
                self.api.save_memory(**self.memory)
            self.assertFalse(self.api.get_personal_context(**self.query)['items'])
        result = self.api.save_memory(**self.memory)
        self.assertEqual(result,self.api.save_memory(**self.memory))
        with closing(connect(self.api.path)) as c:
            audit = c.execute('SELECT payload FROM guidance_usage WHERE operation_id=?',
                              (result['operation_id'],)).fetchone()
            self.assertEqual(set(json.loads(audit[0])), {'core','memory'})

    def test_privacy_and_corrections(self):
        api = self.api
        with self.assertRaises(ValueError):
            api.save_memory(**self.memory,sensitive=True)
        with self.assertRaises(ValueError):
            api.save_memory(**dict(self.memory,source='inference'),confirmed=True,status='confirmed')
        result = api.save_memory(**self.memory,sensitive=True,confirmed=True,status='confirmed')
        self.assertFalse(api.get_personal_context(**self.query)['items'])
        with patch.dict('os.environ',ASSISTANT_CONTEXT_DOMAINS='growth'), self.assertRaises(ValueError):
            api.get_personal_context(**self.query)
        with self.assertRaises(ValueError):
            api.get_personal_context(**dict(self.query,authorized_domains=[]))
        query = dict(self.query,sensitive_confirmed=True,tag='环境')
        self.assertEqual(len(api.get_personal_context(**query)['items']),1)
        correction = dict(self.memory, request_key='b',version=1, memory_id=result['memory_id'],
                          sensitive=True,confirmed=True,status='rejected')
        edited = api.save_memory(**correction)
        with self.assertRaises(ValueError):
            api.save_memory(**dict(correction,request_key='c'))
        self.assertFalse(api.get_personal_context(**query)['items'])
        api.undo('undo',edited['operation_id'])
        self.assertEqual(api.get_personal_context(**query)['items'][0]['version'],3)

    def test_feedback(self):
        def note(key, signal, **kwargs):
            return self.api.record_reflection(request_key=key, topic='阅读', signal=signal,
                observed='两分钟',expected='五分钟',authorized=True,**kwargs)
        self.assertEqual([note(str(i),'ineffective')['level'] for i in range(3)],['P1','P2','P0'])
        with self.assertRaises(ValueError):
            note('a','decline')
        note('a','decline',confirmed=True)
        self.assertEqual(note('b','negative')['level'],'P0')
        note('c','resume',confirmed=True)
        self.assertTrue(note('d','missing_capability',target='system',suggestion='增加记录')['draft'])
        rows = self.api.get_personal_context(purpose='复盘',domains=['reflection'],
            authorized_domains=['reflection'],topic='阅读',limit=2)
        self.assertTrue(rows['has_more'])
        self.assertEqual(len(rows['items']),2)
