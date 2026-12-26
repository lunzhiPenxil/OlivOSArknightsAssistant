"""持久化测试：全局配置读写与用户保底状态存取。"""

import json
import os
import sqlite3

from fakes import FakeEvent, FakeProc

import OlivOSArknightsAssistant.config as config
import OlivOSArknightsAssistant.gacha as gacha
import OlivOSArknightsAssistant.storage as storage


def test_ensure_global_config_creates_default_file():
    storage.ensure_data_dir()
    storage.ensure_global_config()
    config_path = storage.get_global_config_path()
    assert os.path.isfile(config_path)
    with open(config_path, encoding='utf-8') as file_object:
        assert json.load(file_object) == config.default_global_config
    assert os.path.isdir(storage.get_avatar_dir())
    assert os.path.isdir(storage.get_avatar_icon_dir())
    assert os.path.isdir(storage.get_material_icon_dir())
    assert os.path.isdir(storage.get_art_dir())


def test_load_global_config_falls_back_to_default():
    assert 'avatar_enable' not in config.default_global_config
    assert storage.load_global_config() == config.default_global_config


def test_save_and_load_global_config_round_trip():
    custom = {
        'default_output_mode': 'text',
        'pool_update_command_enable': True,
        'operator_update_command_enable': True,
    }
    assert storage.save_global_config(custom) is True
    assert storage.load_global_config() == custom


def test_load_global_config_normalizes_invalid_values():
    config_path = storage.get_global_config_path()
    os.makedirs(os.path.dirname(config_path), exist_ok=True)
    with open(config_path, 'w', encoding='utf-8') as file_object:
        json.dump(
            {
                'default_output_mode': 'bad',
                'avatar_enable': 'yes',
                'pool_update_command_enable': 'yes',
                'operator_update_command_enable': 1,
            },
            file_object,
        )
    assert storage.load_global_config() == config.default_global_config


def test_load_global_config_archives_corrupt_file():
    config_path = storage.get_global_config_path()
    os.makedirs(os.path.dirname(config_path), exist_ok=True)
    with open(config_path, 'w', encoding='utf-8') as file_object:
        file_object.write('{not json')
    assert storage.load_global_config() == config.default_global_config
    assert not os.path.exists(config_path)
    corrupt_files = [name for name in os.listdir(os.path.dirname(config_path)) if '.corrupt-' in name]
    assert corrupt_files


def test_load_user_state_works_without_olivos_database():
    event = FakeEvent()
    proc = FakeProc()
    assert not hasattr(proc, 'database')
    state, error_text = storage.load_user_state(proc, event, gacha.BUILTIN_POOL)
    assert state == gacha.initial_state(gacha.BUILTIN_POOL)
    assert error_text is None
    assert storage.init_gacha_db() is True
    assert os.path.isfile(storage.get_gacha_db_path())


def test_load_user_state_reports_missing_user_id():
    event = FakeEvent()
    event.data.user_id = ''
    state, error_text = storage.load_user_state(FakeProc(), event, gacha.BUILTIN_POOL)
    assert state == gacha.initial_state(gacha.BUILTIN_POOL)
    assert error_text


def test_load_user_state_reports_database_error(monkeypatch):
    event = FakeEvent()

    def broken_open():
        raise OSError('db down')

    monkeypatch.setattr(storage, '_open_gacha_db', broken_open)
    assert storage.init_gacha_db() is False
    state, error_text = storage.load_user_state(FakeProc(), event, gacha.BUILTIN_POOL)
    assert state == gacha.initial_state(gacha.BUILTIN_POOL)
    assert '读取保底状态失败' in error_text


def test_save_and_load_user_state_round_trip():
    event = FakeEvent()
    proc = FakeProc()
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    state['selected_pool_id'] = 'pool-custom'
    group = gacha.get_pity_group(state, pool)
    group['pity_6'] = 17
    assert storage.save_user_state(proc, event, state) is True

    # 新的 Proc 对象不共享内存，仍能读到 SQLite 中的保底状态
    loaded, error_text = storage.load_user_state(FakeProc(), event, pool)
    assert error_text is None
    assert loaded['selected_pool_id'] == 'pool-custom'
    loaded_group = gacha.get_pity_group(loaded, pool)
    assert loaded_group['pity_6'] == 17


def test_save_user_state_handles_errors(monkeypatch):
    event = FakeEvent()

    def broken_open():
        raise OSError('disk full')

    monkeypatch.setattr(storage, '_open_gacha_db', broken_open)
    assert storage.save_user_state(FakeProc(), event, gacha.initial_state(gacha.BUILTIN_POOL)) is False


def test_load_user_state_clears_corrupt_json():
    event = FakeEvent()
    pool = gacha.BUILTIN_POOL
    assert storage.save_user_state(FakeProc(), event, gacha.initial_state(pool)) is True
    connection = sqlite3.connect(storage.get_gacha_db_path())
    connection.execute("UPDATE gacha_states SET state_json = 'not-json'")
    connection.commit()
    connection.close()

    state, error_text = storage.load_user_state(FakeProc(), event, pool)
    assert state == gacha.initial_state(pool)
    assert '保底状态数据损坏' in error_text
    state, error_text = storage.load_user_state(FakeProc(), event, pool)
    assert state == gacha.initial_state(pool)
    assert error_text is None


def test_save_user_state_requires_user_id():
    event = FakeEvent()
    event.data.user_id = ''
    assert storage.save_user_state(FakeProc(), event, gacha.initial_state(gacha.BUILTIN_POOL)) is False


def test_user_state_is_isolated_by_user():
    pool = gacha.BUILTIN_POOL
    event_a = FakeEvent(user_id=20001)
    event_b = FakeEvent(user_id=20002)
    state_a = gacha.initial_state(pool)
    group_a = gacha.get_pity_group(state_a, pool)
    group_a['pity_6'] = 5
    storage.save_user_state(FakeProc(), event_a, state_a)

    loaded_b, error_text = storage.load_user_state(FakeProc(), event_b, pool)
    assert error_text is None
    assert gacha.get_pity_group(loaded_b, pool)['pity_6'] == 0
    loaded_a, error_text = storage.load_user_state(FakeProc(), event_a, pool)
    assert error_text is None
    assert gacha.get_pity_group(loaded_a, pool)['pity_6'] == 5


def test_guess_state_persists_in_sqlite_and_shares_group_scope():
    assert storage.init_guess_db() is True
    assert os.path.isfile(storage.get_guess_db_path())
    event_a = FakeEvent(user_id=20001, group_id=456)
    event_b = FakeEvent(user_id=20002, group_id=456)
    event_private = FakeEvent(user_id=20001)
    state = {'char_id': 'char_002_amiya', 'guesses': 1, 'hints': 0, 'guessed_ids': ['char_001']}
    assert storage.save_guess_state(FakeProc(), event_a, state) is True

    loaded, error_text = storage.load_guess_state(FakeProc(), event_b)
    assert error_text is None
    assert loaded == state
    assert storage.load_guess_state(FakeProc(), event_private) == (None, None)

    assert storage.clear_guess_state(FakeProc(), event_a) is True
    assert storage.load_guess_state(FakeProc(), event_b) == (None, None)


def test_guess_state_handles_missing_scope_and_corrupt_data():
    event = FakeEvent()
    event.data.user_id = ''
    assert storage.load_guess_state(FakeProc(), event) == (None, '无法获取用户或群 ID')
    assert storage.save_guess_state(FakeProc(), event, {}) is False
    assert storage.clear_guess_state(FakeProc(), event) is False

    valid_event = FakeEvent()
    assert storage.save_guess_state(FakeProc(), valid_event, {'char_id': 'char_002_amiya'}) is True
    connection = sqlite3.connect(storage.get_guess_db_path())
    connection.execute("UPDATE guess_games SET state_json = 'not-json'")
    connection.commit()
    connection.close()
    assert storage.load_guess_state(FakeProc(), valid_event) == (None, None)
    assert storage.load_guess_state(FakeProc(), valid_event) == (None, None)


def test_guess_state_handles_database_errors(monkeypatch):
    event = FakeEvent()

    def broken_open():
        raise OSError('disk full')

    monkeypatch.setattr(storage, '_open_guess_db', broken_open)
    assert storage.init_guess_db() is False
    loaded, error_text = storage.load_guess_state(FakeProc(), event)
    assert loaded is None
    assert '读取猜干员进度失败' in error_text
    assert storage.save_guess_state(FakeProc(), event, {'char_id': 'char_002_amiya'}) is False
    assert storage.clear_guess_state(FakeProc(), event) is False
