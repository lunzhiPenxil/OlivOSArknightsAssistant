"""
明日方舟寻访抽卡核心。

规则（标准寻访）：
- 基础概率：6★ 2% / 5★ 8% / 4★ 50% / 3★ 40%
- 连续 50 次未出 6★ 后，下一次起 6★ 概率每抽 +2%，直至 100%（占用的概率从 3★ 起依次扣减）
- 新寻访特惠：每个卡池前 10 次寻访内必得 1 名 5★ 或以上干员，每池一次
- 出 6★ 后保底计数清零

多卡池与保底分组：
- 标准寻访（NORMAL / SINGLE）共享同一组 6★ 保底计数（跨池继承，出 6★ 重置）；
- 中坚寻访（CLASSIC* / FESCLASSIC）使用独立组；
- 限定寻访、联合行动等其他卡池按 pool_id 独立计数；
- 同一组内切换到不同卡池时保留 6★ 计数，但重置新寻访特惠（每池一次）。

只包含纯算法与卡池数据加载，不依赖 OlivOS，便于单元测试。
"""

import json
import random
import threading
from dataclasses import dataclass, field
from pathlib import Path

from . import config


@dataclass(frozen=True)
class Operator:
    """一名干员。"""

    char_id: str
    name: str
    rarity: int
    profession: str = ''
    is_up: bool = False
    en_name: str = ''
    camp: str = ''
    camp_logo: str = ''


@dataclass(frozen=True)
class UpBucket:
    """某个稀有度的 UP 信息：rate 为 UP 干员合计占该稀有度出率的比例。"""

    rate: float
    operators: tuple


RULE_TYPE_LABELS = {
    'NORMAL': '标准寻访',
    'SINGLE': '标准寻访',
    'DOUBLE': '双 UP 寻访',
    'LIMITED': '限定寻访',
    'CLASSIC': '中坚寻访',
    'CLASSIC_DOUBLE': '中坚寻访',
    'CLASSIC_ATTAIN': '中坚寻访·跨年欢庆',
    'ATTAIN': '跨年欢庆寻访',
    'FESCLASSIC': '中坚寻访·庆典',
    'BACKFLOW': '归航寻访',
    'GACHAWITHSPECIFIED6': '定向甄选',
}


def rule_type_label(rule_type: str) -> str:
    """把卡池规则类型转成中文展示名。"""
    text = str(rule_type or '')
    return RULE_TYPE_LABELS.get(text.upper(), text or '寻访')


@dataclass
class Pool:
    """一个已解析的卡池。"""

    pool_id: str
    name: str
    rule_type: str
    up: dict[int, UpBucket]
    operators: dict[int, list[Operator]]
    open_time: int = 0
    end_time: int = 0
    weight_up: dict[str, int] = field(default_factory=dict)

    @property
    def pity_group(self) -> str:
        """保底分组名：标准寻访共享 'standard'，中坚共享 'classic'，其余按池独立。"""
        rule = self.rule_type.upper()
        if rule in ('NORMAL', 'SINGLE'):
            return 'standard'
        if rule.startswith('CLASSIC') or rule == 'FESCLASSIC':
            return 'classic'
        return f'pool:{self.pool_id}'

    @classmethod
    def from_dict(cls, data: dict) -> 'Pool':
        """从卡池字典构建卡池；数据损坏时抛出 ValueError 由加载方处理。"""
        up: dict[int, UpBucket] = {}
        for rarity_key, bucket in (data.get('up') or {}).items():
            rarity = int(rarity_key)
            operators = tuple(
                Operator(
                    char_id=item['char_id'],
                    name=item['name'],
                    rarity=rarity,
                    profession=item.get('profession', ''),
                    is_up=True,
                    en_name=item.get('en_name', ''),
                    camp=item.get('camp', ''),
                    camp_logo=item.get('camp_logo', ''),
                )
                for item in bucket.get('operators') or []
            )
            up[rarity] = UpBucket(rate=float(bucket.get('rate', 0.0)), operators=operators)

        operators_by_rarity: dict[int, list[Operator]] = {}
        for rarity_key, item_list in (data.get('operators') or {}).items():
            rarity = int(rarity_key)
            operators_by_rarity[rarity] = [
                Operator(
                    char_id=item['char_id'],
                    name=item['name'],
                    rarity=rarity,
                    profession=item.get('profession', ''),
                    is_up=False,
                    en_name=item.get('en_name', ''),
                    camp=item.get('camp', ''),
                    camp_logo=item.get('camp_logo', ''),
                )
                for item in item_list
            ]

        if not (data.get('pool_id') and data.get('name')):
            raise ValueError('卡池数据缺少 pool_id 或 name')
        if not operators_by_rarity.get(3):
            raise ValueError('卡池数据缺少 3★ 常驻干员')

        weight_up: dict[str, int] = {}
        raw_weight_up = data.get('weight_up')
        if isinstance(raw_weight_up, dict):
            for char_id, weight in raw_weight_up.items():
                try:
                    weight_up[str(char_id)] = int(weight)
                except (TypeError, ValueError):
                    continue

        return cls(
            pool_id=str(data['pool_id']),
            name=str(data['name']),
            rule_type=str(data.get('rule_type', '')),
            up=up,
            operators=operators_by_rarity,
            open_time=int(data.get('open_time', 0) or 0),
            end_time=int(data.get('end_time', 0) or 0),
            weight_up=weight_up,
        )

    def up_operators(self, rarity: int) -> tuple:
        """返回某个稀有度的 UP 干员列表。"""
        bucket = self.up.get(rarity)
        return bucket.operators if bucket else ()


# ---------------------------------------------------------------------------
# 卡池注册表（内置数据在模块导入时读入内存，满足 OPK 清理生命周期）
# ---------------------------------------------------------------------------
_POOLS: dict[str, Pool] = {}
_POOL_ORDER: list[str] = []
_registry_lock = threading.RLock()


def _builtin_pools_path() -> Path:
    return Path(__file__).resolve().parent / 'data' / config.builtin_pools_file_name


def parse_pool_payload(payload) -> list[Pool]:
    """把 pools.json 结构（同时兼容旧的单池结构）解析为 Pool 列表。"""
    if isinstance(payload, dict) and isinstance(payload.get('pools'), list):
        pool_dicts = payload['pools']
    elif isinstance(payload, dict) and payload.get('pool_id'):
        pool_dicts = [payload]
    else:
        raise ValueError('卡池数据格式异常')
    pools = [Pool.from_dict(item) for item in pool_dicts]
    if not pools:
        raise ValueError('卡池数据为空')
    return pools


def _install_pools(pools: list[Pool]) -> None:
    with _registry_lock:
        _POOLS.clear()
        _POOL_ORDER.clear()
        for pool in pools:
            if pool.pool_id in _POOLS:
                continue
            _POOLS[pool.pool_id] = pool
            _POOL_ORDER.append(pool.pool_id)


def load_builtin_pools() -> None:
    """加载插件内置卡池数据（必须在模块导入阶段调用）。"""
    with _builtin_pools_path().open('r', encoding='utf-8') as file_object:
        _install_pools(parse_pool_payload(json.load(file_object)))


load_builtin_pools()


def list_pools() -> list[Pool]:
    """按列表顺序返回当前可用卡池。"""
    with _registry_lock:
        return [_POOLS[pool_id] for pool_id in _POOL_ORDER]


def get_pool(pool_id: str | None) -> Pool | None:
    """按 pool_id 查找卡池，找不到返回 None。"""
    if not pool_id:
        return None
    with _registry_lock:
        return _POOLS.get(pool_id)


def default_pool() -> Pool:
    """默认卡池（列表中第一个，通常为当前标准寻访）。"""
    with _registry_lock:
        return _POOLS[_POOL_ORDER[0]]


def replace_pools(pool_dicts: list[dict]) -> list[Pool]:
    """用新数据替换内存中的卡池列表；校验失败抛出 ValueError 且保留原列表。"""
    pools = [Pool.from_dict(item) for item in pool_dicts]
    if not pools:
        raise ValueError('卡池数据为空')
    _install_pools(pools)
    return list_pools()


def apply_pool_payload(payload) -> list[Pool]:
    """按 pools.json 结构解析并替换内存卡池列表（校验失败保留原列表）。"""
    pools = parse_pool_payload(payload)
    _install_pools(pools)
    return list_pools()


# 兼容旧代码/测试的默认池引用（指向当前默认卡池）
BUILTIN_POOL = default_pool()


def six_star_rate(pity_6: int) -> float:
    """根据连续未出 6★ 次数计算下一抽的 6★ 概率。"""
    if pity_6 < config.pity_start:
        return config.base_six_rate
    rate = config.base_six_rate + config.pity_step * (pity_6 - config.pity_start + 1)
    return min(round(rate, 10), 1.0)


def rarity_rates(pity_6: int) -> dict[int, float]:
    """返回各星级概率；6★ 提升占用的概率从 3★ 起依次扣减。"""
    rate_6 = six_star_rate(pity_6)
    extra = round(rate_6 - config.base_six_rate, 10)
    rates = {
        6: rate_6,
        5: config.base_five_rate,
        4: config.base_four_rate,
        3: config.base_three_rate,
    }
    for rarity in (3, 4, 5):
        if extra <= 0:
            break
        cut = min(extra, rates[rarity])
        rates[rarity] = round(rates[rarity] - cut, 10)
        extra = round(extra - cut, 10)
    return rates


def roll_rarity(rng, rates: dict[int, float]) -> int:
    """按概率表随机一个星级（从 6★ 到 3★ 累加）。"""
    point = rng.random()
    cumulative = 0.0
    for rarity in (6, 5, 4, 3):
        cumulative += rates[rarity]
        if point < cumulative:
            return rarity
    return 3


def pick_operator(pool: Pool, rarity: int, rng) -> Operator:
    """在指定稀有度内按 UP 规则与加权干员抽取一名干员。"""
    bucket = pool.up.get(rarity)
    if bucket is not None and bucket.operators and rng.random() < bucket.rate:
        return rng.choice(bucket.operators)
    candidates = pool.operators[rarity]
    if pool.weight_up:
        # 限定池等有「权重上升」干员：默认权重 100，weight_up 中的干员按给定权重（如 500 = 5 倍）
        weights = [pool.weight_up.get(operator.char_id, 100) for operator in candidates]
        if any(weight != 100 for weight in weights):
            total = sum(weights)
            point = rng.random() * total
            cumulative = 0
            for operator, weight in zip(candidates, weights, strict=True):
                cumulative += weight
                if point < cumulative:
                    return operator
            return candidates[-1]
    return rng.choice(candidates)


def initial_state(pool: Pool) -> dict:
    """首次抽卡时的用户状态。"""
    return {
        'selected_pool_id': pool.pool_id,
        'total_draws': 0,
        'pity_groups': {},
    }


def get_pity_group(state: dict, pool: Pool) -> dict:
    """取得（按需初始化/切换）当前卡池所属保底分组的计数。

    同组内切换到另一个卡池时保留 6★ 保底计数，重置新寻访特惠（每池一次）。
    """
    groups = state.setdefault('pity_groups', {})
    group_name = pool.pity_group
    group = groups.get(group_name)
    if not isinstance(group, dict):
        group = {}
        groups[group_name] = group

    if group.get('pool_id') != pool.pool_id:
        group['pool_id'] = pool.pool_id
        group['guarantee_5_remaining'] = config.newbie_guard_draws

    try:
        group['pity_6'] = max(0, int(group.get('pity_6', 0)))
    except (TypeError, ValueError):
        group['pity_6'] = 0
    try:
        remaining = int(group.get('guarantee_5_remaining', config.newbie_guard_draws))
    except (TypeError, ValueError):
        remaining = config.newbie_guard_draws
    group['guarantee_5_remaining'] = min(max(remaining, 0), config.newbie_guard_draws)
    group['pool_id'] = pool.pool_id
    return group


def normalize_state(raw, pool: Pool) -> dict:
    """把数据库里读到的旧/新格式状态整理成可用状态。"""
    state = initial_state(pool)
    if not isinstance(raw, dict):
        return state

    if 'pity_groups' not in raw and ('pity_6' in raw or 'pool_id' in raw or 'guarantee_5_remaining' in raw):
        # 旧版单池状态迁移到当前默认池所属保底分组
        legacy_group: dict = {'pool_id': pool.pool_id}
        try:
            legacy_group['pity_6'] = max(0, int(raw.get('pity_6', 0)))
        except (TypeError, ValueError):
            legacy_group['pity_6'] = 0
        try:
            remaining = int(raw.get('guarantee_5_remaining', config.newbie_guard_draws))
        except (TypeError, ValueError):
            remaining = config.newbie_guard_draws
        legacy_group['guarantee_5_remaining'] = min(max(remaining, 0), config.newbie_guard_draws)
        selected = raw.get('pool_id')
        if not isinstance(selected, str) or not selected:
            selected = pool.pool_id
        try:
            total_draws = max(0, int(raw.get('total_draws', 0)))
        except (TypeError, ValueError):
            total_draws = 0
        raw = {
            'selected_pool_id': selected,
            'total_draws': total_draws,
            'pity_groups': {pool.pity_group: legacy_group},
        }

    selected = raw.get('selected_pool_id')
    if isinstance(selected, str) and selected:
        state['selected_pool_id'] = selected
    try:
        state['total_draws'] = max(0, int(raw.get('total_draws', 0)))
    except (TypeError, ValueError):
        state['total_draws'] = 0

    groups_raw = raw.get('pity_groups')
    if isinstance(groups_raw, dict):
        for group_name, group in groups_raw.items():
            if not isinstance(group_name, str) or not isinstance(group, dict):
                continue
            cleaned: dict = {}
            try:
                cleaned['pity_6'] = max(0, int(group.get('pity_6', 0)))
            except (TypeError, ValueError):
                cleaned['pity_6'] = 0
            try:
                remaining = int(group.get('guarantee_5_remaining', config.newbie_guard_draws))
            except (TypeError, ValueError):
                remaining = config.newbie_guard_draws
            cleaned['guarantee_5_remaining'] = min(max(remaining, 0), config.newbie_guard_draws)
            group_pool_id = group.get('pool_id')
            if isinstance(group_pool_id, str):
                cleaned['pool_id'] = group_pool_id
            state['pity_groups'][group_name] = cleaned
    return state


def _draw_one(pool: Pool, group: dict, rng) -> Operator:
    rarity = roll_rarity(rng, rarity_rates(group['pity_6']))

    # 新寻访特惠：前 10 抽内必得 5★+，期间出了 5★+ 就用掉这次保底
    guard_remaining = group.get('guarantee_5_remaining', 0)
    if rarity >= 5:
        group['guarantee_5_remaining'] = 0
    elif guard_remaining > 0:
        group['guarantee_5_remaining'] = guard_remaining - 1
        if group['guarantee_5_remaining'] == 0:
            rarity = 5

    operator = pick_operator(pool, rarity, rng)

    if rarity == 6:
        group['pity_6'] = 0
    else:
        group['pity_6'] += 1
    return operator


def draw(pool: Pool, state: dict, count: int, rng=None) -> list[Operator]:
    """连续抽 count 次并就地更新 state，返回抽到的干员列表。"""
    if count <= 0:
        return []
    real_rng = rng if rng is not None else random
    group = get_pity_group(state, pool)
    results = [_draw_one(pool, group, real_rng) for _ in range(count)]
    try:
        state['total_draws'] = max(0, int(state.get('total_draws', 0))) + count
    except (TypeError, ValueError):
        state['total_draws'] = count
    return results


def format_rates(pity_6: int) -> str:
    """把各星级概率格式化成一行文本（用于状态展示）。"""
    rates = rarity_rates(pity_6)
    return f'6★ {rates[6]:.0%} / 5★ {rates[5]:.0%} / 4★ {rates[4]:.0%} / 3★ {rates[3]:.0%}'


def format_up_summary(pool: Pool) -> list[str]:
    """返回指定卡池各稀有度 UP 的展示行。"""
    lines: list[str] = []
    for rarity in sorted(pool.up, reverse=True):
        bucket = pool.up[rarity]
        if not bucket.operators:
            continue
        names = '、'.join(operator.name for operator in bucket.operators)
        per_operator = bucket.rate / len(bucket.operators)
        if len(bucket.operators) > 1:
            detail = f'各占{rarity}★ {per_operator:.0%}'
        else:
            detail = f'占{rarity}★ {bucket.rate:.0%}'
        lines.append(f'UP {rarity}★：{names}（{detail}）')
    return lines
