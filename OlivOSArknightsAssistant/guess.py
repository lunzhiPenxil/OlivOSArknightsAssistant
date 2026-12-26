"""猜干员小游戏逻辑（纯函数，便于测试）。"""

import random
import time

from . import operators

HINT_LIMIT = 3
GUESS_HISTORY_LIMIT = 10


def choose_operator(rng=None) -> dict:
    """随机选择一名干员作为谜底。"""
    chooser = random if rng is None else rng
    return chooser.choice(list(operators.get_operators().values()))


def start_game(rng=None) -> dict:
    """开始新的一局，返回初始会话状态。"""
    operator = choose_operator(rng)
    return {
        'char_id': operator['char_id'],
        'guesses': 0,
        'hints': 0,
        'guessed_ids': [],
        'started_ts': int(time.time()),
    }


def normalize_state(raw) -> dict | None:
    """校验并规范化会话状态；无效时返回 None。"""
    if not isinstance(raw, dict):
        return None
    char_id = raw.get('char_id')
    if not isinstance(char_id, str) or not char_id:
        return None
    if operators.get_operator(char_id) is None:
        return None
    try:
        guesses = max(0, int(raw.get('guesses') or 0))
    except (TypeError, ValueError):
        guesses = 0
    try:
        hints = min(HINT_LIMIT, max(0, int(raw.get('hints') or 0)))
    except (TypeError, ValueError):
        hints = 0
    try:
        started_ts = int(raw.get('started_ts') or 0)
    except (TypeError, ValueError):
        started_ts = 0
    guessed_ids: list[str] = []
    raw_guessed_ids = raw.get('guessed_ids')
    if isinstance(raw_guessed_ids, (list, tuple)):
        for item in raw_guessed_ids:
            text = str(item or '').strip()
            if text and text not in guessed_ids:
                guessed_ids.append(text)
    guessed_ids = guessed_ids[-GUESS_HISTORY_LIMIT:]
    return {
        'char_id': char_id,
        'guesses': guesses,
        'hints': hints,
        'guessed_ids': guessed_ids,
        'started_ts': started_ts,
    }


def _short(text, limit: int) -> str:
    value = str(text or '')
    if len(value) <= limit:
        return value
    return value[: limit - 1] + '…'


def format_initial_hint(operator: dict) -> str:
    """开局提示：星级 + 职业（含子职业）。"""
    stars = '★' * int(operator.get('rarity') or 0)
    profession = str(operator.get('profession') or '')
    sub_profession = str(operator.get('sub_profession') or '')
    profession_text = f'{profession}·{sub_profession}' if sub_profession else profession
    return f'提示：{stars} {profession_text}'


def hint_list(operator: dict) -> list[str]:
    """按顺序返回可用的 3 条额外提示。"""
    sub_profession = operator.get('sub_profession') or '未知'
    camp = operator.get('camp') or '未知'
    position = operator.get('position') or '未知'
    trait = _short(operator.get('trait') or '无', 60)
    name = str(operator.get('name') or '')
    masked = name[0] + '○' * (len(name) - 1) if name else '？？'
    return [
        f'子职业：{sub_profession} · 阵营：{camp} · 位置：{position}',
        f'特性：{trait}',
        f'名称：{masked}（{len(name)} 个字）',
    ]


def check_guess(operator: dict, answer_text: str) -> bool:
    """判断猜测文本是否与干员中文名、英文名或 ID 完全一致。"""
    text = str(answer_text or '').strip()
    if not text:
        return False
    folded = text.casefold()
    candidates = {
        str(operator.get('name') or '').casefold(),
        str(operator.get('en_name') or '').casefold(),
        str(operator.get('char_id') or '').casefold(),
    }
    candidates.discard('')
    return folded in candidates


def identify_operator(text: str) -> dict | None:
    """按名称/英文名/ID 精确识别用户猜的干员（用于给出对比反馈）。"""
    raw = str(text or '').strip()
    if not raw:
        return None
    folded = raw.casefold()
    for operator in operators.get_operators().values():
        if (
            operator['name'].casefold() == folded
            or (operator.get('en_name') or '').casefold() == folded
            or operator['char_id'].casefold() == folded
        ):
            return operator
    return None


def _stat_value(operator: dict, key: str) -> int:
    stats = operator.get('stats') if isinstance(operator.get('stats'), dict) else {}
    try:
        return int(stats.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def compare_guess(answer: dict, guessed: dict) -> str:
    """比较错误猜测与答案的星级、伤害、血量、职业、位置与阵营。"""
    bits = []
    if int(guessed.get('rarity') or 0) > int(answer.get('rarity') or 0):
        bits.append('答案星级更低')
    elif int(guessed.get('rarity') or 0) < int(answer.get('rarity') or 0):
        bits.append('答案星级更高')
    else:
        bits.append('星级相同')
    guessed_atk = _stat_value(guessed, 'atk')
    answer_atk = _stat_value(answer, 'atk')
    if guessed_atk > answer_atk:
        bits.append('答案伤害更低')
    elif guessed_atk < answer_atk:
        bits.append('答案伤害更高')
    else:
        bits.append('伤害相同')
    guessed_hp = _stat_value(guessed, 'hp')
    answer_hp = _stat_value(answer, 'hp')
    if guessed_hp > answer_hp:
        bits.append('答案血量更低')
    elif guessed_hp < answer_hp:
        bits.append('答案血量更高')
    else:
        bits.append('血量相同')
    if guessed.get('profession') == answer.get('profession'):
        bits.append('职业相同')
    else:
        bits.append('职业不同')
    if guessed.get('position') and answer.get('position'):
        bits.append('位置相同' if guessed.get('position') == answer.get('position') else '位置不同')
    if guessed.get('camp') and answer.get('camp'):
        bits.append('阵营相同' if guessed.get('camp') == answer.get('camp') else '阵营不同')
    guessed_name = guessed.get('name') or guessed.get('char_id') or '未知'
    return f'不是【{guessed_name}】：' + '，'.join(bits)
