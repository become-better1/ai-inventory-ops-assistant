"""Single-user MCP. Consent is attested by the trusted host, never by stored text."""
from contextlib import closing
import json
import os
import re
from typing import Literal
from pydantic import Field

import guidance
from life_associations import Association, evidence_state
from life_intervention import Gap, Intervention, check_prompt, merge_gap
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
    case_topic: Text | None = Field(default=None, description='匹配个人案例主题，可传地点或多个关键词，仅返回相关片段，不可用于全量更新')
    status: Status | None = None
    updated_since: Day | None = None
    topic: Text | None = None


class Write(Strict):
    request_key: Text
    authorized: bool
    confirmed: bool = False
    evidence: list[Text] = Field(default_factory=list, max_length=16)


class CaseSearch(Page):
    purpose: Text
    keywords: Text | None = Field(default=None, max_length=160, description='查看我的案例或列主题时省略，不猜词。仅检索指定经历时填具体关键词，空格分隔。')
    authorized: bool = Field(description='仅在当前用户已允许参考个人案例时为 true')


class CaseFragment(Strict):
    topics: list[Text] = Field(min_length=1, max_length=8)
    observation: Text = Field(description='用户叙述的具体经历，不补写原因')
    user_view: Text | None = Field(default=None, description='仅用户表达过的观点，未表达则留空')
    ai_view: Text | None = Field(default=None, description='AI 的参考解释或建议，不代表用户观点或已验证事实')


class Memory(Write):
    case_fragments: list[CaseFragment] | None = Field(default=None, min_length=1, max_length=16)
    association: Association | None = None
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
    gap: Gap | None = None
    intervention: Intervention | None = None
    today: Day | None = None
    topic: Text
    signal: Literal['negative', 'ineffective', 'conflict', 'low_effect', 'periodic',
                    'missing_data', 'missing_capability', 'decline', 'resume', 'improved']
    expected: Text
    observed: Text
    hypothesis: Text | None = None
    suggestion: Text | None = None
    target: Literal['action', 'memory', 'rule', 'guidance', 'system'] = 'action'


MODELS = dict(search_cases=CaseSearch, list_guidance=Index, get_guidance=Load, get_personal_context=Context,
              save_memory=Memory, record_reflection=Reflection)
DESCRIPTIONS = {
    'search_cases': ('仅在已有记忆读取授权下无关键词时分页列出主题，有关键词时每页检索最多三条有效、非敏感的经历。只读，拒绝参考时不调用。', True),
    'list_guidance': ('按领域发现指导模块与版本，invalid 表示不可用。', True),
    'get_guidance': ('按依赖加载指导。known 只传当前上下文已有的完整正文哈希，分页读到 has_more=false。', True),
    'get_personal_context': ('按目的读取获准领域。授权来自用户，禁止自行扩大。敏感内容另需确认。topic 查同主题反馈。', True),
    'save_memory': ('保存授权的长期摘要或按 ID/version 全量修正。假设待验证，个人指令和敏感内容需明确确认。', False),
    'record_reflection': ('保存已授权的非敏感反馈摘要。主动提醒用 periodic 与 intervention 先登记去重，只有首次成功才提示。缺口草案需 gap、证据和确认。拒绝或恢复提醒须明确确认。草案不执行。', False),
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


def matching_fragments(fragments, search):
    # Match only topics and observations. An AI interpretation is not evidence.
    terms = [w for w in re.split(r'[\s,，、;；|/]+', search.casefold()) if len(w) >= 2]
    for part in fragments:
        topics = [t.casefold() for t in part['topics']]
        fields = topics + [part['observation'].casefold()]
        if search.strip().casefold() in topics or any(
            word in field for word in terms for field in fields
        ) or any(len(t) >= 2 and t in search.casefold() for t in topics):
            yield part


def context_rows(c, req, *, refs=(), entry=False):
    queries, args = [], []
    # Keep explicit full-record and tag lookups literal. Match before pagination.
    search = req.case_topic or (req.query if not entry and not req.tag else None)
    if search and 'memory' in req.domains:
        def case_hit(payload):
            parts = json.loads(payload).get('case_fragments', []) if payload else []
            return int(any(matching_fragments(parts, search)))
        c.create_function('case_hit', 1, case_hit, deterministic=True)
    for domain in dict.fromkeys(req.domains):
        if (req.tag or req.status or req.case_topic) and domain != 'memory':
            continue
        if req.topic and domain != 'reflection':
            continue
        table, category, columns, condition = SOURCES[domain]
        if entry and domain == 'practice':
            columns += ',payload'
        fields = ','.join(f"'{col}',{col}" for col in columns.split(','))
        sql = (f"SELECT '{domain}' domain,'{category}' category,id,version,created_at,updated_at,"
               f"json_object({fields}) AS details FROM {table} WHERE is_void=0 AND {condition}")
        if refs:
            ids = [r.split(':',1)[1] for r in refs if r.startswith(domain+':')]
            if not ids:
                continue
            sql += " AND id IN (" + ",".join("?" for _ in ids) + ")"
            args.extend(ids)
        if entry and domain == 'behavior':
            sql += """ AND (flow_id IS NULL OR flow_id IN
                       (SELECT id FROM routine_flows WHERE is_void=0 AND is_active=1))
                       AND (stage_id IS NULL OR stage_id IN
                       (SELECT id FROM routine_stages WHERE is_void=0 AND is_active=1))"""
        if domain == 'memory':
            if os.getenv('LIFE_ASSOCIATIONS','1') == '0':
                sql += " AND json_type(payload,'$.association') IS NULL"
            elif entry or not req.status:
                sql += """ AND coalesce(json_extract(payload,'$.association.attitude'),'')!='denied'
                           AND coalesce(json_extract(payload,'$.association.expired'),0)=0"""
            if not req.sensitive_confirmed:
                sql += ' AND sensitive=0'
            if req.status:
                sql += ' AND status=?'
                args.append(req.status)
            else:
                sql += " AND status IN ('confirmed','pending')"
            if req.case_topic:
                sql += " AND kind='experience' AND status='confirmed' AND case_hit(payload)=1"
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
        if search and 'memory' in req.domains:
            sql += """ AND CASE WHEN domain='memory' AND
                      json_type(json_extract(details,'$.payload'),'$.case_fragments')='array'
                      THEN json_extract(details,'$.status')='confirmed' AND case_hit(json_extract(details,'$.payload'))=1
                      ELSE instr(lower(details),lower(?))>0 END"""
        else:
            sql += ' AND instr(lower(details),lower(?))>0'
        args.append(req.query)
    sql += ' ORDER BY updated_at DESC,domain,id LIMIT ? OFFSET ?'
    rows = []
    for row in c.execute(sql, (*args, req.limit+1, req.offset)):
        item = dict(row)
        details = json.loads(item.pop('details'))
        if 'payload' in details:
            details.update(json.loads(details.pop('payload')))
        if entry and item['domain'] == 'practice':
            details = {k:details[k] for k in ('goal_id','day','level','effect','disputed') if k in details}
        if item['domain'] == 'memory':
            if search and details.get('case_fragments'):
                parts = list(matching_fragments(details['case_fragments'], search))
                if parts or req.case_topic:
                    details = dict(partial_case=True, kind=details['kind'], status=details['status'],
                                   case_fragments=parts)
            if 'association' in details:
                details['evidence_state'] = evidence_state(Association(**details['association']))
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

    @staticmethod
    def _check_domains(req):
        ceiling = os.getenv('ASSISTANT_CONTEXT_DOMAINS')
        granted = set(req.authorized_domains)
        if ceiling is not None:
            granted.intersection_update(d.strip() for d in ceiling.split(','))
        if not set(req.domains) <= granted:
            raise ValueError('Missing domain authorization')

    def search_cases(self, **kwargs):
        req = CaseSearch(**kwargs)
        if not req.authorized:
            raise ValueError('Missing case authorization')
        if req.keywords is None:
            self._check_domains(Context(purpose=req.purpose, domains=['memory'],
                                                       authorized_domains=['memory']))
            with closing(connect(self.path)) as c:
                rows = c.execute("""
                    SELECT DISTINCT trim(t.value) AS topic
                    FROM memories AS m, json_each(m.payload, '$.case_fragments') AS f,
                         json_each(f.value, '$.topics') AS t
                    WHERE m.is_void=0 AND m.sensitive=0 AND m.status='confirmed'
                      AND m.kind='experience' AND trim(t.value)!=''
                      AND EXISTS (SELECT 1 FROM json_each(m.payload, '$.tags') WHERE value='personal-case')
                    ORDER BY topic LIMIT ? OFFSET ?
                """, (req.limit + 1, req.offset)).fetchall()
            return dict(topics=[r[0] for r in rows[:req.limit]], has_more=len(rows)>req.limit)
        result = self.get_personal_context(
            purpose=req.purpose, domains=['memory'], authorized_domains=['memory'],
            case_topic=req.keywords, limit=min(req.limit, 3), offset=req.offset)
        return dict(matches=[dict(id=row['id'], fragments=row['details']['case_fragments'])
                             for row in result['items']], has_more=result['has_more'])

    def get_personal_context(self, **kwargs):
        req = Context(**kwargs)
        if req.case_topic and (req.query or req.topic or req.status not in (None, 'confirmed')):
            raise ValueError('主题片段查询不能混用全文、反思或非有效状态筛选')
        self._check_domains(req)
        if req.tag == "health-daily":
            import health_daily
            return health_daily.read(self.path, req)
        if req.tag == "screen-time":
            import screen_time
            return screen_time.read(self.path, req)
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

        if req.case_fragments or 'personal-case' in req.tags:
            if (not req.case_fragments or req.kind != 'experience' or req.source != 'user'
                    or not req.confirmed or req.status == 'pending' or req.association):
                raise ValueError('个人案例需要已授权的用户经历和独立片段，不能附加推断关联')
            if 'personal-case' not in req.tags:
                if len(req.tags) >= 16:
                    raise ValueError('请为案例标记预留一个标签')
                req.tags.append('personal-case')

        def save(w):
            key = req.memory_id
            payload = req.model_dump(include={'content','source','scope','tags','evidence','related_ids'})
            if req.case_fragments:
                payload['case_fragments'] = [part.model_dump(exclude_none=True) for part in req.case_fragments]
            if req.association:
                if req.association.attitude != 'neutral' and not req.confirmed:
                    raise ValueError('Confirm user attitude')
                payload['association'] = req.association.model_dump()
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
                prior = json.loads(old['payload'])
                if 'case_fragments' in prior and not req.case_fragments:
                    raise ValueError('更新案例需提供完整案例及所有保留片段')
                if 'association' in prior and not req.association:
                    raise ValueError('Include association when correcting this record')
                w.update('memories', key, values)
            else:
                key = w.insert('memories', values)
            return dict(memory_id=key, version=w.get('memories', key)['version'], status=req.status)
        # Keep the original idempotency payload for ordinary memories.
        omit = {key for key in ('association', 'case_fragments') if getattr(req, key) is None}
        return self._write(req.request_key, 'save_memory', req.model_dump(exclude=omit), save)

    def record_reflection(self, **kwargs):
        req = Reflection(**kwargs)
        topic = req.topic.strip()
        if not req.authorized or (req.signal in ('decline','resume') and not req.confirmed):
            raise ValueError('Authorization or reminder confirmation missing')

        if req.gap and req.gap.proposal_authorized and not req.confirmed:
            raise ValueError('Confirm proposal authorization')
        if req.gap and (req.signal not in ('missing_data','missing_capability')
                        or req.gap.topic.strip() != topic or req.intervention):
            raise ValueError('Gap needs matching topic and signal')
        if req.intervention and (req.signal != 'periodic' or req.intervention.mode != 'proactive'
                                 or req.intervention.topic.strip() != topic):
            raise ValueError('Use periodic for a matching proactive reminder')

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
            if req.intervention:
                decision = check_prompt(w.c, req.intervention, req.today)
                if decision != 'P2':
                    raise ValueError('Reminder unavailable or already handled')
                data.update(intervention_level=decision, event_key=req.intervention.event_key.strip(),
                            kind=req.intervention.kind.strip())
            key = None
            if req.gap:
                key = merge_gap(w, req, data, muted)
            elif level == 'P3':
                data['draft'] = dict(why=req.observed, change=req.suggestion, acceptance=req.expected)
            key = key or w.insert('reflections', dict(topic=topic, signal=req.signal, payload=dump(data)))
            result = dict(reflection_id=key, level=level, muted=bool(muted), draft=data.get('draft'))
            if req.gap and (muted or not req.gap.proposal_authorized or os.getenv('LIFE_PROACTIVE','1')=='0'):
                result['draft'] = None
            if req.intervention:
                result['intervention_level'] = decision
            return result
        return self._write(req.request_key, 'record_reflection', req.model_dump(exclude={k for k in ('gap','intervention','today') if getattr(req,k) is None}), save)
