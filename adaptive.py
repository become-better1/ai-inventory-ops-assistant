"""Single-user MCP. Consent is attested by the trusted host, never by stored text."""
from contextlib import closing
import json
import os
from typing import Literal
from pydantic import Field

import guidance
from database import connect, now
from growth_protocol import Strict, Text, Version, Day
from transactions import dump


class Page(Strict):
    limit: int = Field(default=10, ge=1, le=50)
    offset: int = Field(default=0, ge=0)


class Index(Page):
    domain: Text | None = None


class Load(Page):
    names: list[Text] = Field(min_length=1, max_length=20)
    detail: Literal['summary', 'method', 'full'] = 'full'
    known: dict[str, Text] = Field(default_factory=dict)


Domain = Literal['memory', 'inventory', 'purchases', 'rules', 'behavior',
                 'growth', 'practice', 'review', 'reflection']
Status = Literal['pending', 'confirmed', 'expired', 'rejected']


class Context(Page):
    purpose: Text
    domains: list[Domain] = Field(min_length=1)
    authorized_domains: list[Domain]
    sensitive_confirmed: bool = False
    query: Text | None = None
    tag: Text | None = None
    status: Status | None = None
    updated_since: Day | None = None
    topic: Text | None = None


class Write(Strict):
    request_key: Text
    authorized: bool
    confirmed: bool = False
    evidence: list[Text] = Field(default_factory=list, max_length=16)


class Memory(Write):
    memory_id: Text | None = None
    version: Version | None = None
    kind: Literal['fact', 'preference', 'value', 'context', 'need', 'strength',
                  'barrier', 'experience', 'hypothesis', 'instruction']
    content: Text
    source: Literal['user', 'observation', 'inference']
    status: Status = 'pending'
    scope: Text
    tags: list[Text] = Field(default_factory=list, max_length=16)
    sensitive: bool = False
    related_ids: list[Text] = Field(default_factory=list, max_length=16)


class Reflection(Write):
    topic: Text
    signal: Literal['negative', 'ineffective', 'conflict', 'low_effect', 'periodic',
                    'missing_data', 'missing_capability', 'decline', 'resume', 'improved']
    expected: Text
    observed: Text
    hypothesis: Text | None = None
    suggestion: Text | None = None
    target: Literal['action', 'memory', 'rule', 'guidance', 'system'] = 'action'


MODELS = dict(list_guidance=Index, get_guidance=Load, get_personal_context=Context,
              save_memory=Memory, record_reflection=Reflection)
DESCRIPTIONS = {
    'list_guidance': ('按领域发现指导模块与版本，invalid 表示不可用。', True),
    'get_guidance': ('按依赖加载指导。known 只传当前上下文已有的完整正文哈希，分页读到 has_more=false。', True),
    'get_personal_context': ('按目的读取获准领域。授权来自用户，禁止自行扩大。敏感内容另需确认。topic 查同主题反馈。', True),
    'save_memory': ('保存授权的长期摘要或按 ID/version 全量修正。假设待验证，个人指令和敏感内容需明确确认。', False),
    'record_reflection': ('保存已授权的非敏感反馈摘要。拒绝或恢复提醒须明确确认。草案不执行。', False),
}

# Fixed projections avoid disclosing unrelated free text or full business payloads.
SOURCES = {
    'inventory': ('items', 'fact', 'name,quantity,unit,usage_status', "ownership_status='held'"),
    'purchases': ('purchase_records', 'fact', 'product_name,quantity,unit', '1'),
    'rules': ('consumption_rules', 'rule', 'content,scope_json', 'is_active=1'),
    'behavior': ('behavior_rules', 'plan', 'content,behavior,stage_id', 'is_active=1'),
    'growth': ('growth_goals', 'plan', 'direction,state,day', "state!='ended'"),
    'practice': ('growth_days', 'observation', 'goal_id,day', '1'),
    'review': ('growth_reviews', 'assessment', 'goal_id,day,start_day,end_day', '1'),
    'memory': ('memories', 'memory', 'kind,status,payload', '1'),
    'reflection': ('reflections', 'feedback', 'topic,signal,payload', '1'),
}


def context_rows(c, req):
    queries, args = [], []
    for domain in dict.fromkeys(req.domains):
        if (req.tag or req.status) and domain != 'memory':
            continue
        if req.topic and domain != 'reflection':
            continue
        table, category, columns, condition = SOURCES[domain]
        fields = ','.join(f"'{col}',{col}" for col in columns.split(','))
        sql = (f"SELECT '{domain}' domain,'{category}' category,id,version,created_at,updated_at,"
               f"json_object({fields}) AS details FROM {table} WHERE is_void=0 AND {condition}")
        if domain == 'memory':
            if not req.sensitive_confirmed:
                sql += ' AND sensitive=0'
            if req.status:
                sql += ' AND status=?'
                args.append(req.status)
            else:
                sql += " AND status IN ('confirmed','pending')"
            if req.tag:
                sql += " AND EXISTS (SELECT 1 FROM json_each(payload,'$.tags') WHERE value=?)"
                args.append(req.tag)
        if req.topic:
            sql += ' AND topic=?'
            args.append(req.topic.strip())
        queries.append(sql)
    if not queries:
        return []
    sql = 'SELECT * FROM (' + ' UNION ALL '.join(queries) + ') WHERE updated_at>=?'
    args.append(req.updated_since or '')
    if req.query:
        sql += ' AND instr(lower(details),lower(?))>0'
        args.append(req.query)
    sql += ' ORDER BY updated_at DESC,domain,id LIMIT ? OFFSET ?'
    rows = []
    for row in c.execute(sql, (*args, req.limit+1, req.offset)):
        item = dict(row)
        details = json.loads(item.pop('details'))
        if 'payload' in details:
            details.update(json.loads(details.pop('payload')))
        if item['domain'] == 'memory':
            item['category'] = details['kind'] if details['status'] == 'confirmed' else details['status']
        rows.append(dict(item, details=details))
    return rows


class AdaptiveOperations:
    def list_guidance(self, **kwargs):
        req = Index(**kwargs)
        modules, invalid = guidance.catalog()
        entries = [{k: v for k, v in m.items() if k != 'body'} for m in modules.values()
                   if not req.domain or m['domain'] == req.domain]
        end = req.offset + req.limit
        return dict(modules=entries[req.offset:end], has_more=len(entries)>end, invalid=invalid)

    def get_guidance(self, **kwargs):
        return guidance.resolve(**Load(**kwargs).model_dump())

    def get_personal_context(self, **kwargs):
        req = Context(**kwargs)
        ceiling = os.getenv('ASSISTANT_CONTEXT_DOMAINS')
        granted = set(req.authorized_domains)
        if ceiling is not None:
            granted.intersection_update(d.strip() for d in ceiling.split(','))
        if not set(req.domains) <= granted:
            raise ValueError('Missing domain authorization')
        with closing(connect(self.path)) as c:
            rows = context_rows(c, req)
        return dict(items=rows[:req.limit], has_more=len(rows)>req.limit)

    def save_memory(self, **kwargs):
        req = Memory(**kwargs)
        if not req.authorized or (req.memory_id is None) != (req.version is None):
            raise ValueError('Authorization and matching ID/version required')
        if (req.sensitive or req.kind == 'instruction' or req.status == 'confirmed') and not req.confirmed:
            raise ValueError('Explicit confirmation required')
        if req.status == 'confirmed' and (req.source == 'inference' or req.kind == 'hypothesis'):
            raise ValueError('Record user verification separately from inference')

        def save(w):
            key = req.memory_id
            payload = req.model_dump(include={'content','source','scope','tags','evidence','related_ids'})
            payload['verified_at'] = now() if req.status == 'confirmed' else None
            values = dict(kind=req.kind, status=req.status, sensitive=int(req.sensitive), payload=dump(payload))
            if key:
                old = w.get('memories', key)
                if old['is_void'] or old['version'] != req.version:
                    raise ValueError('Stale memory')
                if old['sensitive'] and not req.sensitive:
                    raise ValueError('Cannot downgrade sensitivity')
                if not req.confirmed:
                    raise ValueError('Confirm correction')
                w.update('memories', key, values)
            else:
                key = w.insert('memories', values)
            return dict(memory_id=key, version=w.get('memories', key)['version'], status=req.status)
        return self._write(req.request_key, 'save_memory', req.model_dump(), save)

    def record_reflection(self, **kwargs):
        req = Reflection(**kwargs)
        topic = req.topic.strip()
        if not req.authorized or (req.signal in ('decline','resume') and not req.confirmed):
            raise ValueError('Authorization or reminder confirmation missing')

        def save(w):
            prior = w.c.execute("""SELECT signal FROM reflections WHERE topic=? AND is_void=0
                                  ORDER BY created_at DESC,rowid DESC""", (topic,))
            muted, repeated = None, 0
            counting = True
            for row in prior:
                signal = row['signal']
                if signal in ('decline','resume') and muted is None:
                    muted = signal == 'decline'
                if signal != req.signal:
                    counting = False
                if counting:
                    repeated += 1
                if muted is not None and not counting:
                    break
            if req.signal in ('decline','resume'):
                muted = req.signal == 'decline'
            level = 'P1'
            if muted or req.signal in ('decline', 'resume', 'improved') or repeated >= 2:
                level = 'P0'
            elif req.target in ('system','guidance') and req.suggestion:
                level = 'P3'
            elif repeated or req.signal in ('conflict','low_effect','negative'):
                level = 'P2'
            data = req.model_dump(include={'expected','observed','hypothesis','suggestion','target','evidence'})
            data.update(level=level, muted=bool(muted))
            if level == 'P3':
                data['draft'] = dict(why=req.observed, change=req.suggestion, acceptance=req.expected)
            key = w.insert('reflections', dict(topic=topic, signal=req.signal, payload=dump(data)))
            return dict(reflection_id=key, level=level, muted=bool(muted), draft=data.get('draft'))
        return self._write(req.request_key, 'record_reflection', req.model_dump(), save)
