"""Protocol-level tests with real MCP SDK clients; only temporary databases."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from mcp import Client, StdioServerParameters
from mcp_server import create_server, DESCRIPTIONS, ToolAdapter

class MCPChecks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().set_debug(False)
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'mcp.sqlite3'
        self.client=Client(create_server(self.path),raise_exceptions=True)

    def _callTestMethod(self, method):
        # AnyIO client contexts must enter and exit in the SAME asyncio task.
        async def run():
            async with self.client:
                await method()
        self._callMaybeAsync(run)

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def call(self,tool_name,**request):
        result=await self.client.call_tool(tool_name,{'request':request})
        self.assertFalse(result.is_error)
        self.assertIsNotNone(result.structured_content)
        return result.structured_content

    async def test_case_fragment_roundtrip(self):
        saved = await self.call('save_memory', request_key='case1', kind='experience',
            scope='活动', content='到场换鞋花了时间，我想早到五分钟。', source='user',
            authorized=True, confirmed=True, status='confirmed',
            case_fragments=[dict(topics=['准备'], observation='换鞋花了时间',
                                 user_view='想早到五分钟', ai_view='其他需要换装备的活动也可能适用')])
        self.assertTrue(saved['ok'], saved)
        response = await self.call('get_personal_context', purpose='活动准备', domains=['memory'],
                                   authorized_domains=['memory'], case_topic='准备')
        row, = response['data']['items']
        self.assertEqual(row['id'], saved['data']['memory_id'])
        part, = row['details']['case_fragments']
        self.assertEqual(part['user_view'], '想早到五分钟')
        self.assertIn('可能', part['ai_view'])
        lookup = dict(purpose='准备',keywords='换鞋')
        denied = await self.call('search_cases', authorized=False, **lookup)
        self.assertFalse(denied['ok'])
        found = await self.call('search_cases', authorized=True, **lookup)
        self.assertEqual(found['data']['matches'], [dict(id=row['id'], fragments=[part])])

    async def test_case_topics_only(self):
        lookup = dict(purpose='查看我的案例', authorized=True, limit=1)
        for i, (topics, status, sensitive) in enumerate([
                (['出行','准备'], 'confirmed', False), (['准备'], 'confirmed', False),
                (['隐藏'], 'confirmed', True), (['旧主题'], 'expired', False)]):
            saved = await self.call('save_memory', request_key=f'topic{i}', kind='experience',
                scope='活动', content='案例原文', source='user', authorized=True,
                confirmed=True, status=status, sensitive=sensitive,
                case_fragments=[dict(topics=topics, observation='私人经历')])
            self.assertTrue(saved['ok'], saved)
        for offset, topics, more in [(0,['准备'],True),(1,['出行'],False),(2,[],False)]:
            response = await self.call('search_cases', offset=offset, **lookup)
            self.assertEqual(response['data'], dict(topics=topics, has_more=more))
        denied = await self.call('search_cases', purpose='查看主题', authorized=False)
        self.assertFalse(denied['ok'])

    async def test_screen_summary_scope(self):
        import screen_time as st
        req = dict(purpose='复盘', domains=['memory'], authorized_domains=['memory'],
                   tag='screen-time', sensitive_confirmed=True)
        row = dict(day='2025-05-02',device='iphone',seconds=550,after_23=5,
                   flags=['mismatch'],apple_minutes=15)
        self.assertEqual(st.ingest(self.path,[row]),1)
        self.assertEqual(st.ingest(self.path,[row]),0)
        for bad in [dict(sensitive_confirmed=False),dict(authorized_domains=[]),
                    dict(domains=['growth'],authorized_domains=['growth']),dict(query='text')]:
            result = await self.call('get_personal_context',**{**req,**bad})
            self.assertFalse(result['ok'])
        self.assertEqual((await self.call('get_personal_context',**req))['data']['items'][0]['details'],row)
        self.assertFalse((await self.call('get_personal_context',query='2025-05-03',**req))['data']['items'])
        self.assertFalse((await self.call('get_personal_context',**dict(req,tag='personal-case')))['data']['items'])
        st.ingest(self.path,[dict(row,seconds=570)])
        with self.assertRaises(ValueError):
            st.restore(self.path,row['day'],'iphone',1,1)
        st.restore(self.path,row['day'],'iphone',1,2)
        result = await self.call('get_personal_context',**req)
        self.assertEqual(result['data']['items'][0]['version'],3)
        self.assertEqual(result['data']['items'][0]['details'],row)

    async def test_screen_invalid_batch(self):
        import screen_time as st
        row = dict(day='2025-05-02',device='mac',seconds=120,after_23=10,flags=[],apple_minutes=None)
        st.ingest(self.path,[row])
        for changes in [dict(url='private'),dict(flags=['private']),dict(seconds=0),
                        dict(after_23=500),dict(flags=['missing'],seconds=None,after_23=None)]:
            with self.assertRaises(ValueError):
                st.ingest(self.path,[dict(row,device='iphone'),dict(row,**changes)])
        req = dict(purpose='复盘',domains=['memory'],authorized_domains=['memory'],
                   tag='screen-time',sensitive_confirmed=True)
        result = await self.call('get_personal_context',**req)
        self.assertEqual(len(result['data']['items']),1)

    async def test_health_scope(self):
        import health_daily as h
        req = dict(purpose='授权复盘', domains=['memory'], authorized_domains=['memory'],
                   tag='health-daily', sensitive_confirmed=True)
        row = dict(day='2025-05-01',sleep_minutes=400,steps=0,distance_m=None)
        self.assertEqual(h.ingest(self.path,[row]),1)
        self.assertEqual(h.ingest(self.path,[row]),0)
        for change in (dict(sensitive_confirmed=False),dict(authorized_domains=[]),
                       dict(domains=['growth'],authorized_domains=['growth']),dict(query='sleep')):
            result = await self.call('get_personal_context',**dict(req,**change))
            self.assertFalse(result['ok'])
        for tag in ['screen-time', 'personal-case', None]:
            res = await self.call('get_personal_context',**dict(req,tag=tag))
            self.assertEqual(res['data']['items'],[])
        res = await self.call('get_personal_context',**req,query=row['day'])
        self.assertEqual(res['data']['items'][0]['details'],row)
        self.assertFalse(res['data']['items'][0]['partial_day'])
        self.assertEqual(h.ingest(self.path,[dict(row,distance_m=1)]),1)
        with self.assertRaises(ValueError):
            h.restore(self.path,row['day'],1,1)
        h.restore(self.path,row['day'],1,2)
        self.assertEqual((await self.call('get_personal_context',**req))['data']['items'][0]['version'],3)

    async def test_health_batch_rollback(self):
        import health_daily as h
        row = dict(day='2025-01-01',steps=100,distance_m=75,sleep_minutes=300)
        h.ingest(self.path,[row])
        for bad in [dict(heart_rate=1),dict(route='x'),dict(steps=True),dict(steps=-1),
                    dict(sleep_minutes=1441),dict(distance_m=None),dict(day='2025-02-30')]:
            with self.assertRaises(ValueError):
                h.ingest(self.path,[dict(row,day='2025-01-02'),dict(row,**bad)])
        with self.assertRaises(ValueError):
            h.ingest(self.path,[row,row])
        result = await self.call('get_personal_context',purpose='授权核实',domains=['memory'],
                                 authorized_domains=['memory'],tag='health-daily',sensitive_confirmed=True)
        self.assertEqual([i['details'] for i in result['data']['items']],[row])

    async def buy(self):
        result=await self.call('record_purchase',request_key='buy',name='鼠标',
            quantity=2,total_amount_minor=40000,currency='CNY')
        self.assertTrue(result['ok'])
        return result['data']

    async def test_adaptive_round_trip(self):
        index = await self.call('list_guidance', domain='growth')
        self.assertEqual(len(index['data']['modules']), 2)
        loaded = await self.call('get_guidance', names=['growth', 'review'])
        self.assertEqual(len(loaded['data']['modules']), 5)
        saved = await self.call('save_memory', request_key='mem', authorized=True,
            kind='hypothesis', content='可能晚饭后更容易练习', source='inference', scope='练习')
        self.assertTrue(saved['ok'])
        await self.buy()
        query = dict(purpose='测试', domains=['inventory','memory'], authorized_domains=['inventory','memory'])
        rows = (await self.call('get_personal_context', **query))['data']['items']
        self.assertEqual({r['category'] for r in rows}, {'pending','fact'})
        note = await self.call('record_reflection', request_key='note', authorized=True,
            topic='练习', signal='low_effect', expected='更轻松', observed='实际没有变化')
        self.assertEqual(note['data']['level'], 'P2')

    async def test_growth_round_trip(self):
        from test_growth import D, PLAN
        common = dict(today=D, authorized=True)
        start = await self.call('change_growth_goal', **common, request_key='g', action='start',
                                confirmed=True, reason='练习', direction='沟通', plan=PLAN)
        self.assertTrue(start['ok'], start)
        g = (await self.call('get_growth_goal', today=D))['data']['goal']
        related = dict(common, goal_id=g['id'], expected_version=g['version'])
        prompt = await self.call('record_growth_prompt', **related, request_key='p',
                                 kind='practice', outcome='asked', stage_confirmed=True)
        self.assertTrue(prompt['ok'], prompt)
        daily = await self.call('record_growth_practice', **related, request_key='d', day=D,
                                source='user', summary='表达了观点', observed_at=D, level='minimum_met')
        self.assertTrue(daily['ok'], daily)
        r = await self.call('get_growth_review', today=D, goal_id=g['id'], start=D, end=D)
        self.assertEqual(r['data']['minimum'], 1)
        saved = await self.call('save_growth_review', **related, request_key='r',
                                start=D, end=D, basis=r['data']['basis'], action_result='已表达',
                                effect='未知', overall='未知', hypothesis='需要更多练习',
                                assessment='uncertain', counterevidence='暂无', advice='继续', decision='继续')
        self.assertTrue(saved['ok'], saved)

    async def test_schema_discovery_and_annotations(self):
        tools=(await self.client.list_tools()).tools
        self.assertEqual({t.name for t in tools},set(DESCRIPTIONS))
        for tool in tools:
            self.assertEqual(tool.annotations.read_only_hint,DESCRIPTIONS[tool.name][1])
            self.assertIn('request',tool.input_schema['properties'])
        execute=next(t for t in tools if t.name=='move_items')
        self.assertIn('preview_id',json.dumps(execute.input_schema))
        self.assertNotIn('"plan"',json.dumps(execute.input_schema))

    async def test_purchase_query_return_undo(self):
        b=await self.buy()
        repeated=await self.call('record_purchase',request_key='buy',name='鼠标',
            quantity=2,total_amount_minor=40000,currency='CNY')
        self.assertEqual(repeated['data'],b)
        r=(await self.call('return_item',request_key='return',item_id=b['item_id'],
            quantity=1,expected_version=1,infer_amount=True))['data']
        self.assertEqual((await self.call('spending'))['data']['by_currency']['CNY']['net_minor'],20000)
        await self.call('undo',request_key='undo',operation_id=r['operation_id'])
        inventory=(await self.call('inventory'))['data']
        self.assertEqual(sum(i['quantity'] for i in inventory),2)
        self.assertEqual((await self.call('spending'))['data']['by_currency']['CNY']['net_minor'],40000)

    async def test_domain_errors_and_duplicate_candidates(self):
        await self.call('record_owned',request_key='owned',name='电脑')
        duplicate=await self.call('record_owned',request_key='repeat',name='电脑')
        self.assertFalse(duplicate['ok'])
        self.assertEqual(duplicate['error']['code'],'POSSIBLE_DUPLICATE')
        self.assertEqual(len(duplicate['error']['candidates']),1)
        stale=await self.call('update_item',request_key='stale',item_id='missing',
            expected_version=1,changes={'feedback':'hello'})
        self.assertFalse(stale['ok'])

    async def test_strict_types_and_extra_fields(self):
        for request in (
            dict(request_key='bad',name='鼠标',quantity=True),
            dict(request_key='bad',name='鼠标',quantity='2'),
            dict(request_key='bad',name='鼠标',quantity=1,db='C:/other.sqlite3')):
            result=await self.client.call_tool('record_purchase',{'request':request})
            self.assertTrue(result.is_error)
        self.assertEqual((await self.call('inventory'))['data'],[])

    async def test_changes_cannot_override_key_or_identity(self):
        b=await self.buy()
        result=await self.call('update_item',request_key='edit',item_id=b['item_id'],
            expected_version=1,changes={'request_key':'override'})
        self.assertFalse(result['ok'])
        self.assertEqual((await self.call('inventory'))['data'][0]['version'],1)

    async def test_preview_confirmation_and_saved_scope(self):
        b=await self.buy()
        room=(await self.call('create_room',request_key='room',name='书房'))['data']
        preview=(await self.call('preview_move',item_ids=[b['item_id']],room_id=room['room_id']))['data']
        denied=await self.call('move_items',request_key='move',preview_id=preview['preview_id'])
        self.assertFalse(denied['ok'])
        moved=await self.call('move_items',request_key='move',preview_id=preview['preview_id'],confirmed=True)
        self.assertTrue(moved['ok'])
        retry=await self.call('move_items',request_key='move',preview_id=preview['preview_id'],confirmed=True)
        self.assertEqual(retry,moved)
        items=(await self.call('inventory',room_id=room['room_id']))['data']
        self.assertEqual(len(items),1)
        wrong=await self.call('delete_room',request_key='wrong',preview_id=preview['preview_id'],confirmed=True)
        self.assertFalse(wrong['ok'])

    async def test_stale_preview_and_unknown_token(self):
        b=await self.buy()
        preview=(await self.call('preview_move',item_ids=[b['item_id']],room_id=None))['data']
        await self.call('update_item',request_key='edit',item_id=b['item_id'],
            expected_version=1,changes={'feedback':'new'})
        stale=await self.call('move_items',request_key='move',preview_id=preview['preview_id'],confirmed=True)
        self.assertFalse(stale['ok'])
        unknown=await self.call('move_items',request_key='unknown',preview_id='invented',confirmed=True)
        self.assertFalse(unknown['ok'])

    async def test_rule_crud_via_mcp(self):
        r=(await self.call('create_rule',request_key='rule',content='超过五百元先考虑三天。'))['data']
        await self.call('update_rule',request_key='disable',rule_id=r['rule_id'],
            expected_version=1,changes={'is_active':False})
        self.assertEqual((await self.call('rules',active_only=True))['data'],[])
        deleted=await self.call('delete_rule',request_key='delete',rule_id=r['rule_id'],expected_version=2)
        self.assertTrue(deleted['ok'])
        self.assertEqual((await self.call('rules'))['data'],[])

    async def test_room_rename_and_delete_via_preview(self):
        r=(await self.call('create_room',request_key='room',name='书房'))['data']
        await self.call('rename_room',request_key='rename',room_id=r['room_id'],name='工作室',expected_version=1)
        self.assertEqual((await self.call('rooms'))['data'][0]['name'],'工作室')
        plan=(await self.call('preview_delete_room',room_id=r['room_id']))['data']
        deleted=await self.call('delete_room',request_key='delete',preview_id=plan['preview_id'],confirmed=True)
        self.assertTrue(deleted['ok'])
        self.assertEqual((await self.call('rooms'))['data'],[])

    async def test_quantity_preview_and_return_correction(self):
        b=await self.buy()
        plan=(await self.call('preview_quantity_correction',name='鼠标',target_total=3))['data']
        corrected=await self.call('correct_quantity',request_key='quantity',preview_id=plan['preview_id'])
        self.assertTrue(corrected['ok'])
        self.assertEqual(sum(i['quantity'] for i in (await self.call('inventory'))['data']),3)
        r=(await self.call('return_item',request_key='return',item_id=b['item_id'],
            quantity=1,expected_version=1,infer_amount=True))['data']
        events=(await self.call('return_events',purchase_id=b['purchase_id']))['data']
        edited=await self.call('correct_return_amount',request_key='amount',event_id=r['event_id'],
            expected_version=events[0]['version'],amount_minor=18000)
        self.assertTrue(edited['ok'])
        self.assertEqual((await self.call('spending'))['data']['by_currency']['CNY']['net_minor'],22000)

    async def test_order_conflict_visible(self):
        args=dict(name='鼠标',quantity=1,total_amount_minor=20000,currency='CNY',
            merchant='shop',external_order_id='1',external_line_id='1',source_kind='order_image')
        await self.call('record_purchase',request_key='buy',**args)
        args['quantity']=2
        error=await self.call('record_purchase',request_key='conflict',**args)
        self.assertEqual(error['error']['code'],'ORDER_CONFLICT')

    async def test_purchase_amount_correction_protocol(self):
        p=(await self.call('record_purchase',request_key='umbrella',name='雨伞',quantity=1))['data']
        rows=(await self.call('purchase_records',purchase_id=p['purchase_id']))['data']
        result=await self.call('correct_purchase_amount',request_key='price',purchase_id=p['purchase_id'],
            expected_version=rows[0]['version'],total_amount_minor=2300,currency='CNY')
        self.assertTrue(result['ok'])
        self.assertEqual(sum(i['quantity'] for i in (await self.call('inventory'))['data']),1)
        self.assertEqual((await self.call('spending'))['data']['by_currency']['CNY']['net_minor'],2300)

class ProcessChecks(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio_process(self):
        asyncio.get_running_loop().set_debug(False)
        with tempfile.TemporaryDirectory() as folder:
            params=StdioServerParameters(command=sys.executable,
                args=[str(Path(__file__).with_name('mcp_server.py')),'--db',str(Path(folder)/'stdio.sqlite3')],
                cwd=Path(__file__).parent)
            async with asyncio.timeout(30):
                async with Client(params,mode='legacy') as c:
                    tools=(await c.list_tools()).tools
                    self.assertEqual(len(tools),len(DESCRIPTIONS))
                    result=await c.call_tool('record_owned',{'request':{'request_key':'own','name':'旧电脑'}})
                    self.assertFalse(result.is_error)
                    self.assertTrue(result.structured_content['ok'])
                    inventory=await c.call_tool('inventory',{'request':{}})
                    self.assertEqual(len(inventory.structured_content['data']),1)
                    created=await c.call_tool('create_behavior_rule',{'request':{
                        'request_key':'behavior','rule':{'content':'疲惫时听音乐','kind':'action',
                        'behavior':'听音乐','conditions':{'states':['很累']}}}})
                    self.assertTrue(created.structured_content['ok'])
                    matched=await c.call_tool('behavior_candidates',{'request':{
                        'context':{'states':['很累']}}})
                    self.assertEqual(matched.structured_content['data']['status'],'matched')
                    self.assertEqual(matched.structured_content['data']['matched'][0]['rule_id'],
                                     created.structured_content['data']['rule_id'])
                    from maintenance import snapshot,restore
                    backup=snapshot(Path(folder)/'stdio.sqlite3',Path(folder)/'backups')
                    with self.assertRaises(ValueError):
                        restore(backup['backup'],Path(folder)/'stdio.sqlite3',confirmed=True)

class PreviewExpiryChecks(unittest.TestCase):
    def test_expired_token_and_capacity(self):
        with tempfile.TemporaryDirectory() as folder:
            adapter=ToolAdapter(Path(folder)/'expiry.sqlite3')
            adapter.previews.ttl=0
            token=adapter.previews.put('move_items',{})
            with self.assertRaises(ValueError):
                adapter.previews.get(token,'move_items')
            adapter.previews.capacity=1
            first=adapter.previews.put('move_items',{})
            adapter.previews.put('move_items',{})
            with self.assertRaises(ValueError):
                adapter.previews.get(first,'move_items')

if __name__=='__main__':
    unittest.main(verbosity=2)

