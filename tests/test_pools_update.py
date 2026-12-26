"""卡池数据构建（pools_update）测试：纯函数解析与构建逻辑、下载回退。"""

import pytest

import OlivOSArknightsAssistant.pools_update as pools_update


def _make_data():
    now = 1_700_000_000
    gacha_index = {
        'gachaPoolClient': [
            {
                'gachaPoolId': 'EXPIRED',
                'gachaPoolName': '过期池',
                'gachaRuleType': 'NORMAL',
                'openTime': now - 1000,
                'endTime': now - 10,
            },
            {
                'gachaPoolId': 'DOUBLE_1',
                'gachaPoolName': '双UP池',
                'gachaRuleType': 'DOUBLE',
                'openTime': now - 100,
                'endTime': now + 100,
            },
            {
                'gachaPoolId': 'SINGLE_1',
                'gachaPoolName': '标准池',
                'gachaRuleType': 'SINGLE',
                'openTime': now - 200,
                'endTime': now + 1000,
            },
        ]
    }
    details = {
        'gachaPoolClient': [
            {
                'gachaPoolId': 'SINGLE_1',
                'gachaPoolDetail': {
                    'detailInfo': {
                        'upCharInfo': {
                            'perCharList': [
                                {'rarityRank': 5, 'charIdList': ['char_up6'], 'percent': 0.5, 'count': 1},
                                {
                                    'rarityRank': 4,
                                    'charIdList': ['char_up5a', 'char_up5b'],
                                    'percent': 0.25,
                                    'count': 2,
                                },
                            ]
                        },
                        'availCharInfo': {
                            'perAvailList': [
                                {'rarityRank': 5, 'charIdList': ['char_six', 'char_up6']},
                                {'rarityRank': 2, 'charIdList': ['char_three']},
                            ]
                        },
                    }
                },
            },
            {
                'gachaPoolId': 'DOUBLE_1',
                'gachaPoolDetail': {
                    'detailInfo': {
                        'upCharInfo': {'perCharList': []},
                        'availCharInfo': {
                            'perAvailList': [
                                {'rarityRank': 5, 'charIdList': ['char_six']},
                                {'rarityRank': 2, 'charIdList': ['char_three']},
                            ]
                        },
                        'weightUpCharInfoList': [{'rarityRank': 5, 'charId': 'char_six', 'weight': 500}],
                    }
                },
            },
        ]
    }
    operator_meta = {
        'char_up6': {'name': 'UP六星', 'en_name': 'UpSix', 'profession': '辅助', 'camp': '莱茵生命'},
        'char_up5a': {'name': 'UP五星甲', 'en_name': 'UpFiveA', 'profession': '先锋', 'camp': '炎'},
        'char_up5b': {'name': 'UP五星乙', 'en_name': 'UpFiveB', 'profession': '重装', 'camp': '未知阵营'},
        'char_six': {'name': '六星常驻', 'en_name': 'Six', 'profession': '近卫', 'camp': '罗德岛'},
        'char_three': {'name': '三星', 'en_name': 'Three', 'profession': '狙击', 'camp': '罗德岛'},
    }
    return gacha_index, details, operator_meta, now


def test_build_pool_dicts_selects_active_and_sorts_standard_first():
    gacha_index, details, operator_meta, now = _make_data()
    pools = pools_update.build_pool_dicts(gacha_index, details, operator_meta, now=now)
    assert [pool['pool_id'] for pool in pools] == ['SINGLE_1', 'DOUBLE_1']

    standard = pools[0]
    assert standard['up']['6']['rate'] == 0.5
    assert [operator['name'] for operator in standard['up']['6']['operators']] == ['UP六星']
    assert standard['up']['5']['rate'] == 0.5
    assert {operator['char_id'] for operator in standard['up']['5']['operators']} == {'char_up5a', 'char_up5b'}
    assert [operator['char_id'] for operator in standard['operators']['6']] == ['char_six']
    assert standard['up']['6']['operators'][0]['camp_logo'] == 'logo_rhine.png'
    assert {operator['camp_logo'] for operator in standard['up']['5']['operators']} == {
        'logo_yan.png',
        'logo_rhodes.png',
    }

    double_pool = pools[1]
    assert double_pool['weight_up'] == {'char_six': 500}
    assert double_pool['up'] == {}
    assert double_pool['rule_type'] == 'DOUBLE'


def test_build_pool_dicts_skips_pool_without_three_star():
    gacha_index, details, operator_meta, now = _make_data()
    details['gachaPoolClient'][0]['gachaPoolDetail']['detailInfo']['availCharInfo']['perAvailList'] = [
        {'rarityRank': 5, 'charIdList': ['char_six']},
    ]
    pools = pools_update.build_pool_dicts(gacha_index, details, operator_meta, now=now)
    assert [pool['pool_id'] for pool in pools] == ['DOUBLE_1']


def test_build_pool_dicts_tolerates_missing_operator_meta():
    gacha_index, details, operator_meta, now = _make_data()
    operator_meta.pop('char_up6')
    pools = pools_update.build_pool_dicts(gacha_index, details, operator_meta, now=now)
    standard = [pool for pool in pools if pool['pool_id'] == 'SINGLE_1'][0]
    assert standard['up'].get('6') is None
    assert standard['up']['5']['rate'] == 0.5


class _FakeResponse:
    def __init__(self, data, status=200):
        self._data = data
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise pools_update.requests.HTTPError('bad status')

    def json(self):
        return self._data


def test_fetch_gacha_index_falls_back_to_second_mirror(monkeypatch):
    calls = []

    def fake_get(url, params=None, timeout=None):
        calls.append(url)
        if url == pools_update.GACHA_INDEX_URLS[0]:
            raise pools_update.requests.ConnectionError('down')
        return _FakeResponse({'gachaPoolClient': [{'gachaPoolId': 'X'}]})

    monkeypatch.setattr(pools_update.requests, 'get', fake_get)
    data = pools_update.fetch_gacha_index()
    assert data['gachaPoolClient'][0]['gachaPoolId'] == 'X'
    assert len(calls) == 2


def test_fetch_gacha_index_raises_when_all_mirrors_fail(monkeypatch):
    def fake_get(url, params=None, timeout=None):
        raise pools_update.requests.ConnectionError('down')

    monkeypatch.setattr(pools_update.requests, 'get', fake_get)
    with pytest.raises(RuntimeError):
        pools_update.fetch_gacha_index()


def test_fetch_gacha_details_and_operator_meta(monkeypatch):
    def fake_get(url, params=None, timeout=None):
        if url == pools_update.GACHA_DETAILS_URL:
            return _FakeResponse({'gachaPoolClient': [{'gachaPoolId': 'X'}]})
        return _FakeResponse({
            'cargoquery': [
                {
                    'title': {
                        'charId': 'char_x',
                        'cn': '甲',
                        'en': 'X',
                        'profession': '近卫',
                        'logo': '罗德岛',
                    }
                }
            ]
        })

    monkeypatch.setattr(pools_update.requests, 'get', fake_get)
    details = pools_update.fetch_gacha_details()
    assert details['gachaPoolClient'][0]['gachaPoolId'] == 'X'
    meta = pools_update.fetch_operator_meta(['char_x'])
    assert meta['char_x'] == {'name': '甲', 'en_name': 'X', 'profession': '近卫', 'camp': '罗德岛'}


def test_fetch_gacha_details_rejects_bad_payload(monkeypatch):
    monkeypatch.setattr(pools_update.requests, 'get', lambda *args, **kwargs: _FakeResponse({}))
    with pytest.raises(RuntimeError):
        pools_update.fetch_gacha_details()
