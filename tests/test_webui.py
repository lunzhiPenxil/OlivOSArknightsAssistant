"""插件 WebUI 后端（webui）测试：状态、设置、缓存浏览与后台刷新。"""

import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from fakes import FakeEvent, FakeProc

import OlivOSArknightsAssistant.config as config
import OlivOSArknightsAssistant.gacha as gacha
import OlivOSArknightsAssistant.main as plugin_main
import OlivOSArknightsAssistant.message as message
import OlivOSArknightsAssistant.operators as operators
import OlivOSArknightsAssistant.storage as storage
import OlivOSArknightsAssistant.webui as webui


class FakeWebUIEvent:
    def __init__(self, event=webui.EVENT_STATE, payload=None, namespace=config.plugin_name, request_id='req-1'):
        self.bot_info = None
        self.data = SimpleNamespace(
            namespace=namespace,
            event=event,
            payload=payload,
            webui={'request_id': request_id, 'session': 'test-session', 'payload': payload},
        )
        self.sent = []
        self.send_result = True

    def send(self, method, target, response):
        self.sent.append((method, target, response))
        if isinstance(self.send_result, Exception):
            raise self.send_result
        return self.send_result


def _wait_until(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_menu_state_returns_settings_and_cache_overview():
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)
    avatar_dir = Path(storage.get_avatar_dir())
    art_dir = Path(storage.get_art_dir())
    avatar_dir.mkdir(parents=True, exist_ok=True)
    art_dir.mkdir(parents=True, exist_ok=True)
    (avatar_dir / 'char_002_amiya.png').write_bytes(b'a' * 10)
    (art_dir / 'char_002_amiya.png').write_bytes(b'b' * 20)

    event = FakeWebUIEvent(webui.EVENT_STATE)
    plugin_main.Event.menu(event, proc)
    assert len(event.sent) == 1
    method, request_id, state = event.sent[0]
    assert method == 'webui'
    assert request_id == 'req-1'
    assert state['ok'] is True
    assert state['settings'] == {
        'default_output_mode': 'image',
        'pool_update_command_enable': False,
        'operator_update_command_enable': False,
    }
    assert state['pools']
    assert state['pools'][0]['pool_id']
    assert 'operator_counts' in state['pools'][0]
    assert state['pool_cache']['source'] in ('内置快照', '用户缓存')

    operator_cache = state['operator_cache']
    assert operator_cache['available'] is True
    assert operator_cache['count'] >= 400
    assert operator_cache['recruit_count'] >= 100
    assert operator_cache['generated_at'] > 0
    assert operator_cache['builtin'] is True

    avatar_cache = state['image_cache']['avatar']
    assert avatar_cache['count'] == 1
    assert avatar_cache['files'][0]['char_id'] == 'char_002_amiya'
    assert avatar_cache['files'][0]['operator_name'] == '阿米娅'
    assert avatar_cache['files'][0]['size'] == 10
    assert state['image_cache']['art']['count'] == 1
    assert state['image_cache']['art']['total_size'] == 20

    labels = [item['label'] for item in state['files']]
    assert labels == ['全局配置', '用户卡池缓存', '用户干员缓存', '抽卡记录数据库', '提醒数据库']
    assert all('path' in item and 'exists' in item for item in state['files'])
    assert state['refresh']['pools']['running'] is False
    assert state['refresh']['operators']['running'] is False
    assert state['updated_at'] > 0


def test_state_handles_unavailable_operators(monkeypatch):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)
    monkeypatch.setattr(operators, 'has_operator_data', lambda: False)
    state = webui.build_state(proc)
    assert state['operator_cache']['available'] is False
    assert state['operator_cache']['count'] == 0
    assert state['image_cache']['avatar']['count'] == 0
    assert state['ok'] is True


def test_save_settings_validation_and_persistence(monkeypatch):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)

    event = FakeWebUIEvent(
        webui.EVENT_SAVE_SETTINGS,
        {
            'default_output_mode': 'text',
            'pool_update_command_enable': True,
            'operator_update_command_enable': False,
        },
    )
    plugin_main.Event.menu(event, proc)
    response = event.sent[0][2]
    assert response['ok'] is True
    assert response['message'] == '设置已保存'
    assert storage.load_global_config() == {
        'default_output_mode': 'text',
        'pool_update_command_enable': True,
        'operator_update_command_enable': False,
    }
    toggled_state = webui.build_state(proc)
    assert toggled_state['settings']['pool_update_command_enable'] is True
    assert toggled_state['settings']['operator_update_command_enable'] is False

    cases = [
        ({'default_output_mode': 'bad'}, '默认输出模式无效'),
        (
            {'default_output_mode': 'image', 'pool_update_command_enable': 'yes'},
            '更新指令开关必须为布尔值',
        ),
        (
            {'default_output_mode': 'image', 'operator_update_command_enable': 1},
            '更新指令开关必须为布尔值',
        ),
        (None, '设置数据格式不正确'),
    ]
    for payload, expected in cases:
        bad_event = FakeWebUIEvent(webui.EVENT_SAVE_SETTINGS, payload)
        plugin_main.Event.menu(bad_event, proc)
        bad_response = bad_event.sent[0][2]
        assert bad_response['ok'] is False
        assert expected in bad_response['error']

    monkeypatch.setattr(storage, 'save_global_config', lambda config_data: False)
    fail_event = FakeWebUIEvent(
        webui.EVENT_SAVE_SETTINGS,
        {'default_output_mode': 'image'},
    )
    plugin_main.Event.menu(fail_event, proc)
    fail_response = fail_event.sent[0][2]
    assert fail_response['ok'] is False
    assert '保存设置失败' in fail_response['error']


def test_settings_page_removes_avatar_switch_and_old_image_label():
    html = (Path(__file__).resolve().parents[1] / 'OlivOSArknightsAssistant' / 'webui' / 'index.html').read_text(
        encoding='utf-8'
    )
    assert 'avatar-enable' not in html
    assert '图片模式（原版寻访结果图）' not in html
    assert '<option value="image">图片模式</option>' in html
    assert '<details open>' not in html
    assert html.count('<summary>头像缓存</summary>') == 1
    assert html.count('<summary>单抽立绘缓存</summary>') == 1


def test_browse_targets(monkeypatch):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)

    event = FakeWebUIEvent(webui.EVENT_BROWSE, {'target': 'operators'})
    plugin_main.Event.menu(event, proc)
    result = event.sent[0][2]
    assert result['ok'] is True
    assert result['target'] == 'operators'
    assert result['count'] == len(result['operators'])
    assert result['count'] >= 400
    sample = result['operators'][0]
    assert {'char_id', 'name', 'rarity', 'profession', 'sub_profession', 'camp', 'recruit', 'skills'} <= set(sample)

    for target, key in (('pools', 'pools'), ('images', 'cache'), ('files', 'files')):
        item_event = FakeWebUIEvent(webui.EVENT_BROWSE, {'target': target})
        plugin_main.Event.menu(item_event, proc)
        item_result = item_event.sent[0][2]
        assert item_result['ok'] is True
        assert item_result['target'] == target
        assert key in item_result

    for payload, expected in (
        ({'target': 'unknown'}, '未知的浏览目标'),
        (None, '浏览参数格式不正确'),
    ):
        bad_event = FakeWebUIEvent(webui.EVENT_BROWSE, payload)
        plugin_main.Event.menu(bad_event, proc)
        bad_result = bad_event.sent[0][2]
        assert bad_result['ok'] is False
        assert expected in bad_result['error']

    monkeypatch.setattr(operators, 'has_operator_data', lambda: False)
    missing_event = FakeWebUIEvent(webui.EVENT_BROWSE, {'target': 'operators'})
    plugin_main.Event.menu(missing_event, proc)
    missing_result = missing_event.sent[0][2]
    assert missing_result['ok'] is False
    assert '尚未载入' in missing_result['error']


def test_refresh_event_starts_background_threads(monkeypatch):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)
    gate = threading.Event()
    calls = []

    def fake_pools(p):
        calls.append('pools')
        gate.wait(3)
        return [gacha.default_pool()], True

    def fake_operators(p):
        calls.append('operators')
        gate.wait(3)
        return {'char_1': {'name': '测试'}}, False

    monkeypatch.setattr(message, 'refresh_pools_locked', fake_pools)
    monkeypatch.setattr(message, 'refresh_operators_locked', fake_operators)

    event = FakeWebUIEvent(webui.EVENT_REFRESH, {'target': 'all'})
    started_at = time.monotonic()
    plugin_main.Event.menu(event, proc)
    elapsed = time.monotonic() - started_at
    response = event.sent[0][2]
    assert response['ok'] is True
    assert sorted(response['started']) == ['operators', 'pools']
    assert elapsed < 0.5
    assert _wait_until(lambda: sorted(calls) == ['operators', 'pools'])
    assert webui.get_refresh_status()['pools']['running'] is True
    assert webui.get_refresh_status()['operators']['running'] is True

    again_event = FakeWebUIEvent(webui.EVENT_REFRESH, {'target': 'all'})
    plugin_main.Event.menu(again_event, proc)
    again_response = again_event.sent[0][2]
    assert again_response['ok'] is True
    assert again_response['started'] == []
    assert sorted(again_response['already_running']) == ['operators', 'pools']
    assert '已在进行中' in again_response['message']

    gate.set()
    assert _wait_until(lambda: not webui.get_refresh_status()['pools']['running'])
    assert _wait_until(lambda: not webui.get_refresh_status()['operators']['running'])
    status = webui.get_refresh_status()
    assert status['pools']['ok'] is True
    assert '当前开放 1 个卡池' in status['pools']['message']
    assert status['pools']['finished_at'] > 0
    assert status['operators']['ok'] is True
    assert '共载入 1 名干员' in status['operators']['message']
    assert '写入缓存文件失败' in status['operators']['message']

    for payload, expected in (
        ({'target': 'pools'}, None),
        ({'target': 'invalid'}, '无效的刷新目标'),
        ({}, '缺少刷新目标'),
    ):
        if expected is None:
            continue
        bad_event = FakeWebUIEvent(webui.EVENT_REFRESH, payload)
        plugin_main.Event.menu(bad_event, proc)
        bad_response = bad_event.sent[0][2]
        assert bad_response['ok'] is False
        assert expected in bad_response['error']


def test_refresh_failure_updates_status(monkeypatch):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)

    def failing_pools(p):
        raise RuntimeError('网络错误')

    monkeypatch.setattr(message, 'refresh_pools_locked', failing_pools)
    response = webui.start_refresh(proc, 'pools')
    assert response['ok'] is True
    assert _wait_until(lambda: not webui.get_refresh_status()['pools']['running'])
    status = webui.get_refresh_status()['pools']
    assert status['ok'] is False
    assert '刷新失败：网络错误' in status['message']
    assert any('WebUI 手动刷新卡池数据失败' in text for _, text in proc.logs)


def test_webui_handler_validates_namespace_context_and_request_id():
    proc = FakeProc()
    wrong_namespace = FakeWebUIEvent(namespace='OtherPlugin')
    plugin_main.Event.menu(wrong_namespace, proc)
    assert wrong_namespace.sent == []

    no_context = FakeWebUIEvent()
    del no_context.data.webui
    plugin_main.Event.menu(no_context, proc)
    assert no_context.sent == []

    for bad_id in ('', 'x' * 129, 123):
        event = FakeWebUIEvent()
        event.data.webui['request_id'] = bad_id
        plugin_main.Event.menu(event, proc)
        assert event.sent == []

    unknown = FakeWebUIEvent('OlivOSArknightsAssistant_WebUI_Unknown')
    plugin_main.Event.menu(unknown, proc)
    response = unknown.sent[0][2]
    assert response['ok'] is False
    assert '未知的 WebUI 事件' in response['error']


def test_webui_handler_catches_dispatch_and_send_errors(monkeypatch):
    proc = FakeProc()

    def raising_dispatch(Proc, event_name, payload):
        raise RuntimeError('boom')

    monkeypatch.setattr(webui, 'dispatch_webui_event', raising_dispatch)
    event = FakeWebUIEvent(webui.EVENT_STATE)
    plugin_main.Event.menu(event, proc)
    response = event.sent[0][2]
    assert response['ok'] is False
    assert '插件内部错误' in response['error']
    assert any('WebUI 请求处理异常' in text for _, text in proc.logs)

    monkeypatch.setattr(webui, 'dispatch_webui_event', lambda Proc, event_name, payload: [])
    non_dict = FakeWebUIEvent(webui.EVENT_STATE)
    plugin_main.Event.menu(non_dict, proc)
    assert non_dict.sent[0][2]['ok'] is False

    monkeypatch.setattr(webui, 'dispatch_webui_event', lambda Proc, event_name, payload: {'ok': True})
    false_event = FakeWebUIEvent(webui.EVENT_STATE)
    false_event.send_result = False
    plugin_main.Event.menu(false_event, proc)
    assert any('WebUI 回包入队失败' in text for _, text in proc.logs)

    raise_event = FakeWebUIEvent(webui.EVENT_STATE)
    raise_event.send_result = RuntimeError('pipe error')
    plugin_main.Event.menu(raise_event, proc)
    assert any('WebUI 回包发送异常' in text for _, text in proc.logs)


def test_state_file_helpers_handle_missing_and_directory(tmp_path):
    missing = tmp_path / 'missing.json'
    info = webui._file_info(missing)
    assert info['exists'] is False
    assert info['size'] == 0
    assert info['mtime_text'] == ''

    data_file = tmp_path / 'data.json'
    data_file.write_text(json.dumps({'ok': True}), encoding='utf-8')
    file_info = webui._file_info(data_file)
    assert file_info['exists'] is True
    assert file_info['size'] == data_file.stat().st_size
    assert file_info['mtime_text']

    os.makedirs(storage.get_avatar_dir(), exist_ok=True)
    assert webui._image_dir_info(str(tmp_path / 'missing-dir'), {})['exists'] is False
    image_info = webui._image_dir_info(str(tmp_path), {})
    assert image_info['exists'] is True
    assert image_info['count'] >= 1
