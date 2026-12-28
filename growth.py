"""Continuous growth. Keep facts, model interpretations and decisions separate."""
from collections import Counter
from contextlib import closing
from datetime import date, timedelta
import hashlib
import json

from database import connect
import growth_protocol as protocol
from transactions import dump


def require(condition, message='记录已变化，请重新读取并核对版本'):
    if not condition:
        raise ValueError(message)


def rows(c, table, clause, *args):
    sql = f'SELECT * FROM growth_{table} WHERE is_void=0 AND {clause} ORDER BY rowid'
    return [dict(r, payload=json.loads(r['payload'])) for r in c.execute(sql, args)]


def one(c, table, key):
    matches = rows(c, table, 'id=?', key)
    require(matches, '找不到有效记录')
    return matches[0]


def current(c):
    return next(iter(rows(c, 'goals', "state!='ended'")), None)


def history(c, key):
    return rows(c, 'revisions', 'goal_id=?', key)


def effective(revisions, day):
    return next((r for r in reversed(revisions) if r['day'] <= day), None)


def authorize(req):
    require(req.authorized, '未授权，不能保存记录')


def checked(c, req):
    g = one(c, 'goals', req.goal_id)
    require(g['version'] == req.expected_version)
    return g


def offset(day, days):
    try:
        return (date.fromisoformat(day) + timedelta(days=days)).isoformat()
    except OverflowError:
        raise ValueError('日期超出范围') from None


def transition(w, req):
    c = w.c
    action = req.action
    active = current(c)
    require(not req.conflict, '意愿冲突，保留原方案')
    if not req.confirmed:
        require(action in ('revise', 'switch', 'restore') and req.low_impact
                and req.delegated_basis and req.feedback, '需要用户确认')
    if action in ('start', 'switch', 'revise'):
        require(req.plan, '需要完整方案')
        helpers = req.plan.helpers
        require(len(set(helpers)) == len(helpers) and req.plan.core not in helpers,
                '辅助行为不能重复或等同于核心行为')
    else:
        require(not req.plan, '此操作不应传入新方案')
    if action in ('start', 'switch'):
        require(req.direction, '缺少方向')
    else:
        require(not req.direction, '更换方向请使用 switch')
    if action != 'restore':
        require(not req.restore_id and not req.restore_version, '恢复参数无效')
    if action == 'start' or (action == 'restore' and not active):
        require(not active and not req.goal_id and not req.expected_version,
                '已有目标，请读取当前目标再决定是否切换')
    else:
        require(active and checked(c, req)['id'] == active['id'])
        require(active['state'] == ('paused' if action == 'resume' else 'active')
                or action in ('end', 'switch', 'restore'), '目标状态不允许该操作')
    if req.review_id:
        report = one(c, 'reviews', req.review_id)
        require(active and report['goal_id'] == active['id'])
        current_basis = summarize(c, active['id'], report['start_day'], report['end_day'])
        require(current_basis['basis'] == report['payload']['basis'], '关联复盘已过时')
    meta = req.model_dump(exclude={'request_key', 'plan'}, exclude_none=True)

    def revise(g, state, plan=None):
        revisions = history(c, g['id'])
        require(req.today >= g['day'], '不能倒序修改目标')
        day = req.today
        if action == 'revise' and rows(c, 'days', 'goal_id=? AND day=?', g['id'], day):
            day = offset(day, 1)
        if plan is None:
            # A later transition supersedes a queued revision. Preserve today's
            # standard on pause/end, even when tomorrow's practice was revised.
            source = effective(revisions, req.today)
            plan = source['payload']['plan']
        w.update('growth_goals', g['id'], dict(state=state, day=req.today))
        return append(g['id'], state, plan, day, len(revisions)+1)

    def append(key, state, plan, day, seq):
        rid = w.insert('growth_revisions', dict(goal_id=key, seq=seq, state=state,
                       day=day, payload=dump(dict(plan=plan, decision=meta))))
        return dict(goal=one(c, 'goals', key), revision=one(c, 'revisions', rid))

    if action in ('end', 'switch', 'restore') and active:
        ended = revise(active, 'ended')
        if action == 'end':
            return ended
    if action == 'restore':
        target = one(c, 'goals', req.restore_id)
        require(target['state'] == 'ended' and target['version'] == req.restore_version
                and target['id'] != req.goal_id)
        return revise(target, 'active')
    if action in ('start', 'switch'):
        key = w.insert('growth_goals', dict(state='active', day=req.today,
                       direction=req.direction, payload=dump(meta)))
        return append(key, 'active', req.plan.model_dump(), req.today, 1)
    return revise(active, 'paused' if action == 'pause' else 'active',
                  req.plan.model_dump() if req.plan else None)


class GrowthOperations:
    def _growth_write(self, req, kind, action):
        authorize(req)
        return self._write(req.request_key, kind, req.model_dump(),
                           lambda w: action(w, req))

    def change_growth_goal(self, **kwargs):
        return self._growth_write(protocol.Change(**kwargs), 'change_growth_goal', transition)

    def get_growth_goal(self, **kwargs):
        req = protocol.Lookup(**kwargs)
        with closing(connect(self.path)) as c:
            c.execute('BEGIN')
            g = one(c, 'goals', req.goal_id) if req.goal_id else current(c)
            archived = [dict(id=r['id'], direction=r['direction'], version=r['version'])
                        for r in rows(c, 'goals', "state='ended'")]
            if not g:
                return dict(goal=None, archived=archived)
            revs = history(c, g['id'])
            daily = rows(c, 'days', 'goal_id=? AND day=?', g['id'], req.today)
            return dict(goal=g, archived=archived, revisions=revs,
                        prompts=eligibility(c, g, req.today, req.stage_confirmed),
                        effective=effective(revs, req.today), today=next(iter(daily), None))

    def record_growth_practice(self, **kwargs):
        return self._growth_write(protocol.Practice(**kwargs), 'record_growth_practice', practice)

    def record_growth_prompt(self, **kwargs):
        return self._growth_write(protocol.Prompt(**kwargs), 'record_growth_prompt', prompt)

    def get_growth_review(self, **kwargs):
        req = protocol.Window(**kwargs)
        with closing(connect(self.path)) as c:
            c.execute('BEGIN')
            return review(c, req)

    def save_growth_review(self, **kwargs):
        return self._growth_write(protocol.Report(**kwargs), 'save_growth_review', save_report)


def practice(w, req):
    c = w.c
    g = checked(c, req)
    require(req.day <= req.today, '不能预填未来实践')
    require((req.metric is None) == (req.value is None) == (req.unit is None),
            '指标、数值、单位需一起提供')
    records = rows(c, 'days', 'goal_id=? AND day=?', g['id'], req.day)
    old = next(iter(records), None)
    require((old and old['version']) == req.day_version)
    revs = history(c, g['id'])
    r = effective(revs, req.day)
    if old:
        r = one(c, 'revisions', old['revision_id'])
    else:
        candidates = [v for v in revs if v['day'] == req.day and v['state'] == 'active']
        previous = next((v for v in reversed(revs) if v['day'] < req.day), None)
        transitions = [v for v in revs if v['day'] == req.day]
        if previous and previous['state'] == 'active' and transitions:
            if transitions[0]['payload']['decision']['today'] == req.day:
                candidates.insert(0, previous)
        if len(candidates) > 1 or (candidates and r['state'] != 'active'):
            require(req.revision_id, '同日状态有变化，请确认实践时使用的版本')
        if req.revision_id and candidates:
            r = next((v for v in candidates if v['id'] == req.revision_id), None)
    require(r and r['state'] == 'active' and req.revision_id in (None, r['id']),
            '未找到当日有效方案，请核对日期和版本')
    plan = r['payload']['plan']
    require(not req.helper or req.helper in plan['helpers'], '不属于该版本的辅助行为')
    data = old['payload'] if old else dict(level='unknown', helpers={}, disputed=[])
    root = data
    if req.helper:
        data = data['helpers'].setdefault(req.helper, dict(level='unknown', disputed=[]))
    patch = {k: getattr(req, k) for k in ('level', 'feeling', 'effect', 'barrier', 'overall')
             if getattr(req, k) is not None}
    correction = req.source == 'correction'
    if correction:
        require(old, '没有可更正的记录')
    for field, value in patch.items():
        previous = data.get(field)
        if req.disputed or (field == 'level' and previous not in (None, 'unknown', value)
                            and not correction and not (previous == 'minimum_met'
                            and value in ('ideal', 'minimum_only'))):
            if field not in data['disputed']:
                data['disputed'].append(field)
        else:
            data[field] = value
            if correction and field in data['disputed']:
                data['disputed'].remove(field)
    if req.disputed and not patch and 'source' not in data['disputed']:
        data['disputed'].append('source')
    if correction and 'source' in data['disputed']:
        data['disputed'].remove('source')
    if old:
        key = old['id']
        w.update('growth_days', key, dict(payload=dump(old['payload'])))
    else:
        key = w.insert('growth_days', dict(goal_id=g['id'], day=req.day, revision_id=r['id'],
                       payload=dump(root)))
    evidence = req.model_dump(exclude_none=True, exclude={'request_key', 'authorized'})
    evidence['behavior'] = req.helper or plan['core']
    eid = w.insert('growth_evidence', dict(goal_id=g['id'], day=req.day, day_id=key,
                   payload=dump(evidence)))
    return dict(record=one(c, 'days', key), evidence_id=eid)


def eligibility(c, g, today, stage):
    key = g['id']
    prompts = rows(c, 'prompts', 'goal_id=? AND day<=?', key, today)
    enabled = g['state'] == 'active' and today >= g['day']
    def allowed(kind):
        previous = [p for p in prompts if p['kind'] == kind]
        return enabled and (not previous or (previous[-1]['day'] < today
                            and previous[-1]['payload']['outcome'] != 'declined'))
    reviews = rows(c, 'reviews', 'goal_id=? AND day<=?', key, today)
    starts = [r['day'] for r in history(c, key)
              if r['state'] == 'active' and r['payload']['decision']['action'] != 'revise']
    reset = max(starts + [r['day'] for r in reviews] +
                [p['day'] for p in prompts if p['kind'] == 'review'])
    handled = {p['payload'].get('event') for p in prompts}
    events = rows(c, 'evidence', 'goal_id=?', key)
    event = next((e['id'] for e in reversed(events)
                  if e['payload'].get('trigger') and e['payload']['today'] >= reset
                  and e['payload']['today'] <= today
                  and (not reviews or e['created_at'] > reviews[-1]['updated_at'])), None)
    periodic = (date.fromisoformat(today) - date.fromisoformat(reset)).days >= 7
    due = periodic or bool(event and event not in handled)
    daily = rows(c, 'days', 'goal_id=? AND day=?', key, today)
    missing = not daily or daily[0]['payload']['level'] == 'unknown'
    return dict(practice=bool(stage and missing and allowed('practice')),
                review=bool(due and allowed('review')), periodic=periodic, event=event)


def prompt(w, req):
    g = checked(w.c, req)
    info = eligibility(w.c, g, req.today, req.stage_confirmed)
    previous = rows(w.c, 'prompts', 'goal_id=? AND kind=?', g['id'], req.kind)
    last = previous[-1] if previous else None
    require(not last or last['day'] <= req.today, '不能倒序修改提示')
    same = last and last['day'] == req.today
    if req.outcome == 'asked':
        require(info[req.kind], '当前不应重复询问')
    values = dict(payload=dump(dict(outcome=req.outcome,
                                   event=info['event'] if req.kind == 'review' else None)))
    if same:
        require(req.outcome != 'asked' and req.outcome != last['payload']['outcome']
                and (last['payload']['outcome'] != 'declined' or req.outcome == 'enable'),
                '请勿重复记录提示')
        key = last['id']
        w.update('growth_prompts', key, values)
    else:
        key = w.insert('growth_prompts', dict(goal_id=g['id'], day=req.today,
                       kind=req.kind, **values))
    return one(w.c, 'prompts', key)


def counts(levels):
    tally = Counter(levels)
    minimum = sum(tally[k] for k in ('ideal', 'minimum_only', 'minimum_met'))
    opportunities = minimum + tally['partial'] + tally['missed']
    return dict(counts=dict(tally), opportunities=opportunities, minimum=minimum,
                ideal=tally['ideal'], minimum_rate=minimum/opportunities if opportunities else None,
                insufficient=not opportunities)


def summarize(c, key, start, end):
    require(start <= end, '时间区间无效')
    revs = history(c, key)
    recorded = {r['day']: r for r in rows(c, 'days', 'goal_id=? AND day BETWEEN ? AND ?',
                                          key, start, end)}
    daily = []
    groups = {}
    cursor = date.fromisoformat(max(start, revs[0]['day']))
    stop = date.fromisoformat(end)
    for i in range((stop - cursor).days + 1):
        day = (cursor + timedelta(days=i)).isoformat()
        record = recorded.get(day)
        if record:
            rid = record['revision_id']
            data = record['payload']
            level = 'unknown' if 'level' in data['disputed'] else data['level']
        else:
            r = effective(revs, day)
            if not r or r['state'] == 'ended':
                continue
            rid = r['id']
            level = 'paused' if r['state'] == 'paused' else 'unknown'
        groups.setdefault(rid, []).append(level)
        daily.append(dict(day=day, revision_id=rid, level=level, record=record))
    basis = hashlib.sha256(dump([key, start, end, daily]).encode()).hexdigest()
    return dict(basis=basis, daily=daily, **counts(v['level'] for v in daily),
                by_revision={rid: counts(values) for rid, values in groups.items()})


def review(c, req):
    one(c, 'goals', req.goal_id)
    require(req.end <= req.today, '不能复盘未来日期')
    result = summarize(c, req.goal_id, req.start, req.end)
    evidence = rows(c, 'evidence', 'goal_id=? AND day BETWEEN ? AND ?',
                    req.goal_id, req.start, req.end)
    evidence.sort(key=lambda item: item['day'])
    reports = rows(c, 'reviews', 'goal_id=? AND start_day<=? AND end_day>=?',
                   req.goal_id, req.end, req.start)
    for report in reports:
        span = report['start_day'], report['end_day']
        actual = result if span == (req.start, req.end) else summarize(c, req.goal_id, *span)
        report['stale'] = actual['basis'] != report['payload']['basis']
    revisions = [r for r in history(c, req.goal_id) if r['id'] in result['by_revision']]
    return dict(result, start=req.start, end=req.end, evidence=evidence, reports=reports,
                revisions=revisions)


def save_report(w, req):
    checked(w.c, req)
    require(req.end <= req.today, '不能复盘未来日期')
    result = summarize(w.c, req.goal_id, req.start, req.end)
    require(result['basis'] == req.basis, '复盘依据已变化，请重新查询')
    snapshot = req.model_dump(exclude={'authorized', 'request_key'})
    snapshot['statistics'] = {k: v for k, v in result.items() if k != 'daily'}
    snapshot['sources'] = [(d['day'], d['revision_id'], d['record']['id'] if d['record'] else None,
                            d['record']['version'] if d['record'] else None)
                           for d in result['daily']]
    values = dict(payload=dump(snapshot), day=req.today)
    if req.review_id:
        old = one(w.c, 'reviews', req.review_id)
        require(old['goal_id'] == req.goal_id and old['version'] == req.review_version
                and old['start_day'] == req.start and old['end_day'] == req.end)
        key = req.review_id
        w.update('growth_reviews', key, values)
    else:
        require(not req.review_version)
        key = w.insert('growth_reviews', dict(goal_id=req.goal_id, start_day=req.start,
                       end_day=req.end, **values))
    return one(w.c, 'reviews', key)
