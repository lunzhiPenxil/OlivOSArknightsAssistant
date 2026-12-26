"""抽卡规则单元测试：概率表、6★ 保底、新寻访特惠与 UP 分配。"""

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
    state = gacha.initial_state(pool)
    state['pity_6'] = 98
    state['guarantee_5_remaining'] = 0
    results = gacha.draw(pool, state, 1, FixedRng(0.999))
    assert results[0].rarity == 6
    assert state['pity_6'] == 0
    assert state['total_draws'] == 1


def test_draw_increments_pity_for_low_rarity():
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    state['guarantee_5_remaining'] = 0
    results = gacha.draw(pool, state, 1, FixedRng(0.999))
    assert results[0].rarity == 3
    assert state['pity_6'] == 1


def test_draw_with_non_positive_count_returns_empty():
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    assert gacha.draw(pool, state, 0) == []
    assert state['total_draws'] == 0


def test_newbie_guard_forces_five_star_on_tenth_draw():
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    results = gacha.draw(pool, state, 10, FixedRng(0.999))
    assert [operator.rarity for operator in results] == [3] * 9 + [5]
    assert state['guarantee_5_remaining'] == 0
    assert state['pity_6'] == 10


def test_newbie_guard_is_consumed_by_early_five_star():
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    results = gacha.draw(pool, state, 1, FixedRng(0.05))
    assert results[0].rarity == 5
    assert state['guarantee_5_remaining'] == 0
    later = gacha.draw(pool, state, 10, FixedRng(0.999))
    assert [operator.rarity for operator in later] == [3] * 10


def test_newbie_guard_is_consumed_by_six_star():
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    results = gacha.draw(pool, state, 1, FixedRng(0.01))
    assert results[0].rarity == 6
    assert state['guarantee_5_remaining'] == 0
    assert state['pity_6'] == 0


def test_up_operator_chosen_when_random_hits_up_rate():
    pool = gacha.BUILTIN_POOL
    up_operator = gacha.pick_operator(pool, 6, FixedRng(0.1))
    assert up_operator.is_up
    assert up_operator.rarity == 6
    normal_operator = gacha.pick_operator(pool, 6, FixedRng(0.9))
    assert not normal_operator.is_up


def test_pity_rarity_rates_statistically():
    pool = gacha.BUILTIN_POOL
    rng = random.Random(2026)
    trials = 4000
    six_count = 0
    for _ in range(trials):
        state = gacha.initial_state(pool)
        state['pity_6'] = 60
        state['guarantee_5_remaining'] = 0
        if gacha.draw(pool, state, 1, rng)[0].rarity == 6:
            six_count += 1
    assert 0.20 < six_count / trials < 0.28


def test_normalize_state_respects_pool_change():
    pool = gacha.BUILTIN_POOL
    old_pool_state = {
        'pity_6': 30,
        'total_draws': 100,
        'guarantee_5_remaining': 0,
        'pool_id': 'OLD_POOL',
    }
    migrated = gacha.normalize_state(old_pool_state, pool)
    assert migrated['pity_6'] == 30
    assert migrated['total_draws'] == 100
    assert migrated['guarantee_5_remaining'] == config.newbie_guard_draws
    assert migrated['pool_id'] == pool.pool_id

    same_pool_state = dict(old_pool_state, pool_id=pool.pool_id, guarantee_5_remaining=4)
    kept = gacha.normalize_state(same_pool_state, pool)
    assert kept['guarantee_5_remaining'] == 4


def test_normalize_state_handles_garbage():
    pool = gacha.BUILTIN_POOL
    assert gacha.normalize_state(None, pool) == gacha.initial_state(pool)
    garbage = {'pity_6': 'x', 'total_draws': -5, 'pool_id': 'OLD', 'guarantee_5_remaining': 'x'}
    garbage_result = gacha.normalize_state(garbage, pool)
    assert garbage_result == gacha.initial_state(pool)
    clamped = gacha.normalize_state(
        {'pity_6': 3, 'guarantee_5_remaining': 999, 'pool_id': pool.pool_id},
        pool,
    )
    assert clamped['guarantee_5_remaining'] == config.newbie_guard_draws


def test_format_helpers():
    pool = gacha.BUILTIN_POOL
    up_lines = gacha.format_up_summary(pool)
    assert any('UP 6★' in line for line in up_lines)
    rates_line = gacha.format_rates(0)
    assert '6★ 2%' in rates_line


def test_pool_from_dict_rejects_broken_data():
    with pytest.raises(ValueError):
        gacha.Pool.from_dict({})
    with pytest.raises(ValueError):
        gacha.Pool.from_dict({'pool_id': 'X', 'name': '测试', 'operators': {}})
