"""Shared write boundary for live changes and isolated plan simulations."""
from contextlib import closing
import guidance
import hashlib
import json
from uuid import uuid4

from behaviors import validate_behaviors
from database import connect, now
from file_lock import file_lock, lock_path
from orders import validate_unique_orders
from service_types import DomainError, text

TABLES = {'items', 'purchase_records', 'item_events', 'rooms', 'consumption_rules', 'routine_flows', 'routine_stages', 'behavior_rules'}

TABLES.update({'memories', 'reflections', 'guidance_usage', 'growth_goals', 'growth_revisions', 'growth_days', 'growth_evidence',
               'growth_reviews', 'growth_prompts'})


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)

class Writer:
    def __init__(self, conn, op):
        self.c, self.op = conn, op
        self.changes = {}

    def get(self, table, key):
        if table not in TABLES:
            raise ValueError('Unsupported entity')
        row = self.c.execute(f'SELECT * FROM {table} WHERE id=?', (key,)).fetchone()
        if not row:
            raise ValueError('Record not found')
        return dict(row)

    def change(self, table, key, before):
        token = table, key
        if token not in self.changes:
            self.changes[token] = before

    def new_id(self):
        return str(uuid4())

    def insert(self, table, values):
        if table not in TABLES:
            raise ValueError('Unsupported entity')
        values = dict(values, id=self.new_id(), created_at=now(), updated_at=now(),
                      version=1, is_void=0)
        self.c.execute(f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?' for _ in values)})", tuple(values.values()))
        self.change(table, values['id'], None)
        return values['id']

    def update(self, table, key, values):
        before = self.get(table, key)
        self.change(table, key, before)
        values = dict(values, version=before['version']+1, updated_at=now())
        self.c.execute(f"UPDATE {table} SET {','.join(k+'=?' for k in values)} WHERE id=?",
                       (*values.values(), key))

    def event(self, item_id, kind, amount=None, currency=None):
        item = self.get('items', item_id)
        return self.insert('item_events', dict(operation_id=self.op, item_id=item_id,
            purchase_record_id=item['purchase_record_id'], event_type=kind,
            quantity=item['quantity'], amount_minor=amount, currency=currency))

    def validate(self):
        # A soft delete must not orphan later growth observations.
        for table, key in self.changes:
            if table not in ('growth_goals', 'growth_revisions', 'growth_days'):
                continue
            if not self.get(table, key)['is_void']:
                continue
            refs = {'growth_goals': [(t, 'goal_id') for t in TABLES
                                     if t.startswith('growth_') and t != table],
                    'growth_revisions': [('growth_days', 'revision_id')],
                    'growth_days': [('growth_evidence', 'day_id')]}
            for child, column in refs[table]:
                if self.c.execute(f'SELECT 1 FROM {child} WHERE {column}=? AND is_void=0',
                                  (key,)).fetchone():
                    raise ValueError('Later growth records prevent undo')
        validate_unique_orders(self.c)
        validate_behaviors(self.c)
        rule_contents = set()
        for row in self.c.execute('SELECT content FROM consumption_rules WHERE is_void=0'):
            normalized = ''.join(row['content'].casefold().split())
            if normalized in rule_contents:
                raise ValueError('An identical rule already exists; resolve before restoring')
            rule_contents.add(normalized)
        items = {r['id']:dict(r) for r in self.c.execute('SELECT * FROM items WHERE is_void=0')}
        purchases = {r['id']:dict(r) for r in self.c.execute('SELECT * FROM purchase_records WHERE is_void=0')}
        rooms = {r[0] for r in self.c.execute('SELECT id FROM rooms WHERE is_void=0')}
        for item in items.values():
            if item['room_id'] is not None and item['room_id'] not in rooms:
                raise ValueError('Inactive room reference')
            if item['purchase_record_id'] is not None and item['purchase_record_id'] not in purchases:
                raise ValueError('Inactive purchase reference')
            seen = {item['id']}
            parent = item['parent_item_id']
            while parent:
                if parent not in items or parent in seen:
                    raise ValueError('Invalid/cyclic split ancestry')
                seen.add(parent)
                parent = items[parent]['parent_item_id']
        events = self.c.execute('SELECT * FROM item_events WHERE is_void=0').fetchall()
        for event in events:
            if event['item_id'] and event['item_id'] not in items:
                raise ValueError('Inactive item reference')
            if event['purchase_record_id'] and event['purchase_record_id'] not in purchases:
                raise ValueError('Inactive purchase reference')
            if event['item_id'] and event['purchase_record_id'] != items[event['item_id']]['purchase_record_id']:
                raise ValueError('Event purchase mismatch')
        for pid, p in purchases.items():
            groups = [i for i in items.values() if i['purchase_record_id']==pid]
            if sum(i['quantity'] for i in groups)>p['quantity'] or any(i['unit']!=p['unit'] for i in groups):
                raise ValueError('Purchase quantity/unit mismatch')
            deductions = [e for e in events if e['purchase_record_id']==pid and e['event_type'] in ('returned','cancelled')]
            if any(e['amount_minor'] is not None and e['currency']!=p['currency'] for e in deductions):
                raise ValueError('Currency mismatch')
            if p['total_amount_minor'] is not None and sum(e['amount_minor'] or 0 for e in deductions)>p['total_amount_minor']:
                raise ValueError('Deductions exceed purchase amount')

    def snapshots(self):
        for seq, ((table,key),before) in enumerate(self.changes.items(),1):
            after = self.get(table,key)
            self.c.execute('INSERT INTO operation_changes VALUES (?,?,?,?,?,?,?,?)',
                (self.op, seq, table, key, 'insert' if before is None else 'update',
                 None if before is None else dump(before), dump(after), after['version']))

class TransactionOperations:
    def _write(self, request_key, kind, payload, action, undo_of=None):
        text(request_key, 'Request key')
        digest = hashlib.sha256(dump({'kind':kind,'payload':payload}).encode()).hexdigest()
        with file_lock(lock_path(self.path,'write'),timeout=5), closing(connect(self.path)) as c:
            c.execute('BEGIN IMMEDIATE')
            try:
                old = c.execute('SELECT * FROM operations WHERE request_key=?',(request_key,)).fetchone()
                if old:
                    if old['request_hash'] != digest:
                        raise DomainError('KEY_CONFLICT','Request key reused with different content')
                    c.rollback()
                    return json.loads(old['response_json'])
                op = str(uuid4())
                c.execute('INSERT INTO operations VALUES (?,?,?,?,?,?,?,?)',
                          (op,request_key,digest,kind,kind,'{}',undo_of,now()))
                writer = Writer(c,op)
                result = dict(action(writer), operation_id=op)
                guidance.audit(writer, kind)
                writer.validate()
                writer.snapshots()
                c.execute('UPDATE operations SET response_json=? WHERE id=?',(dump(result),op))
                c.commit()
                return result
            except BaseException:
                c.rollback()
                raise

    def undo(self, request_key, operation_id):
        def run(w):
            original = w.c.execute('SELECT * FROM operations WHERE id=?',(operation_id,)).fetchone()
            if not original or original['undo_of_operation_id']:
                raise ValueError('Operation missing or is itself an undo')
            if w.c.execute('SELECT 1 FROM operations WHERE undo_of_operation_id=? AND id<>?',
                           (operation_id,w.op)).fetchone():
                raise ValueError('Operation already undone')
            changes = w.c.execute('SELECT * FROM operation_changes WHERE operation_id=? ORDER BY sequence_no DESC',
                                   (operation_id,)).fetchall()
            if not changes:
                raise ValueError('No reversible changes')
            for change in changes:
                current = w.get(change['entity_type'],change['entity_id'])
                if current['version']!=change['expected_version'] or dump(current)!=change['after_json']:
                    raise ValueError('Later edits prevent automatic undo')
            # Vacate touched unique stage positions before restoring an entire order.
            stage_changes = [ch for ch in changes if ch['entity_type']=='routine_stages']
            maximum = w.c.execute('SELECT coalesce(max(position),0) FROM routine_stages').fetchone()[0]
            for index, change in enumerate(stage_changes,1):
                current = w.get('routine_stages',change['entity_id'])
                w.change('routine_stages',current['id'],current)
                w.c.execute('UPDATE routine_stages SET position=? WHERE id=?',
                            (maximum+index,current['id']))
            for change in changes:
                if change['before_json'] is None:
                    w.update(change['entity_type'],change['entity_id'],{'is_void':1})
                else:
                    before = json.loads(change['before_json'])
                    for k in ('id','created_at','updated_at','version'):
                        before.pop(k)
                    w.update(change['entity_type'],change['entity_id'],before)
            # Validation rejects remaining live references to any newly voided entity.
            return dict(undone_operation_id=operation_id)
        return self._write(request_key,'undo',{'operation_id':operation_id},run,undo_of=operation_id)
