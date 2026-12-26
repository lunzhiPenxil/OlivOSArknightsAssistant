"""
干员数据查询与公开招募计算。

数据来自 data/operators.json（scripts/build_operators.py 生成的离线快照）：
干员基础信息、特性、满级属性、天赋、技能，以及公开招募池标记与公招标签。

模块导入时只读取 JSON 字符串，首次查询时才解析（满足 OPK 解包目录清理生命周期）。
"""

import json
import re
from pathlib import Path

from . import config

_RAW_TEXT: str | None = None
_OPERATORS: dict[str, dict] | None = None

PROFESSION_TAGS = {
    '先锋干员': '先锋',
    '近卫干员': '近卫',
    '狙击干员': '狙击',
    '重装干员': '重装',
    '医疗干员': '医疗',
    '辅助干员': '辅助',
    '术师干员': '术师',
    '特种干员': '特种',
}
POSITION_TAGS = ('近战位', '远程位')
SPECIAL_RARITY_TAGS = ('高级资深干员', '资深干员')
PUBLIC_TRAIT_TAGS = (
    '支援',
    '输出',
    '生存',
    '治疗',
    '群攻',
    '减速',
    '快速复活',
    '费用回复',
    '控场',
    '爆发',
    '召唤',
    '削弱',
    '位移',
    '防护',
    '支援机械',
    '新手',
)
TAG_ALIASES = {
    '近战': '近战位',
    '远程': '远程位',
    '高级资深': '高级资深干员',
    '资深': '资深干员',
    **{name: f'{name}干员' for name in PROFESSION_TAGS.values()},
}


def _load_raw_text() -> str:
    global _RAW_TEXT
    if _RAW_TEXT is None:
        path = Path(__file__).resolve().parent / 'data' / config.builtin_operators_file_name
        _RAW_TEXT = path.read_text(encoding='utf-8')
    return _RAW_TEXT


def get_operators() -> dict[str, dict]:
    """返回全部干员字典 {char_id: operator}（首次调用时解析 JSON）。"""
    global _OPERATORS
    if _OPERATORS is None:
        payload = json.loads(_load_raw_text())
        _OPERATORS = payload.get('operators') or {}
    return _OPERATORS


def get_operator(char_id: str) -> dict | None:
    """按 char_id 取干员。"""
    return get_operators().get(char_id)


def find_operators(query: str) -> list[dict]:
    """按名称 / 英文名 / char_id 查找干员；精确匹配优先，否则返回子串匹配。"""
    text = str(query or '').strip()
    if not text:
        return []
    folded = text.casefold()
    operators = list(get_operators().values())
    exact = [
        operator
        for operator in operators
        if operator['name'] == text
        or operator['name'].casefold() == folded
        or operator['char_id'].casefold() == folded
        or (operator.get('en_name') or '').casefold() == folded
    ]
    if exact:
        return exact
    return [
        operator
        for operator in operators
        if folded in operator['name'].casefold()
        or folded in (operator.get('en_name') or '').casefold()
        or folded in operator['char_id'].casefold()
    ]


def _short(text, limit: int) -> str:
    value = str(text or '')
    if len(value) <= limit:
        return value
    return value[: limit - 1] + '…'


def _number_text(value) -> str:
    try:
        return f'{float(value):g}'
    except (TypeError, ValueError):
        return str(value)


def _title_line(operator: dict, suffix: str = '') -> str:
    stars = '★' * int(operator.get('rarity') or 0)
    profession = str(operator.get('profession') or '')
    sub_profession = str(operator.get('sub_profession') or '')
    profession_text = f'{profession}·{sub_profession}' if sub_profession else profession
    return f'【{operator["name"]}{suffix}】{stars} {profession_text}'


def _cost_text(costs) -> str:
    if not costs:
        return '无'
    return '、'.join(f'{cost["name"]}×{cost["count"]}' for cost in costs)


def format_operator(operator: dict) -> str:
    """把干员数据格式化成可读文本。"""
    lines = [_title_line(operator)]

    meta_bits = []
    if operator.get('en_name'):
        meta_bits.append(f'英文名：{operator["en_name"]}')
    if operator.get('camp'):
        meta_bits.append(f'阵营：{operator["camp"]}')
    if operator.get('position'):
        meta_bits.append(str(operator['position']))
    if meta_bits:
        lines.append(' ｜ '.join(meta_bits))

    if operator.get('trait'):
        lines.append(f'特性：{_short(operator["trait"], 100)}')
    if operator.get('obtain'):
        recruit_text = '（公开招募可出）' if operator.get('recruit') else ''
        lines.append(f'获取：{operator["obtain"]}{recruit_text}')

    stats = operator.get('stats') or {}
    if stats:
        lines.append(
            f'满级属性：生命 {stats.get("hp", 0)} / 攻击 {stats.get("atk", 0)} / 防御 {stats.get("def", 0)} / '
            f'法抗 {_number_text(stats.get("res", 0))} / 部署费用 {stats.get("cost", 0)} / '
            f'阻挡 {stats.get("block", 0)}'
        )

    talents = operator.get('talents') or []
    if talents:
        lines.append('天赋：')
        for index, talent in enumerate(talents, start=1):
            name = talent.get('name') or f'天赋{index}'
            lines.append(f'  {index}. {name}：{_short(talent.get("description"), 110)}')

    skills = operator.get('skills') or []
    if skills:
        lines.append('技能：')
        for index, skill in enumerate(skills, start=1):
            bits = []
            if skill.get('sp_cost'):
                bits.append(f'消耗 {skill["sp_cost"]}')
            if skill.get('init_sp'):
                bits.append(f'初始 {skill["init_sp"]}')
            duration = skill.get('duration') or 0
            if duration:
                bits.append(f'持续 {_number_text(duration)} 秒')
            tag_text = f'（{" / ".join(bits)}）' if bits else ''
            lines.append(f'  {index}. {skill.get("name", "")}{tag_text}：{_short(skill.get("description"), 130)}')
    return '\n'.join(lines)


def format_materials(operator: dict) -> str:
    """把干员培养材料（精英化、技能 1→7 级、专精）格式化成可读文本。"""
    lines = [_title_line(operator, ' · 培养材料')]
    materials = operator.get('materials') or {}
    elite = materials.get('elite') or []
    if elite:
        for entry in elite:
            lines.append(f'{entry.get("label") or "精英化"}：{_cost_text(entry.get("costs"))}')
    else:
        lines.append('精英化：无')
    lines.append(f'技能 1→7 级：{_cost_text(materials.get("skill_levels"))}')

    labels = ('专精一', '专精二', '专精三')
    has_mastery = False
    for index, skill in enumerate(operator.get('skills') or [], start=1):
        stages = []
        for stage_index, costs in enumerate((skill.get('mastery') or [])[:3]):
            if costs:
                stages.append(f'{labels[stage_index]}：{_cost_text(costs)}')
        if not stages:
            continue
        has_mastery = True
        lines.append(f'技能{index} {skill.get("name", "")}：')
        lines.extend(f'  {stage}' for stage in stages)
    if not has_mastery:
        lines.append('技能专精：无')
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# 公开招募标签计算
# ---------------------------------------------------------------------------
def all_recruit_operators() -> list[dict]:
    """返回公开招募池中的干员列表。"""
    return [operator for operator in get_operators().values() if operator.get('recruit')]


def valid_tags() -> list[str]:
    """返回公招可用标签列表。"""
    return [*POSITION_TAGS, *PROFESSION_TAGS.keys(), *SPECIAL_RARITY_TAGS, *PUBLIC_TRAIT_TAGS]


def normalize_tag(raw_tag: str) -> str | None:
    """把用户输入的标签规范化为标准公招标签；无法识别返回 None。"""
    text = str(raw_tag or '').strip()
    if not text:
        return None
    text = TAG_ALIASES.get(text, text)
    if text in POSITION_TAGS or text in PROFESSION_TAGS or text in SPECIAL_RARITY_TAGS:
        return text
    if text in PUBLIC_TRAIT_TAGS:
        return text
    return None


def split_tags(argument: str) -> list[str]:
    """把指令参数按空格 / 逗号 / 顿号拆成标签列表。"""
    return [part for part in re.split(r'[\s,，、]+', str(argument or '').strip()) if part]


def _operator_matches_tag(operator: dict, tag: str) -> bool:
    if tag == '近战位':
        return operator.get('position') == '近战位'
    if tag == '远程位':
        return operator.get('position') == '远程位'
    if tag in PROFESSION_TAGS:
        return operator.get('profession') == PROFESSION_TAGS[tag]
    return tag in (operator.get('tags') or [])


def calculate_recruit(tags: list[str], pool: list[dict] | None = None) -> dict:
    """计算给定公招标签组合可能出现的干员。

    规则：
    - 高级资深干员 → 只匹配 6★；资深干员（不含高级资深）→ 只匹配 5★；
    - 未选高级资深干员时不会出现 6★。
    """
    pool = all_recruit_operators() if pool is None else pool
    tag_set = [tag for tag in tags if tag]
    has_six_tag = '高级资深干员' in tag_set
    has_five_tag = '资深干员' in tag_set

    matched = []
    for operator in pool:
        rarity = int(operator.get('rarity') or 0)
        if has_six_tag:
            if rarity != 6:
                continue
        elif has_five_tag:
            if rarity != 5:
                continue
        elif rarity == 6:
            continue
        if all(_operator_matches_tag(operator, tag) for tag in tag_set if tag not in SPECIAL_RARITY_TAGS):
            matched.append(operator)

    by_rarity: dict[int, list[dict]] = {}
    for operator in matched:
        by_rarity.setdefault(int(operator.get('rarity') or 0), []).append(operator)
    return {'tags': tag_set, 'matched': matched, 'by_rarity': by_rarity}


def format_recruit_result(result: dict) -> str:
    """把公招计算结果格式化成可读文本。"""
    tags = result.get('tags') or []
    lines = [f'【公招计算】标签：{"、".join(tags)}']
    matched = result.get('matched') or []
    if not matched:
        lines.append('没有同时满足这些标签的公招干员（标签可能互相排斥）')
        return '\n'.join(lines)

    by_rarity = result.get('by_rarity') or {}
    rarities = sorted(by_rarity)
    lowest = rarities[0]
    if lowest >= 6:
        lines.append('★ 必出 6★ 干员')
    elif lowest >= 5:
        lines.append('★ 必出 5★ 或以上干员')
    elif lowest >= 4:
        lines.append('必出 4★ 或以上干员')

    if rarities[0] == rarities[-1]:
        lines.append(f'可能星级：{rarities[0]}★（共 {len(matched)} 名）')
    else:
        lines.append(f'可能星级：{rarities[0]}★ ~ {rarities[-1]}★（共 {len(matched)} 名）')

    for rarity in sorted(by_rarity, reverse=True):
        names = [operator['name'] for operator in by_rarity[rarity]]
        if len(names) > 12:
            detail = '、'.join(names[:12]) + f' 等 {len(names)} 名'
        else:
            detail = '、'.join(names)
        lines.append(f'{rarity}★：{detail}')
    return '\n'.join(lines)
