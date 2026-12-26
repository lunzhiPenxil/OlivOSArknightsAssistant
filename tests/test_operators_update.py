"""干员数据在线构建（operators_update）测试：解析、构建与下载回退。"""

import json

import pytest

import OlivOSArknightsAssistant.operators_update as operators_update


def test_clean_text_and_format_value():
    assert operators_update.clean_text('') == ''
    assert operators_update.clean_text('<@rc.em>标题</>\\n第二行') == '标题 第二行'
    assert operators_update.clean_text('  多   空格  ') == '多 空格'
    assert operators_update.clean_text('攻击力+{atk:0%}，{missing}', {'atk': 0.5}) == '攻击力+50%，'
    assert operators_update.clean_text('无占位符{not_closed', None) == '无占位符{not_closed'
    assert operators_update.format_value(1.234, '0.0') == '1.2'
    assert operators_update.format_value(2.0, '') == '2'
    assert operators_update.format_value('文本', '0.0') == '文本'
    assert operators_update.format_value(0.25, '0%') == '25%'


def test_parse_recruit_pool():
    detail = (
        '★\\n<@rc.eml>Lancet-2</> / Castle-3\\n'
        '--------------------\\n'
        '★★★\\n甲 / 乙 / 丙\\n'
        '--------------------\\n'
        '★★★★★\\n<@rc.eml>稀有</> / 普通\\n'
    )
    pools = operators_update.parse_recruit_pool(detail)
    assert pools['1'] == {'Lancet-2', 'Castle-3'}
    assert pools['3'] == {'甲', '乙', '丙'}
    assert pools['5'] == {'稀有', '普通'}
    assert operators_update.parse_recruit_pool('') == {}


def test_extract_stats():
    raw = {
        'phases': [
            {'maxLevel': 50, 'attributesKeyFrames': [{'data': {'maxHp': 100}}]},
            {
                'maxLevel': 80,
                'attributesKeyFrames': [
                    {'data': {'maxHp': 200}},
                    {
                        'data': {
                            'maxHp': 1800,
                            'atk': 700,
                            'def': 150,
                            'magicResistance': 15,
                            'cost': 20,
                            'blockCnt': 2,
                            'baseAttackTime': 1.6,
                            'respawnTime': 70,
                        }
                    },
                ],
            },
        ]
    }
    stats = operators_update.extract_stats(raw)
    assert stats['max_level'] == 80
    assert stats['hp'] == 1800
    assert stats['atk'] == 700
    assert stats['res'] == 15
    assert stats['cost'] == 20
    assert stats['block'] == 2
    assert stats['interval'] == 1.6
    assert stats['respawn'] == 70
    assert operators_update.extract_stats({}) == {}
    assert operators_update.extract_stats({'phases': [{'maxLevel': 1, 'attributesKeyFrames': []}]})['hp'] == 0


def test_extract_talents():
    raw = {
        'talents': [
            {
                'candidates': [
                    {
                        'requiredPotentialRank': 0,
                        'unlockCondition': {'phase': 'PHASE_0', 'level': 1},
                        'name': '<@ba>旧天赋</>',
                        'description': '旧描述',
                    },
                    {
                        'requiredPotentialRank': 0,
                        'unlockCondition': {'phase': 'PHASE_2', 'level': 60},
                        'name': '新天赋',
                        'description': '新描述',
                    },
                    {
                        'requiredPotentialRank': 0,
                        'unlockCondition': {'phase': 'BAD', 'level': 1},
                        'name': '坏阶段',
                        'description': '坏',
                    },
                ]
            },
            {
                'candidates': [
                    {'requiredPotentialRank': 5, 'name': '潜能天赋', 'description': '仅高潜'},
                ]
            },
            {'candidates': [{'requiredPotentialRank': 0, 'unlockCondition': {}, 'name': '', 'description': ''}]},
            {'candidates': []},
        ]
    }
    talents = operators_update.extract_talents(raw)
    assert talents[0] == {'name': '新天赋', 'description': '新描述'}
    assert talents[1] == {'name': '潜能天赋', 'description': '仅高潜'}
    assert len(talents) == 2


def test_extract_skills_mastery_and_blackboard():
    levels = [{'name': f'L{index}', 'description': ''} for index in range(8)]
    levels[6] = {
        'name': '<@ba>技能六</>',
        'description': '攻击力+{atk:0%}，持续{dur}秒',
        'blackboard': [{'key': 'atk', 'value': 0.5}, {'key': 'dur', 'value': 10}],
        'spData': {'spCost': 30, 'initSp': 10, 'spType': 'INCREASE'},
        'duration': 12.5,
        'skillType': 'AUTO',
    }
    skill_table = {'sk1': {'levels': levels}}
    item_table = {
        'items': {
            'i1': {'name': '材料一', 'iconId': 'ICON1'},
            'i2': {'name': '材料二', 'iconId': 'ICON2'},
            'i3': {'name': '材料一', 'iconId': 'ICON1'},
        }
    }
    raw = {
        'skills': [
            {
                'skillId': 'sk1',
                'levelUpCostCond': [
                    {'levelUpCost': [{'id': 'i1', 'count': 2}, {'id': 'i3', 'count': 1}, {'id': 'i2', 'count': 0}]},
                    {'levelUpCost': [{'id': 'i4', 'count': 3}]},
                ],
            },
            {'skillId': 'missing'},
        ]
    }
    skills = operators_update.extract_skills(raw, skill_table, item_table)
    assert len(skills) == 1
    skill = skills[0]
    assert skill['name'] == '技能六'
    assert skill['description'] == '攻击力+50%，持续10秒'
    assert skill['sp_cost'] == 30
    assert skill['init_sp'] == 10
    assert skill['duration'] == 12.5
    assert skill['sp_type'] == 'INCREASE'
    assert skill['skill_type'] == 'AUTO'
    assert skill['mastery'] == [
        [{'name': '材料一', 'count': 3, 'icon_id': 'ICON1'}],
        [{'name': 'i4', 'count': 3, 'icon_id': ''}],
    ]
    assert operators_update.extract_costs([{'id': 'i1', 'count': 0}], item_table) == []
    assert operators_update.item_name(item_table, 'missing') == 'missing'
    assert operators_update.item_icon_id(item_table, 'i1') == 'ICON1'
    assert operators_update.item_icon_id(item_table, 'missing') == ''


def test_extract_materials():
    item_table = {
        'items': {
            'i1': {'name': '甲材料', 'iconId': 'ICON_A'},
            'i2': {'name': '乙材料', 'iconId': 'ICON_B'},
        }
    }
    raw = {
        'phases': [
            {},
            {'evolveCost': [{'id': 'i1', 'count': 3}]},
            {'evolveCost': [{'id': 'i2', 'count': 1}]},
        ],
        'allSkillLvlup': [
            {'lvlUpCost': [{'id': 'i1', 'count': 2}]},
            {'lvlUpCost': [{'id': 'i1', 'count': 3}, {'id': 'i2', 'count': 1}]},
        ],
    }
    materials = operators_update.extract_materials(raw, item_table)
    assert materials['elite'] == [
        {'stage': 1, 'label': '精英一', 'costs': [{'name': '甲材料', 'count': 3, 'icon_id': 'ICON_A'}]},
        {'stage': 2, 'label': '精英二', 'costs': [{'name': '乙材料', 'count': 1, 'icon_id': 'ICON_B'}]},
    ]
    assert materials['skill_levels'] == [
        {'name': '甲材料', 'count': 5, 'icon_id': 'ICON_A'},
        {'name': '乙材料', 'count': 1, 'icon_id': 'ICON_B'},
    ]
    assert operators_update.extract_materials({}, item_table) == {'elite': [], 'skill_levels': []}


def _sample_tables():
    character_table = {
        'char_a': {
            'name': '甲干员',
            'appellation': 'Alpha',
            'profession': 'CASTER',
            'rarity': 'TIER_6',
            'position': 'RANGED',
            'tagList': ['输出', '远程位'],
            'description': '<@ba>攻击造成法术伤害</>',
            'itemObtainApproach': '公开招募',
            'itemUsage': '测试用途',
            'isNotObtainable': False,
            'phases': [
                {},
                {'maxLevel': 70, 'evolveCost': [{'id': 'i1', 'count': 1}]},
                {'maxLevel': 80, 'evolveCost': [], 'attributesKeyFrames': [{'data': {'maxHp': 1000, 'atk': 500}}]},
            ],
            'skills': [],
            'talents': [],
            'allSkillLvlup': [],
        },
        'char_b': {
            'name': '乙干员',
            'profession': 'WARRIOR',
            'rarity': 'TIER_5',
            'position': 'MELEE',
            'phases': [],
            'skills': [],
            'talents': [],
            'allSkillLvlup': [],
        },
        'char_token': {'name': '装置', 'profession': 'TOKEN', 'rarity': 'TIER_1'},
        'char_empty': {'name': '', 'profession': 'PIONEER', 'rarity': 'TIER_3'},
        'char_bad_rarity': {'name': '坏星级', 'profession': 'PIONEER', 'rarity': 'TIER_0'},
    }
    skill_table = {}
    gacha_table = {'recruitDetail': '★★★★★★\\n甲干员 / 其他\\n'}
    item_table = {'items': {'i1': {'name': '材料甲'}}}
    prts_meta = {
        'char_a': {'en': 'Alpha EN', 'sub_profession': '中坚术师', 'camp': '罗德岛'},
    }
    camp_logo_map = {'罗德岛': 'logo_rhodes.png'}
    return character_table, skill_table, gacha_table, item_table, prts_meta, camp_logo_map


def test_build_operators_filters_and_orders():
    character_table, skill_table, gacha_table, item_table, prts_meta, camp_logo_map = _sample_tables()
    payload = operators_update.build_operators(
        character_table,
        skill_table,
        gacha_table,
        item_table,
        prts_meta,
        camp_logo_map,
        'logo_default.png',
    )
    assert payload['version'] == 2
    assert payload['generated_at'] > 0
    assert list(payload['operators']) == ['char_a', 'char_b']
    first = payload['operators']['char_a']
    assert first['name'] == '甲干员'
    assert first['en_name'] == 'Alpha EN'
    assert first['profession'] == '术师'
    assert first['sub_profession'] == '中坚术师'
    assert first['position'] == '远程位'
    assert first['camp'] == '罗德岛'
    assert first['camp_logo'] == 'logo_rhodes.png'
    assert first['recruit'] is True
    assert first['trait'] == '攻击造成法术伤害'
    assert first['obtain'] == '公开招募'
    assert first['usage'] == '测试用途'
    assert first['stats']['hp'] == 1000
    second = payload['operators']['char_b']
    assert second['en_name'] == ''
    assert second['camp_logo'] == 'logo_default.png'
    assert second['recruit'] is False


class _FakeResponse:
    def __init__(self, data, status=200):
        self._data = data
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise operators_update.requests.HTTPError('bad status')

    def json(self):
        return self._data


def test_load_json_cached_and_retry(monkeypatch, tmp_path):
    cache_dir = tmp_path / 'cache'
    cache_dir.mkdir()
    (cache_dir / 'cached.json').write_text('{"ok": true}', encoding='utf-8')
    progress = []
    assert operators_update.load_json_cached(
        cache_dir, 'cached.json', ('https://unused',), progress=progress.append
    ) == {'ok': True}
    assert progress and '读取缓存' in progress[0]

    calls = []

    def fake_get(url, timeout=None):
        calls.append((url, timeout))
        if url == 'https://bad':
            raise operators_update.requests.ConnectionError('down')
        return _FakeResponse({'data': 1})

    sleeps = []
    monkeypatch.setattr(operators_update.requests, 'get', fake_get)
    monkeypatch.setattr(operators_update.time, 'sleep', sleeps.append)
    result = operators_update.load_json_cached(
        cache_dir,
        'new.json',
        ('https://bad', 'https://good'),
        timeout=(3, 7),
        progress=progress.append,
    )
    assert result == {'data': 1}
    assert [url for url, _ in calls] == ['https://bad', 'https://bad', 'https://good']
    assert calls[0][1] == (3.0, 7.0)
    assert sleeps == [2]
    assert (cache_dir / 'new.json').is_file()
    assert any('下载失败' in text for text in progress)

    monkeypatch.setattr(operators_update.requests, 'get', lambda url, timeout=None: _FakeResponse(['not', 'dict']))
    monkeypatch.setattr(operators_update.time, 'sleep', lambda seconds: None)
    with pytest.raises(RuntimeError):
        operators_update.load_json_cached(None, 'x.json', ('https://a',), timeout=5, retries=1)


def test_fetch_prts_meta_chunks_and_retries(monkeypatch):
    calls = []
    state = {'failed': False}

    def fake_get(url, params=None, timeout=None):
        calls.append(params['where'])
        if 'char_51' in params['where'] and not state['failed']:
            state['failed'] = True
            raise operators_update.requests.ConnectionError('transient')
        if 'char_51' in params['where']:
            return _FakeResponse({
                'cargoquery': [{'title': {'charId': 'char_51', 'en': 'Two', 'subProfession': '', 'logo': ''}}]
            })
        return _FakeResponse({
            'cargoquery': [{'title': {'charId': 'char_1', 'en': 'One', 'subProfession': '子职业', 'logo': '罗德岛'}}]
        })

    monkeypatch.setattr(operators_update.requests, 'get', fake_get)
    monkeypatch.setattr(operators_update.time, 'sleep', lambda seconds: None)
    ids = ['char_1'] + [f'char_{index}' for index in range(2, 52)]
    meta = operators_update.fetch_prts_meta(ids, timeout=10, attempts=2)
    assert len(calls) == 3
    assert meta == {
        'char_1': {'en': 'One', 'sub_profession': '子职业', 'camp': '罗德岛'},
        'char_51': {'en': 'Two', 'sub_profession': '', 'camp': ''},
    }

    monkeypatch.setattr(
        operators_update.requests, 'get', lambda url, params=None, timeout=None: _FakeResponse({'error': 'bad'})
    )
    monkeypatch.setattr(operators_update.time, 'sleep', lambda seconds: None)
    with pytest.raises(RuntimeError):
        operators_update.fetch_prts_meta(['char_x'], timeout=10, attempts=2)


def test_fetch_operator_payload_and_save(monkeypatch, tmp_path):
    character_table, skill_table, gacha_table, item_table, prts_meta, _ = _sample_tables()
    tables = {
        'character_table.json': character_table,
        'skill_table.json': skill_table,
        'gacha_table.json': gacha_table,
        'item_table.json': item_table,
    }
    calls = []

    def fake_load(cache_dir, name, urls, timeout=operators_update.REQUEST_TIMEOUT, retries=2, progress=None):
        calls.append((cache_dir, name, timeout))
        return tables[name]

    monkeypatch.setattr(operators_update, 'load_json_cached', fake_load)
    monkeypatch.setattr(
        operators_update,
        'fetch_prts_meta',
        lambda char_ids, timeout=operators_update.REQUEST_TIMEOUT, attempts=3, progress=None: prts_meta,
    )
    progress = []
    payload = operators_update.fetch_operator_payload(timeout=30, cache_dir=tmp_path, progress=progress.append)
    assert [name for _, name, _ in calls] == [
        'character_table.json',
        'skill_table.json',
        'gacha_table.json',
        'item_table.json',
    ]
    assert all(cache_dir == tmp_path and timeout == 30 for cache_dir, _, timeout in calls)
    assert 'char_a' in payload['operators']
    assert any('查询 PRTS 干员元数据' in text for text in progress)
    assert any('命中 1 名' in text for text in progress)

    output = operators_update.save_operator_payload(payload, tmp_path / 'out' / 'operators.json')
    raw = output.read_text(encoding='utf-8')
    assert raw.endswith('\n')
    assert json.loads(raw)['operators']['char_a']['name'] == '甲干员'
