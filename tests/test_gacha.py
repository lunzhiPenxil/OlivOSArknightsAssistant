"""抽卡规则单元测试：概率表、6★ 保底、新寻访特惠、UP 分配与多卡池保底分组。"""

import random

import pytest

import OlivOSArknightsAssistant.config as config
import OlivOSArknightsAssistant.gacha as gacha


class FixedRng:
    """random() 恒为固定值，choice() 返回列表第一项。"""

    def __init__(self, value):
        self.value = value

    def random(self):
        return self.value

    def choice(self, sequence):
        return sequence[0]


class SeqRng:
    """random() 按给定序列依次返回，choice() 返回列表第一项。"""

    def __init__(self, values):
        self.values = list(values)
        self.index = 0

    def random(self):
        value = self.values[self.index % len(self.values)]
        self.index += 1
        return value

    def choice(self, sequence):
        return sequence[0]


def _make_pool(pool_id, rule_type, up6=(), operators6=(), operators3=()):
    """构造一个最小卡池词典用于测试。"""
    operators3 = operators3 or [{'char_id': 'char_3a', 'name': '三星甲'}]
    data = {
        'pool_id': pool_id,
        'name': pool_id,
        'rule_type': rule_type,
        'operators': {'3': list(operators3)},
    }
    if operators6:
        data['operators']['6'] = list(operators6)
    if up6:
        data['up'] = {'6': {'rate': 0.5, 'operators': list(up6)}}
    return gacha.Pool.from_dict(data)


def _state_with_pity(pool, pity_6=0, guarantee=0):
    state = gacha.initial_state(pool)
    group = gacha.get_pity_group(state, pool)
    group['pity_6'] = pity_6
    group['guarantee_5_remaining'] = guarantee
    return state, group


def test_builtin_pool_data_is_complete():
    pool = gacha.BUILTIN_POOL
    assert pool.pool_id
    assert pool.name
    assert pool.up_operators(6)
    assert pool.up_operators(5)
    assert pool.operators[3]
    assert pool.operators[6]

    up_ids = {operator.char_id for rarity in pool.up for operator in pool.up[rarity].operators}
    normal_ids = {operator.char_id for rarity in pool.operators for operator in pool.operators[rarity]}
    assert not (up_ids & normal_ids)
    for rarity, operators in pool.operators.items():
        assert operators
        assert all(operator.rarity == rarity for operator in operators)
        assert all(not operator.is_up for operator in operators)
    for rarity, bucket in pool.up.items():
        assert all(operator.is_up for operator in bucket.operators)
        assert all(operator.rarity == rarity for operator in bucket.operators)


def test_builtin_pool_registry_lists_multiple_pools():
    pools = gacha.list_pools()
    assert len(pools) >= 1
    assert pools[0].rule_type in ('NORMAL', 'SINGLE')
    assert gacha.default_pool().pool_id == pools[0].pool_id
    for pool in pools:
        assert pool.pool_id and pool.name
        assert pool.operators.get(3)
        assert pool.pity_group
        assert gacha.get_pool(pool.pool_id) is pool
    assert gacha.get_pool('NOT_EXIST') is None
    assert gacha.get_pool('') is None


def test_builtin_pool_operators_have_scene_metadata():
    pool = gacha.BUILTIN_POOL
    operators = [operator for rarity in pool.operators for operator in pool.operators[rarity]]
    for rarity in pool.up:
        operators.extend(pool.up_operators(rarity))
    assert operators
    for operator in operators:
        assert operator.en_name
        assert operator.camp
        assert operator.camp_logo


def test_base_rates_sum_to_one():
    rates = gacha.rarity_rates(0)
    assert rates == {6: 0.02, 5: 0.08, 4: 0.5, 3: 0.4}
    assert sum(rates.values()) == pytest.approx(1.0)


def test_pity_progression():
    assert gacha.six_star_rate(0) == 0.02
    assert gacha.six_star_rate(49) == 0.02
    assert gacha.six_star_rate(50) == 0.04
    assert gacha.six_star_rate(51) == 0.06
    assert gacha.six_star_rate(98) == 1.0
    assert gacha.six_star_rate(200) == 1.0
    assert gacha.rarity_rates(50) == {6: 0.04, 5: 0.08, 4: 0.5, 3: 0.38}
    rates_98 = gacha.rarity_rates(98)
    assert rates_98[6] == 1.0
    assert sum(rates_98.values()) == pytest.approx(1.0)


def test_rates_stay_normalized_during_pity_ramp():
    for pity in range(0, 120):
        rates = gacha.rarity_rates(pity)
        assert sum(rates.values()) == pytest.approx(1.0)
        assert all(value >= 0 for value in rates.values())
        assert rates[6] == gacha.six_star_rate(pity)


def test_draw_guarantees_six_star_at_hard_pity():
    pool = gacha.BUILTIN_POOL
    state, group = _state_with_pity(pool, pity_6=98, guarantee=0)
    results = gacha.draw(pool, state, 1, FixedRng(0.999))
    assert results[0].rarity == 6
    assert group['pity_6'] == 0
    assert state['total_draws'] == 1


def test_draw_increments_pity_for_low_rarity():
    pool = gacha.BUILTIN_POOL
    state, group = _state_with_pity(pool, pity_6=0, guarantee=0)
    results = gacha.draw(pool, state, 1, FixedRng(0.999))
    assert results[0].rarity == 3
    assert group['pity_6'] == 1


def test_draw_with_non_positive_count_returns_empty():
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    assert gacha.draw(pool, state, 0) == []
    assert state['total_draws'] == 0


def test_newbie_guard_forces_five_star_on_tenth_draw():
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    results = gacha.draw(pool, state, 10, FixedRng(0.999))
    group = gacha.get_pity_group(state, pool)
    assert [operator.rarity for operator in results] == [3] * 9 + [5]
    assert group['guarantee_5_remaining'] == 0
    assert group['pity_6'] == 10


def test_newbie_guard_is_consumed_by_early_five_star():
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    results = gacha.draw(pool, state, 1, FixedRng(0.05))
    group = gacha.get_pity_group(state, pool)
    assert results[0].rarity == 5
    assert group['guarantee_5_remaining'] == 0
    later = gacha.draw(pool, state, 10, FixedRng(0.999))
    assert [operator.rarity for operator in later] == [3] * 10


def test_newbie_guard_is_consumed_by_six_star():
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    results = gacha.draw(pool, state, 1, FixedRng(0.01))
    group = gacha.get_pity_group(state, pool)
    assert results[0].rarity == 6
    assert group['guarantee_5_remaining'] == 0
    assert group['pity_6'] == 0


def test_up_operator_chosen_when_random_hits_up_rate():
    pool = gacha.BUILTIN_POOL
    up_operator = gacha.pick_operator(pool, 6, FixedRng(0.1))
    assert up_operator.is_up
    assert up_operator.rarity == 6
    normal_operator = gacha.pick_operator(pool, 6, FixedRng(0.9))
    assert not normal_operator.is_up


def test_weighted_operator_pick():
    pool = gacha.Pool.from_dict({
        'pool_id': 'W',
        'name': '加权池',
        'rule_type': 'LIMITED',
        'up': {'6': {'rate': 0.7, 'operators': [{'char_id': 'char_up', 'name': 'UP六星'}]}},
        'operators': {
            '6': [
                {'char_id': 'char_a', 'name': '六星甲'},
                {'char_id': 'char_b', 'name': '六星乙'},
            ],
            '3': [{'char_id': 'char_3a', 'name': '三星甲'}],
        },
        'weight_up': {'char_b': 500},
    })
    # 第一次 random 0.8 跳过 UP (0.8 >= 0.7)，第二次 0.05 → 点 30 < 100 → char_a
    low = gacha.pick_operator(pool, 6, SeqRng([0.8, 0.05]))
    assert low.char_id == 'char_a'
    # 第二次 0.95 → 点 570 > 100 → char_b（权重 500）
    high = gacha.pick_operator(pool, 6, SeqRng([0.8, 0.95]))
    assert high.char_id == 'char_b'


def test_pity_rarity_rates_statistically():
    pool = gacha.BUILTIN_POOL
    rng = random.Random(2026)
    trials = 4000
    six_count = 0
    for _ in range(trials):
        state, group = _state_with_pity(pool, pity_6=60, guarantee=0)
        if gacha.draw(pool, state, 1, rng)[0].rarity == 6:
            six_count += 1
    assert 0.20 < six_count / trials < 0.28


def test_pity_group_shared_between_standard_pools():
    pool_a = _make_pool('NORM_A', 'SINGLE')
    pool_b = _make_pool('NORM_B', 'NORMAL')
    assert pool_a.pity_group == 'standard'
    assert pool_b.pity_group == 'standard'

    state = gacha.initial_state(pool_a)
    group = gacha.get_pity_group(state, pool_a)
    group['pity_6'] = 30
    group['guarantee_5_remaining'] = 3

    # 同组换池：保留 6★ 保底计数，重置新寻访特惠（每池一次）
    switched = gacha.get_pity_group(state, pool_b)
    assert switched is group
    assert switched['pity_6'] == 30
    assert switched['guarantee_5_remaining'] == config.newbie_guard_draws
    assert switched['pool_id'] == pool_b.pool_id


def test_pity_group_independent_for_classic_and_limited():
    classic = _make_pool('CLASSIC_A', 'CLASSIC_DOUBLE')
    classic_other = _make_pool('CLASSIC_B', 'CLASSIC_ATTAIN')
    limited_a = _make_pool('LIM_A', 'LIMITED')
    limited_b = _make_pool('LIM_B', 'LIMITED')
    assert classic.pity_group == classic_other.pity_group == 'classic'
    assert limited_a.pity_group == 'pool:LIM_A'
    assert limited_b.pity_group == 'pool:LIM_B'

    state = gacha.initial_state(limited_a)
    g = gacha.get_pity_group(state, limited_a)
    g['pity_6'] = 20
    g_lim_b = gacha.get_pity_group(state, limited_b)
    assert g_lim_b['pity_6'] == 0
    g_classic = gacha.get_pity_group(state, classic)
    assert g_classic['pity_6'] == 0


def test_normalize_state_migrates_legacy_single_pool_state():
    pool = gacha.BUILTIN_POOL
    legacy = {
        'pity_6': 30,
        'total_draws': 100,
        'guarantee_5_remaining': 4,
        'pool_id': 'OLD_POOL',
    }
    migrated = gacha.normalize_state(legacy, pool)
    assert migrated['selected_pool_id'] == 'OLD_POOL'
    assert migrated['total_draws'] == 100
    group = migrated['pity_groups'][pool.pity_group]
    assert group['pity_6'] == 30
    assert group['guarantee_5_remaining'] == 4
    assert group['pool_id'] == pool.pool_id


def test_normalize_state_keeps_new_format():
    pool = gacha.BUILTIN_POOL
    raw = {
        'selected_pool_id': 'SOME_POOL',
        'total_draws': 12,
        'pity_groups': {
            pool.pity_group: {'pity_6': 4, 'guarantee_5_remaining': 7, 'pool_id': pool.pool_id},
            'bad_group': 'not-a-dict',
        },
    }
    normalized = gacha.normalize_state(raw, pool)
    assert normalized['selected_pool_id'] == 'SOME_POOL'
    assert normalized['total_draws'] == 12
    assert normalized['pity_groups'][pool.pity_group] == {
        'pity_6': 4,
        'guarantee_5_remaining': 7,
        'pool_id': pool.pool_id,
    }
    assert 'bad_group' not in normalized['pity_groups']


def test_normalize_state_handles_garbage():
    pool = gacha.BUILTIN_POOL
    assert gacha.normalize_state(None, pool) == gacha.initial_state(pool)
    garbage = {'pity_6': 'x', 'total_draws': -5, 'pool_id': 'OLD', 'guarantee_5_remaining': 'x'}
    garbage_result = gacha.normalize_state(garbage, pool)
    group = garbage_result['pity_groups'][pool.pity_group]
    assert group['pity_6'] == 0
    assert group['guarantee_5_remaining'] == config.newbie_guard_draws
    assert garbage_result['total_draws'] == 0
    clamped = gacha.normalize_state({'guarantee_5_remaining': 999, 'pool_id': pool.pool_id}, pool)
    assert clamped['pity_groups'][pool.pity_group]['guarantee_5_remaining'] == config.newbie_guard_draws


def test_format_helpers_and_rule_labels():
    pool = gacha.BUILTIN_POOL
    up_lines = gacha.format_up_summary(pool)
    assert any('UP 6★' in line for line in up_lines)
    rates_line = gacha.format_rates(0)
    assert '6★ 2%' in rates_line
    assert gacha.rule_type_label('SINGLE') == '标准寻访'
    assert gacha.rule_type_label('LIMITED') == '限定寻访'
    assert gacha.rule_type_label('SOMETHING') == 'SOMETHING'
    assert gacha.rule_type_label('') == '寻访'


def test_pool_from_dict_rejects_broken_data():
    with pytest.raises(ValueError):
        gacha.Pool.from_dict({})
    with pytest.raises(ValueError):
        gacha.Pool.from_dict({'pool_id': 'X', 'name': '测试', 'operators': {}})


def test_replace_and_restore_pools():
    original = gacha.list_pools()
    try:
        payload = {
            'pools': [
                {
                    'pool_id': 'TEST_NEW',
                    'name': '测试新池',
                    'rule_type': 'SINGLE',
                    'operators': {'3': [{'char_id': 'char_x', 'name': '甲'}]},
                }
            ]
        }
        pools = gacha.apply_pool_payload(payload)
        assert [pool.pool_id for pool in pools] == ['TEST_NEW']
        assert gacha.default_pool().pool_id == 'TEST_NEW'
        with pytest.raises(ValueError):
            gacha.apply_pool_payload({'pools': []})
        with pytest.raises(ValueError):
            gacha.replace_pools([{'bad': 1}])
        assert gacha.default_pool().pool_id == 'TEST_NEW'
    finally:
        gacha.load_builtin_pools()
    assert [pool.pool_id for pool in gacha.list_pools()] == [pool.pool_id for pool in original]
