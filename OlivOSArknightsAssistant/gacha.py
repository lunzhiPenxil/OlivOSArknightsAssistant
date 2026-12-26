"""
明日方舟标准寻访抽卡核心。

规则（标准寻访）：
- 基础概率：6★ 2% / 5★ 8% / 4★ 50% / 3★ 40%
- 连续 50 次未出 6★ 后，下一次起 6★ 概率每抽 +2%，直至 100%（占用的概率从 3★ 起依次扣减）
- 新寻访特惠：每个卡池前 10 次寻访内必得 1 名 5★ 或以上干员，每池一次
- 出 6★ 后保底计数清零；标准寻访之间共享该计数

只包含纯算法与卡池数据加载，不依赖 OlivOS，便于单元测试。
"""

import json
import random
from dataclasses import dataclass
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


@dataclass
class Pool:
    """一个已解析的卡池。"""

    pool_id: str
    name: str
    rule_type: str
    up: dict[int, UpBucket]
    operators: dict[int, list[Operator]]

    @classmethod
    def from_dict(cls, data: dict) -> 'Pool':
        """从 pool.json 结构构建卡池；数据损坏时抛出 ValueError 由加载方处理。"""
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

        return cls(
            pool_id=str(data['pool_id']),
            name=str(data['name']),
            rule_type=str(data.get('rule_type', '')),
            up=up,
            operators=operators_by_rarity,
        )

    def up_operators(self, rarity: int) -> tuple:
        """返回某个稀有度的 UP 干员列表。"""
        bucket = self.up.get(rarity)
        return bucket.operators if bucket else ()


def _builtin_pool_path() -> Path:
    return Path(__file__).resolve().parent / 'data' / config.builtin_pool_file_name


def load_builtin_pool() -> Pool:
    """加载插件内置卡池数据。

    必须在模块导入阶段调用：OPK 解包目录会在 init 之后被宿主清理，
    提前读进内存后运行期不再依赖插件目录下的文件。
    """
    with _builtin_pool_path().open('r', encoding='utf-8') as file_object:
        return Pool.from_dict(json.load(file_object))


BUILTIN_POOL = load_builtin_pool()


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
    """在指定稀有度内按 UP 规则抽一名干员。"""
    bucket = pool.up.get(rarity)
    if bucket is not None and bucket.operators and rng.random() < bucket.rate:
        return rng.choice(bucket.operators)
    return rng.choice(pool.operators[rarity])


def initial_state(pool: Pool) -> dict:
    """首次抽卡时的用户状态。"""
    return {
        'pity_6': 0,
        'total_draws': 0,
        'guarantee_5_remaining': config.newbie_guard_draws,
        'pool_id': pool.pool_id,
    }


def normalize_state(raw, pool: Pool) -> dict:
    """把数据库里读到的旧状态整理成可用状态。

    - 卡池 ID 变化（卡池更新）时重置新寻访特惠次数，6★ 保底计数跨标准寻访保留。
    - 字段缺失或类型不对时退回初始值。
    """
    state = initial_state(pool)
    if not isinstance(raw, dict):
        return state

    for key in ('pity_6', 'total_draws'):
        try:
            state[key] = max(0, int(raw.get(key, 0)))
        except (TypeError, ValueError):
            state[key] = 0

    same_pool = raw.get('pool_id') == pool.pool_id
    if same_pool:
        try:
            remaining = int(raw.get('guarantee_5_remaining', config.newbie_guard_draws))
        except (TypeError, ValueError):
            remaining = config.newbie_guard_draws
        state['guarantee_5_remaining'] = min(max(remaining, 0), config.newbie_guard_draws)
    return state


def _draw_one(pool: Pool, state: dict, rng) -> Operator:
    rarity = roll_rarity(rng, rarity_rates(state['pity_6']))

    # 新寻访特惠：前 10 抽内必得 5★+，期间出了 5★+ 就用掉这次保底
    guard_remaining = state.get('guarantee_5_remaining', 0)
    if rarity >= 5:
        state['guarantee_5_remaining'] = 0
    elif guard_remaining > 0:
        state['guarantee_5_remaining'] = guard_remaining - 1
        if state['guarantee_5_remaining'] == 0:
            rarity = 5

    operator = pick_operator(pool, rarity, rng)

    if rarity == 6:
        state['pity_6'] = 0
    else:
        state['pity_6'] += 1
    state['total_draws'] = state.get('total_draws', 0) + 1
    return operator


def draw(pool: Pool, state: dict, count: int, rng=None) -> list[Operator]:
    """连续抽 count 次并就地更新 state，返回抽到的干员列表。"""
    if count <= 0:
        return []
    real_rng = rng if rng is not None else random
    return [_draw_one(pool, state, real_rng) for _ in range(count)]


def format_rates(pity_6: int) -> str:
    """把各星级概率格式化成一行文本（用于状态展示）。"""
    rates = rarity_rates(pity_6)
    return f'6★ {rates[6]:.0%} / 5★ {rates[5]:.0%} / 4★ {rates[4]:.0%} / 3★ {rates[3]:.0%}'


def format_up_summary(pool: Pool) -> list[str]:
    """返回当前卡池各稀有度 UP 的展示行。"""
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
