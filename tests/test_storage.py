"""持久化测试：全局配置读写与用户保底状态存取。"""

import json
import os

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
    assert os.path.isdir(storage.get_art_dir())


def test_load_global_config_falls_back_to_default():
    assert storage.load_global_config() == config.default_global_config


def test_save_and_load_global_config_round_trip():
    custom = {
        'default_output_mode': 'text',
        'avatar_enable': False,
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


def test_load_user_state_returns_initial_state_without_database():
    event = FakeEvent()
    proc = FakeProc()
    proc.database = None
    state, error_text = storage.load_user_state(proc, event, gacha.BUILTIN_POOL)
    assert state == gacha.initial_state(gacha.BUILTIN_POOL)
    assert error_text


def test_load_user_state_reports_missing_user_id():
    event = FakeEvent()
    event.data.user_id = ''
    state, error_text = storage.load_user_state(FakeProc(), event, gacha.BUILTIN_POOL)
    assert state == gacha.initial_state(gacha.BUILTIN_POOL)
    assert error_text


def test_load_user_state_reports_database_error():
    event = FakeEvent()
    proc = FakeProc()
    proc.database.get_error = RuntimeError('db down')
    state, error_text = storage.load_user_state(proc, event, gacha.BUILTIN_POOL)
    assert state == gacha.initial_state(gacha.BUILTIN_POOL)
    assert '读取保底状态失败' in error_text


def test_save_and_load_user_state_round_trip():
    event = FakeEvent()
    proc = FakeProc()
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    group = gacha.get_pity_group(state, pool)
    group['pity_6'] = 17
    assert storage.save_user_state(proc, event, state) is True

    loaded, error_text = storage.load_user_state(proc, event, pool)
    assert error_text is None
    assert loaded['selected_pool_id'] == pool.pool_id
    loaded_group = gacha.get_pity_group(loaded, pool)
    assert loaded_group['pity_6'] == 17


def test_save_user_state_handles_errors():
    event = FakeEvent()
    proc = FakeProc()
    proc.database.set_error = RuntimeError('disk full')
    assert storage.save_user_state(proc, event, gacha.initial_state(gacha.BUILTIN_POOL)) is False
    proc.database = None
    assert storage.save_user_state(proc, event, gacha.initial_state(gacha.BUILTIN_POOL)) is False


def test_save_user_state_requires_user_id():
    event = FakeEvent()
    event.data.user_id = ''
    assert storage.save_user_state(FakeProc(), event, gacha.initial_state(gacha.BUILTIN_POOL)) is False


def test_user_state_is_isolated_by_user():
    proc = FakeProc()
    pool = gacha.BUILTIN_POOL
    event_a = FakeEvent(user_id=20001)
    event_b = FakeEvent(user_id=20002)
    state_a = gacha.initial_state(pool)
    group_a = gacha.get_pity_group(state_a, pool)
    group_a['pity_6'] = 5
    storage.save_user_state(proc, event_a, state_a)

    loaded_b, _ = storage.load_user_state(proc, event_b, pool)
    assert gacha.get_pity_group(loaded_b, pool)['pity_6'] == 0
    loaded_a, _ = storage.load_user_state(proc, event_a, pool)
    assert gacha.get_pity_group(loaded_a, pool)['pity_6'] == 5
