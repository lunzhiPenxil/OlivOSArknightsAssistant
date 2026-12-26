"""理智与合成玉计算（calc）测试。"""

from datetime import datetime

import pytest

import OlivOSArknightsAssistant.calc as calc


def test_format_duration():
    assert calc.format_duration(0) == '0 分钟'
    assert calc.format_duration(59) == '59 分钟'
    assert calc.format_duration(60) == '1 小时 0 分钟'
    assert calc.format_duration(630) == '10 小时 30 分钟'


def test_sanity_plan_counts_down_to_full():
    now = datetime(2026, 12, 27, 10, 0)
    plan = calc.sanity_plan(30, 135, now=now)
    assert plan['missing'] == 105
    assert plan['minutes'] == 630
    assert plan['full'] is False
    assert plan['due'] == datetime(2026, 12, 27, 20, 30)

    text = calc.format_sanity_plan(plan)
    assert '【理智计算】' in text
    assert '当前理智：30 / 135（还差 105 点）' in text
    assert '还需 10 小时 30 分钟（630 分钟）' in text
    assert '预计回满：12-27 20:30' in text


def test_sanity_plan_default_cap_and_custom_cap():
    plan = calc.sanity_plan(100, now=datetime(2026, 1, 1, 0, 0))
    assert plan['cap'] == 135
    assert plan['missing'] == 35
    assert plan['minutes'] == 210

    plan = calc.sanity_plan(0, 200, now=datetime(2026, 1, 1, 0, 0))
    assert plan['missing'] == 200
    assert plan['minutes'] == 1200
    text = calc.format_sanity_plan(plan)
    assert '当前理智：0 / 200（还差 200 点）' in text
    assert '20 小时 0 分钟' in text


def test_sanity_plan_full():
    plan = calc.sanity_plan(135, 135, now=datetime(2026, 1, 1, 0, 0))
    assert plan['full'] is True
    assert plan['minutes'] == 0
    text = calc.format_sanity_plan(plan)
    assert '当前理智：135 / 135，已满' in text
    assert '预计回满' not in text


@pytest.mark.parametrize('current,cap', [(-1, 135), (136, 135), (0, 0), (0, -10)])
def test_sanity_plan_rejects_invalid_values(current, cap):
    with pytest.raises(ValueError):
        calc.sanity_plan(current, cap)


def test_orundum_plan_full_week():
    plan = calc.orundum_plan(7)
    assert plan == {
        'days': 7,
        'weeks': 1,
        'remaining_days': 0,
        'daily': 700,
        'weekly': 500,
        'annihilation': 1800,
        'total': 3000,
        'pulls': 5,
        'remainder': 0,
    }
    text = calc.format_orundum_plan(plan)
    assert '【合成玉计算】7 天' in text
    assert '日常任务：100 × 7 天 = 700' in text
    assert '周常任务：500 × 1 周 = 500' in text
    assert '剿灭作战：1800 × 1 周 = 1800' in text
    assert '合计：3000 合成玉（5 抽）' in text


def test_orundum_plan_partial_week_and_remainder():
    plan = calc.orundum_plan(10)
    assert plan['weeks'] == 1
    assert plan['remaining_days'] == 3
    assert plan['daily'] == 1000
    assert plan['weekly'] == 500
    assert plan['annihilation'] == 1800
    assert plan['total'] == 3300
    assert plan['pulls'] == 5
    assert plan['remainder'] == 300
    text = calc.format_orundum_plan(plan)
    assert '合计：3300 合成玉（5 抽，余 300）' in text


def test_orundum_plan_zero_and_negative():
    plan = calc.orundum_plan(0)
    assert plan['total'] == 0
    assert plan['pulls'] == 0
    text = calc.format_orundum_plan(plan)
    assert '合计：0 合成玉（0 抽）' in text
    with pytest.raises(ValueError):
        calc.orundum_plan(-1)
