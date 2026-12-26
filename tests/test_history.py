"""抽卡历史/统计/Box 测试（SQLite）。"""

import sqlite3

import OlivOSArknightsAssistant.config as config
import OlivOSArknightsAssistant.gacha as gacha
import OlivOSArknightsAssistant.history as history


def _sample_operators():
    pool = gacha.BUILTIN_POOL
    return pool.up_operators(6)[0], pool.operators[3][0]


def test_record_and_query_round_trip():
    pool = gacha.BUILTIN_POOL
    six, three = _sample_operators()
    assert history.record_draws('qq:100', pool, [six, three], timestamp=1700000000) is True

    records = history.get_recent('qq:100', 10)
    assert [record['name'] for record in records] == [three.name, six.name]
    assert records[1]['is_up'] is True
    assert records[1]['rarity'] == 6
    assert records[1]['char_id'] == six.char_id
    assert records[0]['pool_name'] == pool.name

    stats = history.get_stats('qq:100')
    assert stats['total'] == 2
    assert stats['by_rarity'][6] == 1
    assert stats['by_rarity'][3] == 1
    assert stats['up_count'] == 1

    box = history.get_box('qq:100')
    assert {row['name'] for row in box} == {six.name, three.name}
    six_row = [row for row in box if row['rarity'] == 6][0]
    assert six_row['count'] == 1


def test_history_is_isolated_per_user():
    pool = gacha.BUILTIN_POOL
    history.record_draws('qq:1', pool, [pool.operators[3][0]])
    assert history.get_stats('qq:2')['total'] == 0
    assert history.get_recent('qq:2') == []
    assert history.get_box('qq:2') == []


def test_history_trim_limits_rows(monkeypatch):
    monkeypatch.setattr(config, 'history_max_rows', 3)
    pool = gacha.BUILTIN_POOL
    operators = pool.operators[3][:4]
    history.record_draws('qq:trim', pool, operators, timestamp=1)
    stats = history.get_stats('qq:trim')
    assert stats['total'] == 3
    records = history.get_recent('qq:trim', 10)
    assert [record['name'] for record in records] == [operator.name for operator in reversed(operators[1:])]


def test_record_empty_or_missing_user():
    pool = gacha.BUILTIN_POOL
    assert history.record_draws('', pool, [pool.operators[3][0]]) is False
    assert history.record_draws('qq:1', pool, []) is False


def test_history_handles_database_errors(monkeypatch):
    def broken_open():
        raise sqlite3.Error('boom')

    monkeypatch.setattr(history, '_open', broken_open)
    pool = gacha.BUILTIN_POOL
    assert history.record_draws('qq:1', pool, [pool.operators[3][0]]) is False
    assert history.get_recent('qq:1') is None
    assert history.get_stats('qq:1') is None
    assert history.get_box('qq:1') is None
    assert history.init_db() is False
