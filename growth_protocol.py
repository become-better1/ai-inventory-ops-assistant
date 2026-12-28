"""Strict MCP inputs. Calendar days are supplied in the user's local time."""
from datetime import date
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, AfterValidator

Text = Annotated[str, Field(min_length=1, max_length=2000, pattern=r'\S')]
Version = Annotated[int, Field(gt=0)]
Day = Annotated[str, Field(pattern=r'^\d{4}-\d{2}-\d{2}$'),
                AfterValidator(lambda v: date.fromisoformat(v).isoformat())]


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')


class Resources(Strict):
    question: Text
    available: Text
    gap: Text
    strategy: Literal['existing', 'manual', 'compare', 'proposal', 'defer']
    rationale: Text


class Plan(Strict):
    motivation: Text
    ease: Text
    anchor: Text
    core: Text
    minimum: Text
    ideal: Text
    helpers: list[Text] = Field(default_factory=list, max_length=10)
    resources: Resources | None = None


class Lookup(Strict):
    today: Day
    goal_id: Text | None = None
    stage_confirmed: bool = False


class Write(Strict):
    request_key: Text
    today: Day
    authorized: bool


class Change(Write):
    action: Literal['start', 'revise', 'pause', 'resume', 'end', 'switch', 'restore']
    reason: Text
    confirmed: bool
    direction: Text | None = None
    plan: Plan | None = None
    goal_id: Text | None = None
    expected_version: Version | None = None
    restore_id: Text | None = None
    restore_version: Version | None = None
    delegated_basis: Text | None = None
    feedback: Text | None = None
    low_impact: bool = False
    conflict: bool = False
    review_id: Text | None = None


class Related(Write):
    goal_id: Text
    expected_version: Version


Level = Literal['ideal', 'minimum_only', 'minimum_met', 'partial', 'missed',
                'no_opportunity', 'unknown']


class Practice(Related):
    day: Day
    source: Literal['user', 'conversation', 'authorized_summary', 'correction']
    summary: Text
    observed_at: Text
    day_version: Version | None = None
    revision_id: Text | None = None
    helper: Text | None = None
    level: Level | None = None
    feeling: Text | None = None
    effect: Text | None = None
    barrier: Text | None = None
    overall: Text | None = None
    metric: Text | None = None
    value: float | None = Field(default=None, allow_inf_nan=False)
    unit: Text | None = None
    disputed: bool = False
    trigger: Literal['resistance', 'blocked', 'adverse', 'no_effect'] | None = None


class Prompt(Related):
    kind: Literal['practice', 'review']
    outcome: Literal['asked', 'skipped', 'declined', 'enable']
    stage_confirmed: bool = False


class Window(Strict):
    goal_id: Text
    start: Day
    end: Day
    today: Day


class Report(Related, Window):
    basis: Text
    action_result: Text
    effect: Text
    overall: Text
    hypothesis: Text
    assessment: Literal['uncertain', 'supported', 'rejected']
    counterevidence: Text
    advice: Text
    decision: Text
    review_id: Text | None = None
    review_version: Version | None = None


MODELS = dict(get_growth_goal=Lookup, change_growth_goal=Change,
              record_growth_practice=Practice, record_growth_prompt=Prompt,
              get_growth_review=Window, save_growth_review=Report)

INSTRUCTIONS = """
成长目标：先 get_growth_goal。今天必须汇报只是事务，想练表达才探索目标。把需要、优势、环境、接受程度与长期价值一起考虑。
如晚到、压力、晚睡相互影响，区分用户陈述、可能原因和已验证效果，询问可接受的切入点。选一个可控行动，明确动机、降难方式和触发场景。
首次启用须确认。简单有效就维持，可渐进增减辅助行为。太难可减量、换环境或方向，不因单次受阻切换。仅明确委托、影响小、可恢复且历史支持时自主调整，说明原因和恢复路径；意愿冲突或授权不清先询问。不得伪造授权。
按目标确定待验证问题，按需查 inventory 和 rules(active_only=true)。库存为空不证明没有设备，有手表不代表已授权。先用已有授权摘要或手动反馈；关键缺口比较免费配置、脚本、MCP、API、购买与维护成本，值得时在对话中拟独立 OpenSpec 提案。成本过高暂缓。不下单、不接入设备、不改系统。
只聊不记时不调用成长写工具。只保存授权摘要，按用户本地日期记录，跨夜按触发日，目标或日期模糊先问。未提及理想行动使用 minimum_met，明确仅最小用 minimum_only。屏幕亮起不能证明浏览，冲突用 disputed，不推断因果。
轻量观察无需打扰。仅在合适对话中依据提示资格询问，实际询问后记 prompt，阶段未知先澄清。用户随时可要求复盘。
复盘先 get_growth_review，按目标结合趋势与体验，区分行为、局部效果、整体影响。检查动机、能力、提示、现实阻力、资料缺口和假设反例，不评分或诊断。排除过时报告和已否定假设。决定单独记录，真正调整再调用 change_growth_goal。
"""

DESCRIPTIONS = {
    'get_growth_goal': ('读取当前或历史成长目标、有效方案、今日记录及提示资格。today 用用户本地日期。', True),
    'change_growth_goal': ('启用、修订、暂停、恢复、结束、切换或恢复旧方向。新方向首次启用需确认；已有目标传当前版本。', False),
    'record_growth_practice': ('保存授权的实践摘要。day 为行为锚点日期，补充或更正传 day_version。冲突保留来源。', False),
    'record_growth_prompt': ('仅记录实际询问、跳过、拒绝或重新允许提示。阶段未确认时不提醒练习。', False),
    'get_growth_review': ('随时查询指定区间的证据、分版本统计与历史报告。按机会统计，资料不足不判失败。', True),
    'save_growth_review': ('使用最新 basis 保存或纠正复盘，区分行动、效果、整体变化、假设和决定。不改变目标。', False),
}
