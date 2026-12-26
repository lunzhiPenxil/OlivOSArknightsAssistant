"""干员数据查询与公招标签计算（operators）测试。"""

import json
from pathlib import Path

import pytest

import OlivOSArknightsAssistant.config as config
import OlivOSArknightsAssistant.operators as operators

REPO_ROOT = Path(__file__).resolve().parents[1]
OPERATORS_FILE = REPO_ROOT / 'OlivOSArknightsAssistant' / 'data' / config.builtin_operators_file_name


def test_builtin_operators_data_is_complete():
    payload = json.loads(OPERATORS_FILE.read_text(encoding='utf-8'))
    entries = payload['operators']
    assert payload['version'] == 2
    # 数据由 CI 定期从上游重建，干员总数与公招池名单会随游戏更新变化
    assert len(entries) >= 400
    recruit_count = sum(1 for entry in entries.values() if entry['recruit'])
    assert 100 <= recruit_count < len(entries)

    amiya = operators.find_operators('阿米娅')[0]
    assert amiya['rarity'] == 5
    assert amiya['profession'] == '术师'
    assert amiya['sub_profession']
    assert amiya['camp'] == '罗德岛'
    assert amiya['trait']
    assert amiya['stats']['hp'] > 0
    assert len(amiya['skills']) >= 1
    assert amiya['skills'][0]['name']
    assert amiya['skills'][0]['description']
    assert [entry['stage'] for entry in amiya['materials']['elite']] == [1, 2]
    assert amiya['materials']['skill_levels']
    assert 'icon_id' in amiya['materials']['skill_levels'][0]
    assert amiya['materials']['skill_levels'][0]['icon_id']
    assert len(amiya['skills'][0]['mastery']) == 3
    assert amiya['skills'][0]['mastery'][0]


def test_operator_text_has_no_game_markup():
    for operator in operators.get_operators().values():
        for field in ('trait', 'obtain', 'usage'):
            text = operator.get(field) or ''
            assert '<@' not in text
            assert '</>' not in text
            assert '{' not in text and '}' not in text
        for skill in operator.get('skills') or []:
            assert '{' not in (skill.get('description') or '')
            assert '{' not in (skill.get('name') or '')


def test_get_operator_by_id():
    operator = operators.get_operator('char_002_amiya')
    assert operator is not None
    assert operator['name'] == '阿米娅'
    assert operators.get_operator('char_missing') is None


def test_apply_operator_payload_and_metadata():
    entry = {'char_id': 'char_x', 'name': '测试干员', 'rarity': 3}
    try:
        entries = operators.apply_operator_payload({
            'version': 1,
            'generated_at': 123,
            'source': 'test-source',
            'operators': {'char_x': entry},
        })
        assert set(entries) == {'char_x'}
        assert operators.get_operators() == {'char_x': entry}
        assert operators.operator_data_generated_at() == 123
        info = operators.operator_data_info()
        assert info == {'generated_at': 123, 'source': 'test-source', 'version': 1, 'builtin': False}
        assert operators.operator_data_version() == 1

        operators.apply_operator_payload({'generated_at': 'bad', 'operators': {'char_x': entry}})
        assert operators.operator_data_generated_at() == 0

        with pytest.raises(ValueError):
            operators.apply_operator_payload(None)
        with pytest.raises(ValueError):
            operators.apply_operator_payload({'operators': {}})
        with pytest.raises(ValueError):
            operators.apply_operator_payload({'operators': {'char_x': {**entry, 'char_id': 'other'}}})
        with pytest.raises(ValueError):
            operators.apply_operator_payload({'operators': {'char_x': {**entry, 'name': ''}}})
        with pytest.raises(ValueError):
            operators.apply_operator_payload({'operators': {'char_x': {**entry, 'rarity': 0}}})
    finally:
        operators.load_builtin_operators()
    assert operators.operator_data_info()['builtin'] is True
    assert operators.operator_data_version() == 2
    assert len(operators.get_operators()) >= 400


def test_load_builtin_operators_errors():
    original_text = operators._RAW_TEXT
    try:
        operators._RAW_TEXT = ''
        operators._OPERATORS = None
        assert operators.operator_data_generated_at() == 0
        assert operators.has_operator_data() is False
        with pytest.raises(operators.OperatorDataUnavailable):
            operators.get_operators()
        with pytest.raises(ValueError):
            operators.load_builtin_operators()
        operators._RAW_TEXT = '{bad json'
        assert operators.operator_data_generated_at() == 0
        assert operators.has_operator_data() is False
        with pytest.raises(ValueError):
            operators.load_builtin_operators()
    finally:
        operators._RAW_TEXT = original_text
        operators._OPERATORS = None
        operators.load_builtin_operators()
    assert operators.has_operator_data() is True


def test_find_operators_exact_and_casefold():
    assert [item['name'] for item in operators.find_operators('银灰')] == ['银灰']
    assert [item['name'] for item in operators.find_operators('SilverAsh')] == ['银灰']
    assert [item['name'] for item in operators.find_operators('silverash')] == ['银灰']
    assert [item['name'] for item in operators.find_operators('char_172_svrash')] == ['银灰']


def test_find_operators_returns_multiple_matches():
    matches = operators.find_operators('凯尔')
    names = [item['name'] for item in matches]
    assert '凯尔希' in names
    assert len(names) > 1
    assert all('凯尔' in name for name in names)


def test_find_operators_empty_or_missing():
    assert operators.find_operators('') == []
    assert operators.find_operators('   ') == []
    assert operators.find_operators('绝对不存在的干员名') == []


def test_format_operator_contains_sections():
    operator = operators.find_operators('阿米娅')[0]
    text = operators.format_operator(operator)
    assert text.startswith('【阿米娅】★★★★★ 术师')
    assert '英文名：Amiya' in text
    assert '阵营：罗德岛' in text
    assert '特性：' in text
    assert '满级属性：' in text
    assert '天赋：' in text
    assert '技能：' in text
    assert '公开招募可出' not in text


def test_format_operator_handles_sparse_operator_and_truncation():
    operator = {
        'name': '测试干员',
        'rarity': 4,
        'profession': '近卫',
        'sub_profession': '',
        'en_name': '',
        'camp': '',
        'position': '',
        'trait': '甲' * 120,
        'obtain': '测试途径',
        'recruit': True,
        'stats': {'hp': 100, 'atk': 50, 'def': 20, 'res': '未知', 'cost': 12, 'block': 2},
        'talents': [{'name': '', 'description': '乙' * 120}],
        'skills': [
            {
                'name': '技能甲',
                'description': '丙' * 140,
                'sp_cost': 0,
                'init_sp': 0,
                'duration': 12.5,
            }
        ],
    }
    text = operators.format_operator(operator)
    assert '【测试干员】★★★★ 近卫' in text
    assert '英文名' not in text
    assert '特性：' + '甲' * 99 + '…' in text
    assert '（公开招募可出）' in text
    assert '法抗 未知' in text
    assert '1. 天赋1：' in text
    assert '1. 技能甲（持续 12.5 秒）：' in text
    assert '消耗' not in text


def test_format_materials_contains_sections():
    operator = operators.find_operators('阿米娅')[0]
    text = operators.format_materials(operator)
    assert text.startswith('【阿米娅 · 培养材料】★★★★★ 术师')
    assert '精英一：' in text
    assert '精英二：' in text
    assert '技能 1→7 级：' in text
    assert '×' in text
    assert '技能1 ' in text
    assert '专精一：' in text
    assert '专精三：' in text


def test_format_materials_handles_missing_data_and_partial_mastery():
    operator = {'name': '测试干员', 'rarity': 1, 'profession': '近卫'}
    text = operators.format_materials(operator)
    assert '【测试干员 · 培养材料】★ 近卫' in text
    assert '精英化：无' in text
    assert '技能 1→7 级：无' in text
    assert '技能专精：无' in text

    operator = {
        'name': '测试干员',
        'rarity': 4,
        'profession': '近卫',
        'sub_profession': '领主',
        'materials': {'elite': [{'stage': 1, 'label': '', 'costs': []}], 'skill_levels': []},
        'skills': [
            {'name': '技能甲', 'mastery': [[], [{'name': '材料甲', 'count': 2}]]},
            {'name': '技能乙', 'mastery': []},
        ],
    }
    text = operators.format_materials(operator)
    assert '精英化：无' in text
    assert '技能1 技能甲：' in text
    assert '专精一' not in text
    assert '专精二：材料甲×2' in text
    assert '技能2 技能乙' not in text


def test_valid_tags_and_normalize_tag():
    tags = operators.valid_tags()
    assert '近战位' in tags
    assert '高级资深干员' in tags
    assert '支援机械' in tags
    assert operators.normalize_tag('近战') == '近战位'
    assert operators.normalize_tag('远程') == '远程位'
    assert operators.normalize_tag('高级资深') == '高级资深干员'
    assert operators.normalize_tag('资深') == '资深干员'
    assert operators.normalize_tag('术师') == '术师干员'
    assert operators.normalize_tag('术师干员') == '术师干员'
    assert operators.normalize_tag('输出') == '输出'
    assert operators.normalize_tag('') is None
    assert operators.normalize_tag('   ') is None
    assert operators.normalize_tag('不存在的标签') is None


def test_split_tags_supports_separators():
    assert operators.split_tags('近战位 输出 群攻') == ['近战位', '输出', '群攻']
    assert operators.split_tags('近战位、输出，群攻,生存') == ['近战位', '输出', '群攻', '生存']
    assert operators.split_tags('   ') == []


def test_calculate_recruit_six_star_requires_senior_tag():
    result = operators.calculate_recruit(['高级资深干员', '术师干员'])
    matched = result['matched']
    assert matched
    assert {item['rarity'] for item in matched} == {6}
    assert all(item['profession'] == '术师' for item in matched)
    assert all(item['name'] != '阿米娅' for item in matched)


def test_calculate_recruit_no_six_without_senior_tag():
    result = operators.calculate_recruit(['术师干员'])
    rarities = {item['rarity'] for item in result['matched']}
    assert 6 not in rarities
    assert rarities
    text = operators.format_recruit_result(result)
    assert '【公招计算】标签：术师干员' in text


def test_calculate_recruit_five_star_tag_only_five_star():
    result = operators.calculate_recruit(['资深干员', '医疗干员', '治疗'])
    matched = result['matched']
    assert matched
    assert {item['rarity'] for item in matched} == {5}
    assert all(item['profession'] == '医疗' for item in matched)
    text = operators.format_recruit_result(result)
    assert '★ 必出 5★ 或以上干员' in text
    assert '可能星级：5★' in text
    assert '5★：' in text


def test_calculate_recruit_mutually_exclusive_tags():
    result = operators.calculate_recruit(['近战位', '远程位'])
    assert result['matched'] == []
    text = operators.format_recruit_result(result)
    assert '没有同时满足这些标签的公招干员' in text


def test_calculate_recruit_combo_uses_real_pool():
    result = operators.calculate_recruit(['近战位', '群攻', '输出'])
    assert result['matched']
    assert all(int(item['rarity']) >= 4 for item in result['matched'])
    text = operators.format_recruit_result(result)
    assert '【公招计算】标签：近战位、群攻、输出' in text
    assert '可能星级：' in text
    assert '★：' in text


def test_format_recruit_result_four_star_guarantee():
    result = {
        'tags': ['输出'],
        'matched': [{'name': '甲'}, {'name': '乙'}],
        'by_rarity': {4: [{'name': '甲'}], 5: [{'name': '乙'}]},
    }
    text = operators.format_recruit_result(result)
    assert '必出 4★ 或以上干员' in text
    assert '可能星级：4★ ~ 5★（共 2 名）' in text
    assert '5★：乙' in text
    assert '4★：甲' in text


def test_calculate_recruit_with_explicit_pool_and_three_star():
    pool = [
        {'name': '甲', 'rarity': 3, 'profession': '近卫', 'position': '近战位', 'tags': ['输出']},
        {'name': '乙', 'rarity': 4, 'profession': '近卫', 'position': '近战位', 'tags': ['输出', '群攻']},
    ]
    result = operators.calculate_recruit(['输出'], pool=pool)
    assert sorted(item['name'] for item in result['matched']) == ['乙', '甲']
    text = operators.format_recruit_result(result)
    assert '必出' not in text
    assert '可能星级：3★ ~ 4★（共 2 名）' in text
    assert '4★：乙' in text
    assert '3★：甲' in text


def test_calculate_recruit_tolerates_empty_tags_and_long_lists():
    pool = [
        {'name': f'干员{index}', 'rarity': 6, 'profession': '术师', 'position': '远程位', 'tags': []}
        for index in range(15)
    ]
    result = operators.calculate_recruit(['高级资深干员'], pool=pool)
    assert len(result['matched']) == 15
    text = operators.format_recruit_result(result)
    assert '★ 必出 6★ 干员' in text
    assert '可能星级：6★（共 15 名）' in text
    assert '等 15 名' in text
    assert '干员0' in text
    assert '干员12' not in text
