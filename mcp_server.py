"""Local stdio MCP adapter. Database path is configured by the host, never by a tool."""
import argparse
import life_entry
from collections import OrderedDict
import inspect
import logging
import os
from pathlib import Path
import secrets
import sqlite3
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from entry_audit import AuditedServer
from entry_labels import LABELS
from mcp.types import ToolAnnotations
from pydantic import ConfigDict, Field, JsonValue, create_model
from database import DEFAULT_DB
from service import Assistant, PossibleDuplicate
from orders import PossibleOrderDuplicate, OrderConflict
from file_lock import file_lock, lock_path
from behavior_protocol import MODELS as BEHAVIOR_MODELS, DESCRIPTIONS as BEHAVIOR_DESCRIPTIONS
import growth_protocol
from query_paging import QueryPager
from service_types import DomainError

Text = Annotated[str,Field(min_length=1)]
Positive = Annotated[int,Field(gt=0)]
Nonnegative = Annotated[int,Field(ge=0)]
TYPES = {
    'request_key':Text, 'name':Text, 'unit':Text, 'content':Text,
    'item_id':Text, 'rule_id':Text, 'event_id':Text, 'operation_id':Text,
    'room_id':Text|None, 'purchase_id':Text|None,
    'expected_version':Positive, 'quantity':Positive, 'target_total':Nonnegative,
    'total_amount_minor':Nonnegative|None, 'amount_minor':Nonnegative|None,
    'currency':str|None, 'purchase_date':str|None,
    'date_precision':Literal['unknown','year','month','day'],
    'usage_status':Literal['unknown','in_use','not_in_use'],
    'condition_status':Literal['unknown','normal','damaged'],
    'source_kind':Literal['natural_language','photo','order_image','correction'],
    'history_only':bool,'received':bool,'confirmed_distinct':bool,
    'infer_amount':bool,'confirmed':bool,'active_only':bool,'unclassified':bool,
    'merchant':str|None,'external_order_id':str|None,'external_line_id':str|None,
    'category':str|None,'brand':str|None,'model':str|None,
    'location_detail':str|None,'feedback':str|None,'interpretation':str|None,
    'room_type':str|None,'scope':dict[str,JsonValue]|None,
    'item_ids':list[Text], 'removals':dict[str,Positive]|None,
}
# Each tool has its own schema. No arbitrary method names, SQL, file paths or Python execution.
DESCRIPTIONS = {
 'inventory':('查询已记录的当前库存，可按房间或未归类查询。空结果不表示用户没有该物品。',True),
 'spending':('按币种汇总已记录消费。complete=false 或 net_minor=null 时必须说明金额信息不完整。',True),
 'rooms':('查看活动房间和当前版本。',True),
 'rules':('查看用户保存的消费准则；active_only=true 用于购买建议。准则只供参考，不强制购买。',True),
 'return_events':('查询有效退货记录和版本，用于更正金额；不查询或追问到账。',True),
 'purchase_records':('查询已记录购买历史、购买ID、金额和当前版本，供补充或更正原购买金额。不要把当前库存数量当作购买数量。',True),
 'correct_purchase_amount':('补充或更正原购买总金额，先查询购买ID和当前版本。金额以最小货币单位计，例如23元人民币为2300；不重新录入、不增加库存、不修改购买数量。',False),
 'record_purchase':('仅记录用户明确已购买/下单/付款事实，想买或准备买不得调用。订单截图明确时可直接记录；保留订单身份用于去重。history_only=true 不增加库存。金额使用最小货币单位，可省略。用户未主动提供金额时保留未知，直接回复“已记录：物品×数量”，不追问价格、不提示待补充、不主动邀请补录；只有当前预算或成本判断确实需要金额时才询问。',False),
 'record_owned':('记录明确拥有的已有物品，不产生购买历史。总数修正不得当作新增。confirmed_distinct 仅在用户已明确是额外物品时使用。普通照片先展示清单并一次确认。',False),
 'update_item':('修改明确的单组物品属性，changes 仅允许 usage_status、condition_status、feedback、location_detail。先查询版本，明确单组修改无需重复确认。',False),
 'return_item':('仅记录已经退货：同步退出库存并抵扣消费金额，不询问到账。准备/申请退货不得调用。infer_amount=true 仅用于同价金额可明确分摊，其他情况提供金额或留空。',False),
 'correct_return_amount':('更正原退货事件金额，不新增抵扣、不改变库存。先查询退货事件版本。',False),
 'undo':('撤销用户明确指定的成功业务操作。必须使用对应 operation_id，不猜测跨聊天的最近操作；不撤销已撤销操作。',False),
 'create_room':('用户要求时新增房间。',False),
 'rename_room':('重命名指定房间，需当前版本。',False),
 'move_item':('明确移动一个库存分组，整个分组一起移动。room_id=null 表示未归类；不把数量大于一的分组误当成单件。',False),
 'preview_move':('只读预览批量移动，向用户展示房间、物品、数量、单位和范围，等待确认后使用预览编号执行。',True),
 'preview_delete_room':('只读预览删除房间的影响范围，需用户确认后执行；删除不删除物品和购买历史。',True),
 'preview_quantity_correction':('只读预览最终库存总数修正，target_total 是最终总数。范围仅为规范化精确名称和单位，不能冒充跨型号类别统计。needs_allocation=true 时先明确减少哪组再重新预览。',True),
 'move_items':('用户确认原预览范围后，用 preview_id 执行批量移动，confirmed=true；不可伪造确认或替换计划。',False),
 'delete_room':('用户确认原预览后删除房间，相关位置归未分类，可撤销；传 preview_id 和 confirmed=true。',False),
 'correct_quantity':('按 preview_id 修正总数；仅 requires_confirmation=true 的多组减少必须先获用户确认。单组明确修正无需额外确认。',False),
 'create_rule':('仅用户明确要求创建长期消费准则时调用；不主动替用户制定。保留 content 原文，scope/interpretation 只是辅助解释。',False),
 'update_rule':('修改指定消费准则，changes 仅允许 content、scope、interpretation、is_active。临时购买例外不修改长期准则。',False),
 'delete_rule':('用户明确要求时删除消费准则，可撤销。',False),
}
DESCRIPTIONS.update(BEHAVIOR_DESCRIPTIONS)
DESCRIPTIONS.update(growth_protocol.DESCRIPTIONS)
PREVIEWS = {'preview_move':'move_items','preview_delete_room':'delete_room',
            'preview_quantity_correction':'correct_quantity'}

import adaptive
import guidance

DESCRIPTIONS.update(adaptive.DESCRIPTIONS)
DESCRIPTIONS.update(life_entry.DESCRIPTIONS)
BASE_DESCRIPTIONS = dict(DESCRIPTIONS)


def _resolve_descriptions():
    if os.environ.get('ASSISTANT_ENTRY_PROFILE', '').strip().lower() == 'baseline':
        return dict(BASE_DESCRIPTIONS)
    if LABELS.keys() != BASE_DESCRIPTIONS.keys():
        raise ValueError("Tool labels must cover every registered tool")
    return {
        name: (f'[{category}] {hint}{BASE_DESCRIPTIONS[name][0]}', BASE_DESCRIPTIONS[name][1])
        for name, (category, hint) in LABELS.items()
    }


DESCRIPTIONS = _resolve_descriptions()
try:
    INSTRUCTIONS = guidance.resolve(['core'])['modules'][0]['body']
except ValueError:
    INSTRUCTIONS = '指导不可用。仅说明可验证事实，勿自行授权或执行重要变更。'


class PreviewStore:
    def __init__(self,ttl=900,capacity=256):
        self.ttl,self.capacity=ttl,capacity
        self.entries=OrderedDict()
        self.lock=Lock()

    def put(self,kind,plan):
        with self.lock:
            token=secrets.token_urlsafe(24)
            self.entries[token]=(monotonic(),kind,plan)
            while len(self.entries)>self.capacity:
                self.entries.popitem(last=False)
            return token

    def get(self,token,kind):
        with self.lock:
            entry=self.entries.get(token)
            if entry is None or monotonic()-entry[0]>self.ttl or entry[1]!=kind:
                raise ValueError('Preview missing, expired or for another operation; preview again')
            return entry[2]

class ToolAdapter:
    def __init__(self,path):
        self.api=Assistant(path)
        self.previews=PreviewStore()
        self.pager=QueryPager()
        self.entry=life_entry.Entry(self.api.path)
        self.models={}
        for name in DESCRIPTIONS:
            if name in life_entry.MODELS:
                self.models[name] = life_entry.MODELS[name]
                continue
            if name in adaptive.MODELS:
                self.models[name] = adaptive.MODELS[name]
                continue
            if name in growth_protocol.MODELS:
                self.models[name] = growth_protocol.MODELS[name]
                continue
            if name in BEHAVIOR_MODELS:
                self.models[name]=BEHAVIOR_MODELS[name]
                continue
            fields={}
            if name in PREVIEWS.values():
                fields={'request_key':(Text,...),'preview_id':(Text,...),'confirmed':(bool,False)}
            else:
                for param in inspect.signature(getattr(self.api,name)).parameters.values():
                    if param.kind==inspect.Parameter.VAR_KEYWORD:
                        fields['changes']=(dict[str,JsonValue],...)
                    else:
                        if param.name not in TYPES:
                            raise RuntimeError('Missing schema type: '+param.name)
                        fields[param.name]=(TYPES[param.name],
                            ... if param.default is inspect.Parameter.empty else param.default)
            self.models[name]=create_model(name+'Request',__config__=ConfigDict(strict=True,extra='forbid'),**fields)

    def behavior_query(self,name,params):
        params=dict(params)
        limit=params.pop('limit',50)
        cursor=params.pop('cursor',None)
        query=dict(tool=name,filters=dict(params))
        previous=self.pager.decode(cursor,query)
        if name=='behavior_candidates':
            result=self.api.behavior_candidates(**params,
                _frozen_at=previous['anchor'] if previous else None)
            groups=('matched','possible','excluded','superseded')
            rows=[dict(row,_group=group) for group in groups for row in result[group]]
            paged=self.pager.page(rows,query,limit,decoded=previous,anchor=result['evaluated_at'])
            for group in groups:
                result[group]=[]
            for row in paged.pop('items'):
                group=row.pop('_group')
                result[group].append(row)
            result.update(paged,evaluation_complete=not paged['has_more'])
            return result
        keyword=params.pop('query',None) if name=='behavior_rules' else None
        rows=getattr(self.api,name)(**params)
        if keyword is not None:
            normalized=keyword.casefold()
            rows=[r for r in rows if any(normalized in str(r.get(k) or '').casefold()
                  for k in ('content','behavior','reason','alternative','source_label'))]
        result=self.pager.page(rows,query,limit,decoded=previous)
        result['usage']='management_only' if name=='behavior_rules' else 'flow_lookup_only'
        result['reminder_instruction']='当前行动提醒必须调用behavior_candidates；未明确阶段先只问阶段，不能按钟点或管理清单直接推荐。'
        return result

    def load_behavior_plan(self,token):
        try:
            return self.previews.get(token,'apply_behavior_plan')
        except ValueError:
            raise DomainError('PREVIEW_EXPIRED','Preview missing, expired or for another operation; preview again') from None

    def invoke(self,name,request):
        try:
            grant = life_entry.BINDING.get()
            if grant is not None and name in ('get_personal_context','search_cases','save_memory','record_reflection'):
                domains = (set(request.domains) if name == 'get_personal_context' else
                           {'memory' if name in ('save_memory','search_cases') else 'reflection'})
                if name == 'record_reflection' and request.intervention and request.intervention.kind in ('practice','review'):
                    domains.update(('growth','practice','review'))
                sensitive = getattr(request,'sensitive_confirmed',False) or getattr(request,'sensitive',False)
                if not domains <= grant.domains or (sensitive and not grant.sensitive):
                    raise ValueError('Missing host authorization')
            if name in life_entry.MODELS:
                handle = self.entry.query if name == 'get_life_guidance' else self.entry.explain
                return dict(ok=True, data=handle(request, grant if grant and grant.session else None))
            params=request.model_dump(exclude_unset=name in BEHAVIOR_MODELS)
            if name in PREVIEWS.values():
                token=params.pop('preview_id')
                params['plan']=self.previews.get(token,name)
            if 'changes' in params and name not in BEHAVIOR_MODELS:
                changes=params.pop('changes')
                # Do not let **changes replace IDs, request keys, or version inputs.
                allowed={'usage_status','condition_status','feedback','location_detail'} if name=='update_item' else {'content','scope','interpretation','is_active'}
                if not changes.keys()<=allowed:
                    raise ValueError('Unsupported change fields')
                params.update(changes)
            if name=='preview_behavior_plan':
                plan=self.api.preview_behavior_plan(**params)
                token=self.previews.put('apply_behavior_plan',plan)
                data={k:plan[k] for k in ('normalized_actions','affected','new_refs','warnings',
                      'duplicate_candidates','requires_confirmation','plan_digest')}
                data.update(preview_id=token,expires_in_seconds=900)
            elif name=='apply_behavior_plan':
                data=self.api.apply_behavior_plan(**params,_load_plan=self.load_behavior_plan)
            else:
                data=(self.behavior_query(name,params) if name in {'routine_flows','behavior_rules','behavior_candidates'}
                      else getattr(self.api,name)(**params))
            if name in PREVIEWS:
                token=self.previews.put(PREVIEWS[name],data)
                data=dict(preview_id=token,preview=data,expires_in_seconds=900)
            result = dict(ok=True, data=data)
            hint = {'rules': 'purchase', 'behavior_candidates': 'behavior',
                    'get_growth_goal': 'growth', 'get_growth_review': 'review'}.get(name)
            if name == 'get_growth_goal' and data.get('prompts', {}).get('review'):
                hint = 'review'
            if name == 'record_growth_practice' and params.get('trigger'):
                hint = 'reflection'
            if hint:
                result['recommended_guidance'] = [hint]
            return result
        except (PossibleDuplicate,PossibleOrderDuplicate) as error:
            return dict(ok=False,error=dict(code='POSSIBLE_DUPLICATE',
                message=str(error),candidates=error.candidates))
        except OrderConflict as error:
            return dict(ok=False,error=dict(code='ORDER_CONFLICT',
                message=str(error),purchase_id=error.purchase_id))
        except DomainError as error:
            details=dict(code=error.code,message=str(error))
            if error.candidates is not None:
                details['candidates']=error.candidates
            return dict(ok=False,error=details)
        except ValueError as error:
            return dict(ok=False,error=dict(code='VALIDATION_ERROR' if name in BEHAVIOR_MODELS else 'INVALID_OR_STALE',message=str(error)))
        except sqlite3.IntegrityError:
            return dict(ok=False,error=dict(code='DATA_CONFLICT',
                message='数据约束冲突，未提交修改；请查询当前记录并核对。'))
        except Exception:
            logging.getLogger(__name__).error('Tool failure: %s',name)
            return dict(ok=False,error=dict(code='INTERNAL_ERROR',
                message='操作未能完成，请检查服务日志；不要假定已修改。'))

def create_server(path=DEFAULT_DB, *, grant_provider=None):
    adapter=ToolAdapter(path)
    descriptions=_resolve_descriptions()
    enabled = os.getenv('LIFE_ENTRY','1') != '0'
    if not enabled:
        descriptions.pop('search_cases')
        for key in life_entry.MODELS:
            descriptions.pop(key)
    server=AuditedServer(
        'AI Personal Life Assistant',
        instructions=INSTRUCTIONS + (' 复杂分析先用 get_life_guidance。无绑定时用已授权专业工具核实。拒绝提醒优先。' if enabled else ''),
        audit_path=Path(str(path)+'.audit.sqlite3'),
        tool_names=set(descriptions),
    )
    adapter.entry.store = server._audit_store
    server.life_entry = adapter.entry
    server.grant_provider = grant_provider
    for name,(description,readonly) in descriptions.items():
        def register(tool_name,model,description,readonly):
            def handler(request):
                return adapter.invoke(tool_name,request)
            handler.__name__=tool_name
            handler.__annotations__={'request':model,'return':dict[str,JsonValue]}
            server.tool(name=tool_name,description=description,structured_output=True,annotations=ToolAnnotations(
                read_only_hint=readonly,destructive_hint=not readonly,open_world_hint=False))(handler)
        register(name,adapter.models[name],description,readonly)
    return server

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Local stdio MCP server; no network port.')
    parser.add_argument('--db',type=Path,default=DEFAULT_DB)
    args=parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    with file_lock(lock_path(args.db,'service')):
        create_server(args.db).run(transport='stdio')

