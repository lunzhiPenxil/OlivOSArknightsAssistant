"""插件契约与指令流程测试。"""

import base64
import copy
import io
import json
import os
import threading
import time
from pathlib import Path

import pytest
from fakes import FakeEvent, FakeProc
from PIL import Image

import OlivOSArknightsAssistant.config as config
import OlivOSArknightsAssistant.gacha as gacha
import OlivOSArknightsAssistant.guess as guess
import OlivOSArknightsAssistant.image as image
import OlivOSArknightsAssistant.main as plugin_main
import OlivOSArknightsAssistant.message as message
import OlivOSArknightsAssistant.operators as operators
import OlivOSArknightsAssistant.operators_update as operators_update
import OlivOSArknightsAssistant.pools_update as pools_update
import OlivOSArknightsAssistant.reminders as reminders
import OlivOSArknightsAssistant.storage as storage
import OlivOSArknightsAssistant.utils as utils

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = REPO_ROOT / 'OlivOSArknightsAssistant'


def _assert_reply_png(reply_text: str) -> bytes:
    assert reply_text.startswith('[OP:image,file=base64://')
    encoded = reply_text.split('base64://', 1)[1].splitlines()[0]
    data = base64.b64decode(encoded)
    assert data.startswith(bytes([0x89]) + b'PNG')
    return data


def test_manifest_is_clean_utf8_json():
    raw = (PLUGIN_ROOT / 'app.json').read_bytes()
    assert raw.startswith(b'{')
    manifest = json.loads(raw.decode('utf-8'))
    assert manifest['namespace'] == config.plugin_name
    assert manifest['message_mode'] == 'olivos_string'
    assert manifest['name']
    assert manifest['support']
    assert 'menu_config' not in manifest
    assert isinstance(manifest['webui_config'], list)
    assert manifest['webui_config'][0]['type'] == 'iframe'
    assert manifest['webui_config'][0]['path'] == 'webui/index.html'
    assert isinstance(manifest['webui_config'][0]['title'], str)


def test_plugin_ships_webui_and_builtin_assets():
    assert not (PLUGIN_ROOT / 'gui.py').exists()
    assert (PLUGIN_ROOT / 'webui.py').is_file()
    assert (PLUGIN_ROOT / 'webui' / 'index.html').is_file()
    assert (PLUGIN_ROOT / 'data' / 'pools.json').is_file()


def test_event_callbacks_exposed():
    for name in ('init', 'init_after', 'private_message', 'group_message', 'save', 'menu'):
        assert callable(getattr(plugin_main.Event, name, None))


def test_event_does_not_expose_unneeded_callbacks():
    assert not hasattr(plugin_main.Event, 'poke')


def test_init_creates_data_dir_and_default_config():
    event = FakeEvent()
    proc = FakeProc()
    plugin_main.Event.init(event, proc)
    assert Path(config.plugin_data_dir).is_dir()
    assert Path(config.plugin_data_dir, config.global_config_file_name).is_file()
    assert Path(config.plugin_data_dir, config.avatar_folder_name).is_dir()
    assert Path(config.plugin_data_dir, config.reminder_db_file_name).is_file()
    assert Path(config.plugin_data_dir, config.guess_db_file_name).is_file()
    assert Path(config.plugin_data_dir, config.gacha_db_file_name).is_file()
    assert operators.operator_data_info()['builtin'] is True


def test_lifecycle_callbacks_are_safe():
    proc = FakeProc()
    event = FakeEvent()
    plugin_main.Event.init_after(event, proc)
    plugin_main.Event.save(event, proc)
    assert proc.logs


def test_command_parsing_variants():
    info = utils.parse_arknights_command('/方舟 单抽')
    assert info['is_command']
    assert info['subcommand'] == '单抽'
    assert info['argument'] == ''

    info = utils.parse_arknights_command('/方舟 十连 文字')
    assert info['subcommand'] == '十连'
    assert info['argument'] == '文字'

    info = utils.parse_arknights_command('/方舟单抽')
    assert info['is_command']
    assert info['subcommand'] == '单抽'

    info = utils.parse_arknights_command('／方舟 帮助')
    assert info['is_command']
    assert info['subcommand'] == '帮助'

    assert not utils.parse_arknights_command('方舟 单抽')['is_command']
    assert not utils.parse_arknights_command('你好')['is_command']
    assert not utils.parse_arknights_command('/方舟')['is_command']
    assert not utils.parse_arknights_command('/other 单抽')['is_command']


def test_non_command_message_is_silent():
    event = FakeEvent(message='今天天气不错')
    plugin_main.Event.group_message(event, FakeProc())
    assert event.replies == []


def test_at_other_user_is_ignored():
    event = FakeEvent(message='[OP:at,id=99999,name=other] /方舟 帮助')
    plugin_main.Event.group_message(event, FakeProc())
    assert event.replies == []


def test_at_self_and_reply_prefix_are_stripped():
    event = FakeEvent(message='[OP:reply,id=123][OP:at,id=10001,name=tester] /方舟 帮助')
    plugin_main.Event.group_message(event, FakeProc())
    assert len(event.replies) == 1
    assert '方舟助手' in event.replies[0]


def test_qq_at_bot_flag_and_name_match_are_recognized():
    event = FakeEvent(message='[OP:at,id=3CF645D2184832C2285266BE8970AA1,name=超大青果酱] /方舟 帮助')
    event.platform = {'platform': 'qq', 'sdk': 'qqGuildv2_link', 'model': 'default'}
    event.bot_info.hash = 'qq-at-flag-bot-hash'
    event.data.extend = {'qq_at_bot': True, 'flag_from_qq': True}
    plugin_main.Event.group_message(event, FakeProc())
    assert event.replies and '方舟助手' in event.replies[-1]

    name_event = FakeEvent(message='[OP:at,id=3CF645D2184832C2285266BE8970AA1,name=超大青果酱] /方舟 帮助')
    name_event.platform = {'platform': 'qq', 'sdk': 'qqGuildv2_link', 'model': 'default'}
    name_event.bot_info.hash = 'qq-name-bot-hash'
    name_event.data.extend = {'flag_from_qq': True}
    name_event.get_login_info = lambda: {'active': True, 'data': {'name': '超大青果酱', 'id': '6097069013434874784'}}
    plugin_main.Event.group_message(name_event, FakeProc())
    assert name_event.replies and '方舟助手' in name_event.replies[-1]

    other_event = FakeEvent(message='[OP:at,id=abc,name=其他人] /方舟 帮助')
    other_event.platform = {'platform': 'qq', 'sdk': 'qqGuildv2_link', 'model': 'default'}
    other_event.bot_info.hash = 'qq-name-bot-hash'
    other_event.data.extend = {'flag_from_qq': True, 'qq_at_bot': False}
    plugin_main.Event.group_message(other_event, FakeProc())
    assert other_event.replies == []

    broken_login_event = FakeEvent(message='[OP:at,id=abc,name=超大青果酱] /方舟 帮助')
    broken_login_event.platform = {'platform': 'qq', 'sdk': 'qqGuildv2_link', 'model': 'default'}
    broken_login_event.bot_info.hash = 'qq-broken-login-bot-hash'
    broken_login_event.data.extend = {}

    def raising_login_info():
        raise RuntimeError('login info down')

    broken_login_event.get_login_info = raising_login_info
    plugin_main.Event.group_message(broken_login_event, FakeProc())
    assert broken_login_event.replies == []

    event = FakeEvent()
    event.data.extend = {'sub_self_id': 'sub-self-9'}
    assert 'sub-self-9' in utils.get_current_bot_target_ids(event)


def test_help_and_status():
    proc = FakeProc()
    event = FakeEvent(message='/方舟 帮助')
    plugin_main.Event.private_message(event, proc)
    assert '单抽' in event.replies[-1]
    assert gacha.BUILTIN_POOL.name in event.replies[-1]

    event = FakeEvent(message='/方舟 状态')
    plugin_main.Event.private_message(event, proc)
    status_text = event.replies[-1]
    assert '状态' in status_text
    assert '连续未出6★' in status_text
    assert gacha.BUILTIN_POOL.name in status_text


def test_unknown_subcommand_replies_hint():
    event = FakeEvent(message='/方舟 不存在')
    plugin_main.Event.private_message(event, FakeProc())
    assert '未知指令' in event.replies[-1]


def test_single_draw_text_mode_updates_persisted_state():
    proc = FakeProc()
    event = FakeEvent(message='/方舟 单抽 文字')
    plugin_main.Event.group_message(event, proc)
    reply_text = event.replies[-1]
    assert '【寻访结果' in reply_text
    assert '单抽' in reply_text
    assert '连续未出6★' in reply_text
    stored, error_text = storage.load_user_state(proc, event, gacha.default_pool())
    assert error_text is None
    assert stored['total_draws'] == 1

    event2 = FakeEvent(message='/方舟 十连 文字')
    plugin_main.Event.group_message(event2, proc)
    stored, error_text = storage.load_user_state(proc, event2, gacha.default_pool())
    assert error_text is None
    assert stored['total_draws'] == 11


def test_ten_draw_text_lists_operators():
    proc = FakeProc()
    event = FakeEvent(message='/方舟 十连 文字')
    plugin_main.Event.group_message(event, proc)
    assert '十连' in event.replies[-1]


def test_default_output_mode_comes_from_global_config(monkeypatch):
    monkeypatch.setattr(image, 'load_avatar', lambda *args, **kwargs: None)
    monkeypatch.setattr(image, '_load_elite_art', lambda *args, **kwargs: None)
    proc = FakeProc()

    event = FakeEvent(message='/方舟 单抽')
    plugin_main.Event.group_message(event, proc)
    assert event.replies[-1].startswith('[OP:image,file=base64://')

    storage.save_global_config({'default_output_mode': 'text'})
    event_text = FakeEvent(message='/方舟 单抽')
    plugin_main.Event.group_message(event_text, proc)
    assert '【寻访结果' in event_text.replies[-1]

    event_image = FakeEvent(message='/方舟 单抽 图片')
    plugin_main.Event.group_message(event_image, proc)
    assert event_image.replies[-1].startswith('[OP:image,file=base64://')


def test_global_text_mode_and_per_command_image_override():
    proc = FakeProc()
    draw_event = FakeEvent(message='/方舟 十连 文字')
    plugin_main.Event.group_message(draw_event, proc)
    storage.save_global_config({'default_output_mode': 'text'})

    event = FakeEvent(message='/方舟 干员 阿米娅')
    plugin_main.Event.private_message(event, proc)
    assert not event.replies[-1].startswith('[OP:image')
    assert '天赋：' in event.replies[-1]
    assert '技能：' in event.replies[-1]

    event = FakeEvent(message='/方舟 干员 阿米娅 图片')
    plugin_main.Event.private_message(event, proc)
    assert event.replies[-1].startswith('[OP:image,file=base64://')
    _assert_reply_png(event.replies[-1])

    event = FakeEvent(message='/方舟 材料 阿米娅')
    plugin_main.Event.private_message(event, proc)
    assert not event.replies[-1].startswith('[OP:image')
    assert '精英一：' in event.replies[-1]

    event = FakeEvent(message='/方舟 材料 阿米娅 图片')
    plugin_main.Event.private_message(event, proc)
    assert event.replies[-1].startswith('[OP:image,file=base64://')
    _assert_reply_png(event.replies[-1])

    event = FakeEvent(message='/方舟 公招 高级资深 术师')
    plugin_main.Event.private_message(event, proc)
    assert not event.replies[-1].startswith('[OP:image')
    assert '【公招计算】标签：高级资深干员、术师干员' in event.replies[-1]
    assert '必出 6★ 干员' in event.replies[-1]

    event = FakeEvent(message='/方舟 公招 高级资深 术师 图片')
    plugin_main.Event.private_message(event, proc)
    assert event.replies[-1].startswith('[OP:image,file=base64://')
    _assert_reply_png(event.replies[-1])

    event = FakeEvent(message='/方舟 记录 5')
    plugin_main.Event.private_message(event, proc)
    assert not event.replies[-1].startswith('[OP:image')
    assert '【最近抽卡记录】' in event.replies[-1]

    event = FakeEvent(message='/方舟 记录 5 图片')
    plugin_main.Event.private_message(event, proc)
    assert event.replies[-1].startswith('[OP:image,file=base64://')
    _assert_reply_png(event.replies[-1])

    event = FakeEvent(message='/方舟 统计')
    plugin_main.Event.private_message(event, proc)
    assert not event.replies[-1].startswith('[OP:image')
    assert '【寻访统计】' in event.replies[-1]
    assert '累计抽卡：10 抽' in event.replies[-1]

    event = FakeEvent(message='/方舟 统计 图片')
    plugin_main.Event.private_message(event, proc)
    assert event.replies[-1].startswith('[OP:image,file=base64://')
    _assert_reply_png(event.replies[-1])

    event = FakeEvent(message='/方舟 box')
    plugin_main.Event.private_message(event, proc)
    assert not event.replies[-1].startswith('[OP:image')
    assert '【干员 Box】' in event.replies[-1]

    event = FakeEvent(message='/方舟 box 图片')
    plugin_main.Event.private_message(event, proc)
    assert event.replies[-1].startswith('[OP:image,file=base64://')
    _assert_reply_png(event.replies[-1])

    storage.save_global_config({'default_output_mode': 'image'})
    event = FakeEvent(message='/方舟 干员 阿米娅 文字')
    plugin_main.Event.private_message(event, proc)
    assert not event.replies[-1].startswith('[OP:image')
    assert '天赋：' in event.replies[-1]

    event = FakeEvent(message='/方舟 记录 文字')
    plugin_main.Event.private_message(event, proc)
    assert not event.replies[-1].startswith('[OP:image')
    assert '【最近抽卡记录】' in event.replies[-1]


def test_guess_images_follow_default_output_mode(monkeypatch):
    _use_amiya_as_answer(monkeypatch)
    calls = []
    monkeypatch.setattr(
        image,
        'render_single_profile',
        lambda *args, **kwargs: calls.append(1) or b'fake-single-image',
    )
    storage.save_global_config({'default_output_mode': 'text'})
    proc = FakeProc()

    event = FakeEvent(message='/方舟 猜干员 开始')
    plugin_main.Event.private_message(event, proc)
    assert '已开始猜干员' in event.replies[-1]

    event = FakeEvent(message='/方舟 猜干员 银灰')
    plugin_main.Event.private_message(event, proc)
    assert not event.replies[-1].startswith('[OP:image')
    assert '不是【银灰】' in event.replies[-1]

    event = FakeEvent(message='/方舟 猜干员 提示')
    plugin_main.Event.private_message(event, proc)
    assert not event.replies[-1].startswith('[OP:image')
    assert '提示 1/2' in event.replies[-1]

    event = FakeEvent(message='/方舟 猜干员 Amiya')
    plugin_main.Event.private_message(event, proc)
    assert not event.replies[-1].startswith('[OP:image')
    assert '猜对了！答案就是 【阿米娅】' in event.replies[-1]
    assert calls == []

    event = FakeEvent(message='/方舟 猜干员 开始')
    plugin_main.Event.private_message(event, proc)
    event = FakeEvent(message='/方舟 猜干员 放弃')
    plugin_main.Event.private_message(event, proc)
    assert not event.replies[-1].startswith('[OP:image')
    assert '已放弃本次猜干员，答案是 【阿米娅】' in event.replies[-1]
    assert calls == []


def test_image_mode_reply_is_valid_jpeg(monkeypatch):
    monkeypatch.setattr(image, 'load_avatar', lambda *args, **kwargs: None)
    proc = FakeProc()
    event = FakeEvent(message='/方舟 十连 图片')
    plugin_main.Event.group_message(event, proc)
    reply_text = event.replies[-1]
    assert reply_text.startswith('[OP:image,file=base64://')
    b64 = reply_text.split('base64://', 1)[1].split('\n', 1)[0]
    with Image.open(io.BytesIO(base64.b64decode(b64))) as rendered:
        assert rendered.size == (image.CANVAS_WIDTH, image.CANVAS_HEIGHT)


def test_single_draw_image_scene(monkeypatch):
    if image.find_font_path() is None:
        pytest.skip('当前环境没有中文字体，单抽画面会回退为卡片放大')
    fake_art = Image.new('RGBA', (400, 400), (120, 80, 40, 200))
    monkeypatch.setattr(image, '_load_elite_art', lambda operator, art_dir: fake_art)
    proc = FakeProc()
    event = FakeEvent(message='/方舟 单抽 图片')
    plugin_main.Event.group_message(event, proc)
    reply_text = event.replies[-1]
    assert reply_text.startswith('[OP:image,file=base64://')
    assert '连续未出6★' in reply_text
    b64 = reply_text.split('base64://', 1)[1].split('\n', 1)[0]
    with Image.open(io.BytesIO(base64.b64decode(b64))) as rendered:
        assert rendered.size == (image.CANVAS_WIDTH, image.CANVAS_HEIGHT)


def test_invalid_output_argument_replies_usage():
    event = FakeEvent(message='/方舟 十连 动图')
    plugin_main.Event.group_message(event, FakeProc())
    assert '未知的输出模式参数' in event.replies[-1]


def test_image_render_failure_falls_back_to_text(monkeypatch):
    def broken_render(*args, **kwargs):
        raise RuntimeError('pil broken')

    monkeypatch.setattr(message.image, 'render_result', broken_render)
    proc = FakeProc()
    event = FakeEvent(message='/方舟 单抽 图片')
    plugin_main.Event.group_message(event, proc)
    reply_text = event.replies[-1]
    assert '【寻访结果' in reply_text
    assert '图片生成失败' in reply_text


def test_save_failure_is_reported_to_user(monkeypatch):
    proc = FakeProc()
    monkeypatch.setattr(storage, 'save_user_state', lambda *args, **kwargs: False)
    event = FakeEvent(message='/方舟 单抽 文字')
    plugin_main.Event.group_message(event, proc)
    assert '保底状态保存失败' in event.replies[-1]
    assert '【寻访结果' in event.replies[-1]


def test_load_failure_is_reported_to_user(monkeypatch):
    def broken_open():
        raise OSError('db down')

    monkeypatch.setattr(storage, '_open_gacha_db', broken_open)
    proc = FakeProc()
    event = FakeEvent(message='/方舟 单抽 文字')
    plugin_main.Event.group_message(event, proc)
    assert '读取保底状态失败' in event.replies[-1]


def test_status_reports_load_failure(monkeypatch):
    def broken_open():
        raise OSError('db down')

    monkeypatch.setattr(storage, '_open_gacha_db', broken_open)
    proc = FakeProc()
    event = FakeEvent(message='/方舟 状态')
    plugin_main.Event.group_message(event, proc)
    assert '读取保底状态失败' in event.replies[-1]


def test_internal_error_is_reported(monkeypatch):
    def broken_dispatch(plugin_event, Proc):
        raise RuntimeError('boom')

    monkeypatch.setattr(message, 'dispatch_message', broken_dispatch)
    event = FakeEvent(message='/方舟 帮助')
    plugin_main.Event.group_message(event, FakeProc())
    assert '内部错误' in event.replies[-1]


def test_image_reply_disables_log_for_base64(monkeypatch):
    monkeypatch.setattr(image, 'load_avatar', lambda *args, **kwargs: None)
    proc = FakeProc()
    event = FakeEvent(message='/方舟 十连 图片')
    plugin_main.Event.group_message(event, proc)
    assert event.reply_kwargs[-1].get('flag_log') is False
    assert event.replies[-1].startswith('[OP:image,file=base64://')


def test_pool_list_and_switch_commands():
    proc = FakeProc()
    pools = gacha.list_pools()
    event = FakeEvent(message='/方舟 卡池')
    plugin_main.Event.group_message(event, proc)
    reply_text = event.replies[-1]
    assert '卡池列表' in reply_text
    assert pools[0].name in reply_text

    if len(pools) < 2:
        pytest.skip('内置卡池不足 2 个')
    event_switch = FakeEvent(message='/方舟 卡池 2')
    plugin_main.Event.group_message(event_switch, proc)
    assert f'已切换到卡池：{pools[1].name}' in event_switch.replies[-1]
    state, error_text = storage.load_user_state(proc, event_switch, gacha.default_pool())
    assert error_text is None
    assert state['selected_pool_id'] == pools[1].pool_id

    event_switch2 = FakeEvent(message=f'/方舟 卡池 {pools[0].name}')
    plugin_main.Event.group_message(event_switch2, proc)
    assert f'已切换到卡池：{pools[0].name}' in event_switch2.replies[-1]


def test_pool_switch_not_found():
    proc = FakeProc()
    event = FakeEvent(message='/方舟 卡池 不存在的池子')
    plugin_main.Event.group_message(event, proc)
    assert '没有找到卡池' in event.replies[-1]


def test_draw_uses_selected_pool():
    proc = FakeProc()
    pools = gacha.list_pools()
    if len(pools) < 2:
        pytest.skip('内置卡池不足 2 个')
    switch_event = FakeEvent(message='/方舟 卡池 2')
    plugin_main.Event.group_message(switch_event, proc)
    draw_event = FakeEvent(message='/方舟 单抽 文字')
    plugin_main.Event.group_message(draw_event, proc)
    assert pools[1].name in draw_event.replies[-1]


def test_draw_records_history_and_history_commands():
    proc = FakeProc()
    draw_event = FakeEvent(message='/方舟 十连 文字')
    plugin_main.Event.group_message(draw_event, proc)

    record_event = FakeEvent(message='/方舟 记录 5')
    plugin_main.Event.group_message(record_event, proc)
    records_text = record_event.replies[-1]
    assert records_text.startswith('[OP:image,file=base64://')
    assert '最近抽卡记录' in records_text
    assert '累计 10 抽' in records_text
    _assert_reply_png(records_text)

    stats_event = FakeEvent(message='/方舟 统计')
    plugin_main.Event.group_message(stats_event, proc)
    stats_text = stats_event.replies[-1]
    assert stats_text.startswith('[OP:image,file=base64://')
    assert '寻访统计' in stats_text
    assert '累计 10 抽' in stats_text
    _assert_reply_png(stats_text)

    box_event = FakeEvent(message='/方舟 box')
    plugin_main.Event.group_message(box_event, proc)
    assert box_event.replies[-1].startswith('[OP:image,file=base64://')
    assert '干员 Box' in box_event.replies[-1]
    _assert_reply_png(box_event.replies[-1])


def test_history_commands_when_empty_and_invalid():
    proc = FakeProc()
    event = FakeEvent(message='/方舟 记录')
    plugin_main.Event.group_message(event, proc)
    assert '还没有抽卡记录' in event.replies[-1]

    stats_event = FakeEvent(message='/方舟 统计')
    plugin_main.Event.group_message(stats_event, proc)
    assert '还没有抽卡记录' in stats_event.replies[-1]

    box_event = FakeEvent(message='/方舟 box')
    plugin_main.Event.group_message(box_event, proc)
    assert '还没有获得任何干员' in box_event.replies[-1]

    bad_event = FakeEvent(message='/方舟 记录 abc')
    plugin_main.Event.group_message(bad_event, proc)
    assert '用法' in bad_event.replies[-1]


def _set_update_command_switches(pool_enable=False, operator_enable=False):
    config_data = storage.load_global_config()
    config_data['pool_update_command_enable'] = pool_enable
    config_data['operator_update_command_enable'] = operator_enable
    assert storage.save_global_config(config_data) is True


def test_update_commands_disabled_by_default_and_help_hidden(monkeypatch):
    proc = FakeProc()
    storage.ensure_data_dir()
    storage.ensure_global_config()

    def forbidden(*args, **kwargs):
        raise AssertionError('更新指令未开启时不应触发网络')

    monkeypatch.setattr(pools_update, 'fetch_active_pools', forbidden)
    monkeypatch.setattr(operators_update, 'fetch_operator_payload', forbidden)

    help_event = FakeEvent(message='/方舟 帮助')
    plugin_main.Event.private_message(help_event, proc)
    help_text = help_event.replies[-1]
    assert '卡池更新' not in help_text
    assert '干员更新' not in help_text

    for message_text, expected in (
        ('/方舟 卡池更新', '卡池更新指令未启用'),
        ('/方舟 更新卡池', '卡池更新指令未启用'),
        ('/方舟 卡池 更新', '卡池更新指令未启用'),
        ('/方舟 干员更新', '干员更新指令未启用'),
        ('/方舟 更新干员', '干员更新指令未启用'),
    ):
        event = FakeEvent(message=message_text)
        plugin_main.Event.private_message(event, proc)
        assert expected in event.replies[-1]

    _set_update_command_switches(pool_enable=True, operator_enable=False)
    help_event = FakeEvent(message='/方舟 帮助')
    plugin_main.Event.private_message(help_event, proc)
    assert '/方舟 卡池更新' in help_event.replies[-1]
    assert '/方舟 干员更新' not in help_event.replies[-1]
    disabled_operator = FakeEvent(message='/方舟 干员更新')
    plugin_main.Event.private_message(disabled_operator, proc)
    assert '干员更新指令未启用' in disabled_operator.replies[-1]

    _set_update_command_switches(pool_enable=False, operator_enable=True)
    help_event = FakeEvent(message='/方舟 帮助')
    plugin_main.Event.private_message(help_event, proc)
    assert '/方舟 卡池更新' not in help_event.replies[-1]
    assert '/方舟 干员更新' in help_event.replies[-1]
    disabled_pool = FakeEvent(message='/方舟 卡池更新')
    plugin_main.Event.private_message(disabled_pool, proc)
    assert '卡池更新指令未启用' in disabled_pool.replies[-1]


def test_pool_update_command_success(monkeypatch):
    proc = FakeProc()
    _set_update_command_switches(pool_enable=True)
    new_pool = {
        'pool_id': 'TEST_UPDATE',
        'name': '更新测试池',
        'rule_type': 'SINGLE',
        'operators': {'3': [{'char_id': 'char_t', 'name': '测试三星'}]},
    }
    monkeypatch.setattr(pools_update, 'fetch_active_pools', lambda timeout=None: [new_pool])
    event = FakeEvent(message='/方舟 卡池更新')
    try:
        plugin_main.Event.group_message(event, proc)
        assert '卡池更新完成' in event.replies[-1]
        assert '更新测试池' in event.replies[-1]
        assert gacha.default_pool().pool_id == 'TEST_UPDATE'
        saved_path = storage.get_user_pools_path()
        assert os.path.isfile(saved_path)
        with open(saved_path, encoding='utf-8') as file_object:
            saved = json.load(file_object)
        assert saved['pools'][0]['pool_id'] == 'TEST_UPDATE'
    finally:
        gacha.load_builtin_pools()


def test_pool_update_command_failure(monkeypatch):
    _set_update_command_switches(pool_enable=True)

    def broken(timeout=None):
        raise RuntimeError('网络错误')

    monkeypatch.setattr(pools_update, 'fetch_active_pools', broken)
    original_ids = [pool.pool_id for pool in gacha.list_pools()]
    event = FakeEvent(message='/方舟 卡池更新')
    plugin_main.Event.group_message(event, FakeProc())
    assert '卡池更新失败' in event.replies[-1]
    assert [pool.pool_id for pool in gacha.list_pools()] == original_ids


def test_init_loads_user_pools():
    try:
        storage.ensure_data_dir()
        payload = {
            'version': 1,
            'pools': [
                {
                    'pool_id': 'USER_POOL',
                    'name': '用户池',
                    'rule_type': 'SINGLE',
                    'operators': {'3': [{'char_id': 'char_u', 'name': '三星'}]},
                }
            ],
        }
        assert utils.save_json_file(storage.get_user_pools_path(), payload) is True
        plugin_main.Event.init(FakeEvent(), FakeProc())
        assert gacha.default_pool().pool_id == 'USER_POOL'
    finally:
        gacha.load_builtin_pools()


def test_pool_status_text():
    pools = gacha.list_pools()
    pool = pools[0]
    if not pool.open_time or not pool.end_time:
        pytest.skip('内置卡池缺少开放时间')
    assert '未开始' in message.pool_status_text(pool, now=pool.open_time - 10)
    assert '进行中' in message.pool_status_text(pool, now=pool.open_time + 1)
    assert '已结束' in message.pool_status_text(pool, now=pool.end_time + 10)


def test_check_and_update_pools_skips_when_active(monkeypatch):
    proc = FakeProc()
    now = int(time.time())
    try:
        active = {
            'pool_id': 'ACTIVE',
            'name': '进行中',
            'rule_type': 'SINGLE',
            'open_time': now - 10,
            'end_time': now + 10000,
            'operators': {'3': [{'char_id': 'c3', 'name': '甲'}]},
        }
        gacha.replace_pools([active])

        def should_not_run(timeout=None):
            raise AssertionError('有开放池时不应请求网络')

        monkeypatch.setattr(pools_update, 'fetch_active_pools', should_not_run)
        message.check_and_update_pools(proc)
        assert gacha.default_pool().pool_id == 'ACTIVE'
    finally:
        gacha.load_builtin_pools()


def test_check_and_update_pools_updates_when_expired(monkeypatch):
    proc = FakeProc()
    now = int(time.time())
    try:
        expired = {
            'pool_id': 'EXPIRED',
            'name': '已过期',
            'rule_type': 'SINGLE',
            'open_time': now - 1000,
            'end_time': now - 10,
            'operators': {'3': [{'char_id': 'c3b', 'name': '乙'}]},
        }
        gacha.replace_pools([expired])
        fresh = {
            'pool_id': 'FRESH',
            'name': '新池',
            'rule_type': 'SINGLE',
            'open_time': now - 10,
            'end_time': now + 10000,
            'operators': {'3': [{'char_id': 'c3c', 'name': '丙'}]},
        }
        monkeypatch.setattr(pools_update, 'fetch_active_pools', lambda timeout=None: [fresh])
        message.check_and_update_pools(proc)
        assert gacha.default_pool().pool_id == 'FRESH'
        assert os.path.isfile(storage.get_user_pools_path())
    finally:
        gacha.load_builtin_pools()


def test_check_and_update_pools_force_and_failure(monkeypatch):
    proc = FakeProc()
    now = int(time.time())
    try:
        active = {
            'pool_id': 'ACTIVE2',
            'name': '进行中',
            'rule_type': 'SINGLE',
            'open_time': now - 10,
            'end_time': now + 10000,
            'operators': {'3': [{'char_id': 'c3d', 'name': '丁'}]},
        }
        gacha.replace_pools([active])
        calls = []

        def failing_fetch(timeout=None):
            calls.append(1)
            raise RuntimeError('网络错误')

        monkeypatch.setattr(pools_update, 'fetch_active_pools', failing_fetch)
        message.check_and_update_pools(proc, force=True)
        assert calls
        assert gacha.default_pool().pool_id == 'ACTIVE2'
    finally:
        gacha.load_builtin_pools()


def test_init_starts_background_updates(background_update_stub):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)
    assert background_update_stub['calls'] == [proc]


def test_start_background_updates_is_async_and_non_blocking(monkeypatch, background_update_stub):
    proc = FakeProc()
    started = []
    finished = []
    release = threading.Event()

    def fake_pool_update(p):
        started.append('pool')
        release.wait(2)
        finished.append('pool')

    def fake_operator_update(p):
        started.append('operator')
        release.wait(2)
        finished.append('operator')

    monkeypatch.setattr(message, 'check_and_update_pools', fake_pool_update)
    monkeypatch.setattr(message, 'check_and_update_operators', fake_operator_update)
    begin = time.monotonic()
    threads = background_update_stub['original'](proc)
    elapsed = time.monotonic() - begin
    try:
        assert elapsed < 0.5
        deadline = time.monotonic() + 2
        while len(started) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert sorted(started) == ['operator', 'pool']
        assert len(threads) == 2
        assert all(thread.daemon for thread in threads)
        assert finished == []
        release.set()
        for thread in threads:
            thread.join(2)
        assert sorted(finished) == ['operator', 'pool']
    finally:
        release.set()
        for thread in threads:
            thread.join(2)


def test_background_update_task_logs_exception():
    proc = FakeProc()

    def failing_target():
        raise RuntimeError('boom')

    message._run_update_task(proc, 'test_task', failing_target)
    assert any('后台更新任务 test_task 异常' in text for _, text in proc.logs)


def test_scheduled_tasks_declared_when_schedule_api_available():
    if plugin_main.scheduleAPI is None:
        pytest.skip('当前测试环境的 OlivOS 核心不含 scheduleAPI')
    assert callable(getattr(plugin_main.Event, 'daily_pool_update', None))
    assert callable(getattr(plugin_main.Event, 'pool_auto_check', None))
    assert callable(getattr(plugin_main.Event, 'reminder_tick', None))
    assert callable(getattr(plugin_main.Event, 'operator_auto_check', None))


def test_operator_command_profile_usage_and_not_found():
    proc = FakeProc()

    event = FakeEvent(message='/方舟 干员')
    plugin_main.Event.private_message(event, proc)
    assert '用法：/方舟 干员 <名称>' in event.replies[-1]

    event = FakeEvent(message='/方舟 干员 阿米娅')
    plugin_main.Event.private_message(event, proc)
    profile = event.replies[-1]
    assert profile.startswith('[OP:image,file=base64://')
    assert '【阿米娅】★★★★★ 术师·中坚术师' in profile
    _assert_reply_png(profile)

    event = FakeEvent(message='/方舟 干员 绝对不存在的干员')
    plugin_main.Event.private_message(event, proc)
    assert '没有找到干员：绝对不存在的干员' in event.replies[-1]


def test_operator_card_image_failure_falls_back_to_text(monkeypatch):
    proc = FakeProc()
    monkeypatch.setattr(message.card_image, 'render_operator_profile', lambda *args, **kwargs: None)
    event = FakeEvent(message='/方舟 干员 阿米娅')
    plugin_main.Event.private_message(event, proc)
    profile = event.replies[-1]
    assert not profile.startswith('[OP:image')
    assert '天赋：' in profile
    assert '技能：' in profile

    def broken_render(*args, **kwargs):
        raise RuntimeError('card broken')

    monkeypatch.setattr(message.card_image, 'render_operator_profile', broken_render)
    event = FakeEvent(message='/方舟 干员 阿米娅')
    plugin_main.Event.private_message(event, proc)
    profile = event.replies[-1]
    assert not profile.startswith('[OP:image')
    assert '天赋：' in profile
    assert any('干员档案图片生成失败' in text for _, text in proc.logs)


def test_operator_command_alias_and_multiple_matches():
    proc = FakeProc()
    event = FakeEvent(message='/方舟 干员查询 凯尔')
    plugin_main.Event.private_message(event, proc)
    multi_text = event.replies[-1]
    assert '匹配到' in multi_text
    assert '凯尔希' in multi_text

    event = FakeEvent(message='/方舟 干员 a')
    plugin_main.Event.private_message(event, proc)
    many_text = event.replies[-1]
    assert '匹配到' in many_text
    assert '…… 共' in many_text


def test_materials_command_usage_profile_and_not_found():
    proc = FakeProc()

    event = FakeEvent(message='/方舟 材料')
    plugin_main.Event.private_message(event, proc)
    assert '用法：/方舟 材料 <名称>' in event.replies[-1]

    event = FakeEvent(message='/方舟 培养 阿米娅')
    plugin_main.Event.private_message(event, proc)
    materials = event.replies[-1]
    assert materials.startswith('[OP:image,file=base64://')
    assert '【阿米娅 · 培养材料】' in materials
    _assert_reply_png(materials)

    event = FakeEvent(message='/方舟 养成 绝对不存在的干员')
    plugin_main.Event.private_message(event, proc)
    assert '没有找到干员：绝对不存在的干员' in event.replies[-1]


def test_sanity_command():
    proc = FakeProc()

    event = FakeEvent(message='/方舟 理智')
    plugin_main.Event.private_message(event, proc)
    assert '用法：/方舟 理智 <当前理智> [上限]' in event.replies[-1]

    event = FakeEvent(message='/方舟 理智 30')
    plugin_main.Event.private_message(event, proc)
    result = event.replies[-1]
    assert '当前理智：30 / 135（还差 105 点）' in result
    assert '10 小时 30 分钟' in result
    assert '预计回满：' in result

    event = FakeEvent(message='/方舟 理智 100 200')
    plugin_main.Event.private_message(event, proc)
    assert '当前理智：100 / 200（还差 100 点）' in event.replies[-1]

    event = FakeEvent(message='/方舟 理智 135')
    plugin_main.Event.private_message(event, proc)
    assert '已满' in event.replies[-1]

    event = FakeEvent(message='/方舟 理智 abc')
    plugin_main.Event.private_message(event, proc)
    assert '用法：/方舟 理智' in event.replies[-1]

    event = FakeEvent(message='/方舟 理智 200 135')
    plugin_main.Event.private_message(event, proc)
    assert '参数有误' in event.replies[-1]

    event = FakeEvent(message='/方舟 理智 30 135 1')
    plugin_main.Event.private_message(event, proc)
    assert '用法：/方舟 理智' in event.replies[-1]


def test_orundum_command():
    proc = FakeProc()

    event = FakeEvent(message='/方舟 合成玉')
    plugin_main.Event.private_message(event, proc)
    result = event.replies[-1]
    assert '【合成玉计算】7 天' in result
    assert '合计：3000 合成玉（5 抽）' in result

    event = FakeEvent(message='/方舟 玉 10')
    plugin_main.Event.private_message(event, proc)
    result = event.replies[-1]
    assert '【合成玉计算】10 天' in result
    assert '合计：3300 合成玉（5 抽，余 300）' in result

    event = FakeEvent(message='/方舟 合成玉 0')
    plugin_main.Event.private_message(event, proc)
    assert '参数有误' in event.replies[-1]

    event = FakeEvent(message='/方舟 合成玉 abc')
    plugin_main.Event.private_message(event, proc)
    assert '参数有误' in event.replies[-1]

    event = FakeEvent(message='/方舟 合成玉 7 8')
    plugin_main.Event.private_message(event, proc)
    assert '用法：/方舟 合成玉' in event.replies[-1]


def test_recruit_command_usage_unknown_and_limit():
    proc = FakeProc()

    event = FakeEvent(message='/方舟 公招')
    plugin_main.Event.private_message(event, proc)
    usage = event.replies[-1]
    assert '用法：/方舟 公招' in usage
    assert '可用标签：' in usage

    event = FakeEvent(message='/方舟 公招 不存在的标签 输出')
    plugin_main.Event.private_message(event, proc)
    unknown = event.replies[-1]
    assert '未知标签：不存在的标签' in unknown
    assert '可用标签：' in unknown

    event = FakeEvent(message='/方舟 公招 近战位 远程位 输出 生存')
    plugin_main.Event.private_message(event, proc)
    assert '最多同时选择 3 个标签' in event.replies[-1]


def test_recruit_command_calculates_with_aliases_and_dedup():
    proc = FakeProc()

    event = FakeEvent(message='/方舟 公招 高级资深 术师')
    plugin_main.Event.private_message(event, proc)
    result = event.replies[-1]
    assert result.startswith('[OP:image,file=base64://')
    assert '【公招计算】标签：高级资深干员、术师干员' in result
    _assert_reply_png(result)

    event = FakeEvent(message='/方舟 公开招募 资深 医疗 治疗')
    plugin_main.Event.private_message(event, proc)
    result = event.replies[-1]
    assert result.startswith('[OP:image,file=base64://')
    assert '【公招计算】标签：资深干员、医疗干员、治疗' in result
    _assert_reply_png(result)

    event = FakeEvent(message='/方舟 招募 近战 输出 群攻')
    plugin_main.Event.private_message(event, proc)
    result = event.replies[-1]
    assert result.startswith('[OP:image,file=base64://')
    assert '【公招计算】标签：近战位、输出、群攻' in result
    _assert_reply_png(result)

    event = FakeEvent(message='/方舟 公招 近战 近战位 输出 生存')
    plugin_main.Event.private_message(event, proc)
    result = event.replies[-1]
    assert result.startswith('[OP:image,file=base64://')
    assert '【公招计算】标签：近战位、输出、生存' in result
    _assert_reply_png(result)


def test_sanity_reminder_and_management_commands():
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)

    event = FakeEvent(message='/方舟 理智提醒')
    plugin_main.Event.private_message(event, proc)
    assert '用法：/方舟 理智提醒' in event.replies[-1]

    event = FakeEvent(message='/方舟 理智提醒 200 135')
    plugin_main.Event.private_message(event, proc)
    assert '参数有误' in event.replies[-1]

    event = FakeEvent(message='/方舟 理智提醒 135')
    plugin_main.Event.private_message(event, proc)
    assert '理智已经满了' in event.replies[-1]

    event = FakeEvent(message='/方舟 理智提醒 30 135')
    plugin_main.Event.private_message(event, proc)
    created_text = event.replies[-1]
    assert '已设置理智提醒（#' in created_text
    assert '理智回满时提醒' in created_text

    items = reminders.list_reminders('private', '20002')
    assert len(items) == 1
    assert items[0]['kind'] == 'sanity'
    assert items[0]['bot_hash'] == 'bot-hash'
    assert '理智已回满' in items[0]['message']
    reminder_id = items[0]['id']

    event = FakeEvent(message='/方舟 提醒列表')
    plugin_main.Event.private_message(event, proc)
    listed = event.replies[-1]
    assert f'#{reminder_id} [理智·单次]' in listed
    assert '理智已回满' in listed

    event = FakeEvent(message='/方舟 取消提醒')
    plugin_main.Event.private_message(event, proc)
    assert '用法：/方舟 取消提醒' in event.replies[-1]

    event = FakeEvent(message='/方舟 取消提醒 abc')
    plugin_main.Event.private_message(event, proc)
    assert '用法：/方舟 取消提醒' in event.replies[-1]

    event = FakeEvent(message='/方舟 取消提醒 999')
    plugin_main.Event.private_message(event, proc)
    assert '未找到提醒 #999' in event.replies[-1]

    event = FakeEvent(message='/方舟 取消提醒 全部')
    plugin_main.Event.private_message(event, proc)
    assert '已取消当前会话的 1 条提醒' in event.replies[-1]

    event = FakeEvent(message='/方舟 提醒列表')
    plugin_main.Event.private_message(event, proc)
    assert '还没有待触发的提醒' in event.replies[-1]

    event = FakeEvent(message='/方舟 理智提醒 30')
    event.bot_info = None
    plugin_main.Event.private_message(event, proc)
    assert '无法获取当前会话或机器人信息' in event.replies[-1]


def test_signin_reminder_daily_upsert_and_scope(monkeypatch):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)

    event = FakeEvent(message='/方舟 签到提醒 8：30')
    plugin_main.Event.private_message(event, proc)
    assert '已设置每日签到提醒（#' in event.replies[-1]
    assert '每天 08:30' in event.replies[-1]
    items = reminders.list_reminders('private', '20002')
    assert len(items) == 1
    reminder_id = items[0]['id']

    event = FakeEvent(message='/方舟 签到提醒')
    plugin_main.Event.private_message(event, proc)
    assert '每天 09:00' in event.replies[-1]
    items = reminders.list_reminders('private', '20002')
    assert len(items) == 1
    assert items[0]['id'] == reminder_id
    assert items[0]['due_ts'] >= int(time.time())

    event = FakeEvent(message='/方舟 签到提醒 25:00')
    plugin_main.Event.private_message(event, proc)
    assert '时间格式有误' in event.replies[-1]

    event = FakeEvent(message='/方舟 签到提醒 1 2')
    plugin_main.Event.private_message(event, proc)
    assert '用法：/方舟 签到提醒' in event.replies[-1]

    event = FakeEvent(message='/方舟 签到提醒 07:00', group_id=456)
    plugin_main.Event.group_message(event, proc)
    assert '每天 07:00' in event.replies[-1]
    group_items = reminders.list_reminders('group', '456')
    assert len(group_items) == 1
    assert group_items[0]['send_type'] == 'group'
    assert group_items[0]['target_id'] == '456'

    event = FakeEvent(message='/方舟 取消提醒 全部', group_id=456)
    plugin_main.Event.group_message(event, proc)
    assert '已取消当前会话的 1 条提醒' in event.replies[-1]
    assert reminders.list_reminders('group', '456') == []
    assert len(reminders.list_reminders('private', '20002')) == 1

    event = FakeEvent(message='/方舟 签到提醒 09:00')
    event.bot_info = None
    plugin_main.Event.private_message(event, proc)
    assert '无法获取当前会话或机器人信息' in event.replies[-1]

    event = FakeEvent(message='/方舟 提醒列表')
    event.bot_info = None
    plugin_main.Event.private_message(event, proc)
    assert '无法获取当前会话或机器人信息' in event.replies[-1]

    event = FakeEvent(message='/方舟 取消提醒 全部')
    event.bot_info = None
    plugin_main.Event.private_message(event, proc)
    assert '无法获取当前会话或机器人信息' in event.replies[-1]


def test_check_reminders_handles_success_and_errors(monkeypatch):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)
    context = {
        'user_key': 'qq:20002',
        'bot_hash': 'bot-hash',
        'platform': 'qq',
        'sdk': 'onebot',
        'send_type': 'private',
        'target_id': '20002',
    }
    reminder_id = reminders.add_reminder(context, 'sanity', '到期提醒', due_ts=1)
    sent = []
    monkeypatch.setattr(reminders, 'send_active_message', lambda p, r: sent.append(r['id']) or True)
    assert message.check_reminders(proc) == 1
    assert sent == [reminder_id]
    assert message.check_reminders(proc) == 0

    def raising_process_due(p):
        raise RuntimeError('boom')

    monkeypatch.setattr(reminders, 'process_due', raising_process_due)
    assert message.check_reminders(proc) == 0
    assert any('检查到期提醒异常' in text for _, text in proc.logs)


def _use_amiya_as_answer(monkeypatch):
    amiya = operators.find_operators('阿米娅')[0]
    monkeypatch.setattr(guess, 'choose_operator', lambda rng=None: amiya)
    return amiya


def test_reminder_failure_paths_and_specific_cancel(monkeypatch):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)
    context = {
        'user_key': 'qq:20002',
        'bot_hash': 'bot-hash',
        'platform': 'qq',
        'sdk': 'onebot',
        'send_type': 'private',
        'target_id': '20002',
    }

    original_add = reminders.add_reminder
    monkeypatch.setattr(reminders, 'add_reminder', lambda *args, **kwargs: None)
    event = FakeEvent(message='/方舟 理智提醒 30')
    plugin_main.Event.private_message(event, proc)
    assert '保存提醒失败' in event.replies[-1]
    monkeypatch.setattr(reminders, 'add_reminder', original_add)

    original_upsert = reminders.upsert_daily_reminder
    monkeypatch.setattr(reminders, 'upsert_daily_reminder', lambda *args, **kwargs: None)
    event = FakeEvent(message='/方舟 签到提醒 09:00')
    plugin_main.Event.private_message(event, proc)
    assert '保存提醒失败' in event.replies[-1]
    monkeypatch.setattr(reminders, 'upsert_daily_reminder', original_upsert)

    original_cancel_all = reminders.cancel_all
    monkeypatch.setattr(reminders, 'cancel_all', lambda send_type, target_id: -1)
    event = FakeEvent(message='/方舟 取消提醒 全部')
    plugin_main.Event.private_message(event, proc)
    assert '取消提醒失败' in event.replies[-1]
    monkeypatch.setattr(reminders, 'cancel_all', original_cancel_all)

    reminder_id = reminders.add_reminder(context, 'sanity', '测试提醒', 9999999999)
    event = FakeEvent(message=f'/方舟 取消提醒 {reminder_id}')
    plugin_main.Event.private_message(event, proc)
    assert f'已取消提醒 #{reminder_id}' in event.replies[-1]


def test_signin_reminder_time_parsing_and_next_day(monkeypatch):
    from datetime import datetime as real_datetime

    class _FixedDateTime(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 27, 12, 0, 0)

    monkeypatch.setattr(message, 'datetime', _FixedDateTime)
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)

    event = FakeEvent(message='/方舟 签到提醒 09:00')
    plugin_main.Event.private_message(event, proc)
    assert '每天 09:00，下次 12-28 09:00' in event.replies[-1]

    event = FakeEvent(message='/方舟 签到提醒 5')
    plugin_main.Event.private_message(event, proc)
    assert '每天 05:00' in event.replies[-1]

    event = FakeEvent(message='/方舟 签到提醒 1:2:3')
    plugin_main.Event.private_message(event, proc)
    assert '时间格式有误' in event.replies[-1]

    event = FakeEvent(message='/方舟 签到提醒 ab:cd')
    plugin_main.Event.private_message(event, proc)
    assert '时间格式有误' in event.replies[-1]


def test_guess_operator_game_flow(monkeypatch):
    _use_amiya_as_answer(monkeypatch)
    monkeypatch.setattr(image, 'render_single_profile', lambda *args, **kwargs: b'fake-single-image')
    proc = FakeProc()

    event = FakeEvent(message='/方舟 猜干员')
    plugin_main.Event.private_message(event, proc)
    started = event.replies[-1]
    assert '已开始猜干员！' in started
    assert '提示：' not in started
    assert '发送 /方舟 猜干员 <干员名> 作答' in started
    state, error = storage.load_guess_state(proc, event)
    assert error is None
    assert state['char_id'] == 'char_002_amiya'
    assert state['guesses'] == 0
    assert state['hints'] == 0

    event = FakeEvent(message='/方舟 猜干员 银灰')
    plugin_main.Event.private_message(event, proc)
    wrong_known = event.replies[-1]
    assert '不是【银灰】：答案星级更低' in wrong_known
    assert '分支不同' in wrong_known
    assert '职业' not in wrong_known
    assert '已猜 1 次' in wrong_known
    assert '发送 /方舟 猜干员 提示 可获取提示（剩余 2 条）' in wrong_known
    assert '发送 提示' not in wrong_known

    event = FakeEvent(message='/方舟 猜干员 不存在的人')
    plugin_main.Event.private_message(event, proc)
    wrong_unknown = event.replies[-1]
    assert '没有找到名为「不存在的人」的干员' in wrong_unknown
    assert '本次不计入猜测' in wrong_unknown
    assert '发送 /方舟 猜干员 提示 可获取提示（剩余 2 条）' in wrong_unknown
    state, error = storage.load_guess_state(proc, event)
    assert error is None
    assert state['guesses'] == 1
    assert state['guessed_ids'] == ['char_172_svrash']

    event = FakeEvent(message='/方舟 猜干员 提示')
    plugin_main.Event.private_message(event, proc)
    assert '提示 1/2：位置：远程位' in event.replies[-1]
    assert '分支' not in event.replies[-1]
    assert '阵营' not in event.replies[-1]
    assert '特性' not in event.replies[-1]
    assert '名称' not in event.replies[-1]
    assert '星级' not in event.replies[-1]

    event = FakeEvent(message='/方舟 猜干员 hint')
    plugin_main.Event.private_message(event, proc)
    assert '提示 2/2：星级：★★★★★' in event.replies[-1]
    assert '位置' not in event.replies[-1]
    assert '特性' not in event.replies[-1]
    assert '名称' not in event.replies[-1]

    event = FakeEvent(message='/方舟 猜干员 提示')
    plugin_main.Event.private_message(event, proc)
    assert '提示已经全部用完了（2 条）' in event.replies[-1]
    assert '/方舟 猜干员 放弃' in event.replies[-1]
    assert '发送答案' not in event.replies[-1]
    assert '输入 放弃' not in event.replies[-1]

    event = FakeEvent(message='/方舟 猜干员 Amiya')
    plugin_main.Event.private_message(event, proc)
    assert event.replies[-1].startswith('[OP:image,file=base64://')
    assert '猜对了！答案就是 【阿米娅】★★★★★ 分支：中坚术师' in event.replies[-1]
    assert '共猜了 2 次。' in event.replies[-1]
    assert storage.load_guess_state(proc, event) == (None, None)


def test_guess_guide_uses_full_commands_after_hints_exhausted(monkeypatch):
    _use_amiya_as_answer(monkeypatch)
    proc = FakeProc()

    event = FakeEvent(message='/方舟 猜干员 开始')
    plugin_main.Event.private_message(event, proc)
    for _ in range(2):
        event = FakeEvent(message='/方舟 猜干员 提示')
        plugin_main.Event.private_message(event, proc)

    event = FakeEvent(message='/方舟 猜干员 银灰')
    plugin_main.Event.private_message(event, proc)
    guide = event.replies[-1]
    assert '提示已用完，发送 /方舟 猜干员 放弃 可查看答案。' in guide
    assert '发送 提示' not in guide

    event = FakeEvent(message='/方舟 猜干员 不存在的人')
    plugin_main.Event.private_message(event, proc)
    assert '提示已用完，发送 /方舟 猜干员 放弃 可查看答案。' in event.replies[-1]
    assert '发送 /方舟 猜干员 提示' not in event.replies[-1]


def test_guess_operator_give_up_and_inactive_cases(monkeypatch):
    _use_amiya_as_answer(monkeypatch)
    monkeypatch.setattr(image, 'render_single_profile', lambda *args, **kwargs: b'fake-single-image')
    proc = FakeProc()

    event = FakeEvent(message='/方舟 猜干员 提示')
    plugin_main.Event.private_message(event, proc)
    assert '还没有进行中的猜干员游戏' in event.replies[-1]

    event = FakeEvent(message='/方舟 猜干员 放弃')
    plugin_main.Event.private_message(event, proc)
    assert '还没有进行中的猜干员游戏' in event.replies[-1]

    event = FakeEvent(message='/方舟 猜干员 阿米娅')
    plugin_main.Event.private_message(event, proc)
    assert '还没有进行中的猜干员游戏' in event.replies[-1]

    event = FakeEvent(message='/方舟 猜')
    plugin_main.Event.private_message(event, proc)
    assert '已开始猜干员' in event.replies[-1]

    event = FakeEvent(message='/方舟 猜干员 放弃')
    plugin_main.Event.private_message(event, proc)
    assert event.replies[-1].startswith('[OP:image,file=base64://')
    assert '已放弃本次猜干员，答案是 【阿米娅】' in event.replies[-1]
    assert storage.load_guess_state(proc, event) == (None, None)


def test_guess_operator_invalid_state_and_errors(monkeypatch):
    _use_amiya_as_answer(monkeypatch)
    proc = FakeProc()

    event = FakeEvent(message='/方舟 猜干员')
    plugin_main.Event.private_message(event, proc)
    storage.save_guess_state(proc, event, {'char_id': 'char_missing', 'guesses': 0, 'hints': 0})
    event = FakeEvent(message='/方舟 猜干员 提示')
    plugin_main.Event.private_message(event, proc)
    assert '猜干员进度已失效' in event.replies[-1]
    assert storage.load_guess_state(proc, event) == (None, None)

    with monkeypatch.context() as patch:
        patch.setattr(storage, 'load_guess_state', lambda Proc, plugin_event: (None, 'read boom'))
        event = FakeEvent(message='/方舟 猜干员 提示')
        plugin_main.Event.private_message(event, proc)
        assert '读取猜干员进度失败，请查看日志' in event.replies[-1]

    with monkeypatch.context() as patch:
        patch.setattr(storage, 'save_guess_state', lambda Proc, plugin_event, state: False)
        event = FakeEvent(message='/方舟 猜干员 开始')
        plugin_main.Event.private_message(event, proc)
        assert '保存猜干员进度失败，请查看日志' in event.replies[-1]


def _amiya_operator_payload(name: str, generated_at: int) -> dict:
    entries = operators.load_builtin_operators()
    amiya = entries['char_002_amiya']
    entry = copy.deepcopy(amiya)
    entry['name'] = name
    return {
        'version': 1,
        'generated_at': generated_at,
        'source': 'test',
        'operators': {entry['char_id']: entry},
    }


def test_init_loads_newer_user_operators_and_falls_back():
    try:
        plugin_main.Event.init(FakeEvent(), FakeProc())
        os.makedirs(config.plugin_data_dir, exist_ok=True)
        user_path = Path(storage.get_user_operators_path())

        user_path.write_text(
            json.dumps(_amiya_operator_payload('用户版阿米娅', int(time.time()) + 1000), ensure_ascii=False),
            encoding='utf-8',
        )
        proc = FakeProc()
        plugin_main.Event.init(FakeEvent(), proc)
        assert operators.operator_data_info()['builtin'] is False
        event = FakeEvent(message='/方舟 干员 用户版阿米娅')
        plugin_main.Event.private_message(event, proc)
        assert '【用户版阿米娅】' in event.replies[-1]
        assert any('已载入用户干员数据（1 名干员' in text for _, text in proc.logs)

        user_path.write_text(
            json.dumps(_amiya_operator_payload('旧版阿米娅', 1), ensure_ascii=False),
            encoding='utf-8',
        )
        proc = FakeProc()
        plugin_main.Event.init(FakeEvent(), proc)
        assert operators.operator_data_info()['builtin'] is True
        assert operators.get_operator('char_002_amiya')['name'] == '阿米娅'
        assert any('内置干员数据不早于用户数据' in text for _, text in proc.logs)

        user_path.write_text('{bad json', encoding='utf-8')
        proc = FakeProc()
        plugin_main.Event.init(FakeEvent(), proc)
        assert operators.get_operator('char_002_amiya')['name'] == '阿米娅'

        invalid = _amiya_operator_payload('无效版阿米娅', int(time.time()) + 1000)
        invalid['operators'] = {}
        user_path.write_text(json.dumps(invalid, ensure_ascii=False), encoding='utf-8')
        proc = FakeProc()
        plugin_main.Event.init(FakeEvent(), proc)
        assert operators.get_operator('char_002_amiya')['name'] == '阿米娅'
        assert any('用户干员数据无效' in text for _, text in proc.logs)
    finally:
        operators.load_builtin_operators()


def test_check_and_update_operators(monkeypatch):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)
    calls = []
    updated_payload = _amiya_operator_payload('自动更新版阿米娅', int(time.time()))
    monkeypatch.setattr(
        operators_update,
        'fetch_operator_payload',
        lambda: calls.append(1) or copy.deepcopy(updated_payload),
    )
    try:
        message.check_and_update_operators(proc)
        assert calls == []

        monkeypatch.setattr(operators, 'operator_data_generated_at', lambda: 1)
        message.check_and_update_operators(proc)
        assert calls == [1]
        assert Path(storage.get_user_operators_path()).is_file()
        assert operators.get_operator('char_002_amiya')['name'] == '自动更新版阿米娅'
        assert any('自动更新干员数据完成' in text for _, text in proc.logs)

        def failing_fetch():
            raise RuntimeError('网络错误')

        monkeypatch.setattr(operators_update, 'fetch_operator_payload', failing_fetch)
        message.check_and_update_operators(proc)
        assert operators.get_operator('char_002_amiya')['name'] == '自动更新版阿米娅'
        assert any('自动更新干员数据失败' in text for _, text in proc.logs)
    finally:
        operators.load_builtin_operators()


def test_plugin_without_builtin_data_waits_for_sync(monkeypatch):
    proc = FakeProc()
    original_text = operators._RAW_TEXT
    try:
        operators._RAW_TEXT = ''
        operators._OPERATORS = None
        plugin_main.Event.init(FakeEvent(), proc)
        assert operators.has_operator_data() is False
        assert any('等待在线同步' in text for _, text in proc.logs)

        for command in ('/方舟 干员 阿米娅', '/方舟 公招 输出', '/方舟 猜干员'):
            event = FakeEvent(message=command)
            plugin_main.Event.private_message(event, proc)
            assert '干员数据尚未载入' in event.replies[-1]

        event = FakeEvent(message='/方舟 猜干员')
        storage.save_guess_state(proc, event, {'char_id': 'char_002_amiya', 'guesses': 0, 'hints': 0})
        event = FakeEvent(message='/方舟 猜干员 提示')
        plugin_main.Event.private_message(event, proc)
        assert '干员数据尚未载入' in event.replies[-1]

        payload = {
            'version': 1,
            'generated_at': int(time.time()),
            'source': 'test',
            'operators': {
                'char_002_amiya': {
                    'char_id': 'char_002_amiya',
                    'name': '阿米娅',
                    'rarity': 5,
                    'profession': '术师',
                }
            },
        }
        monkeypatch.setattr(operators_update, 'fetch_operator_payload', lambda: copy.deepcopy(payload))
        message.check_and_update_operators(proc)
        assert operators.has_operator_data() is True
        assert Path(storage.get_user_operators_path()).is_file()

        event = FakeEvent(message='/方舟 干员 阿米娅')
        plugin_main.Event.private_message(event, proc)
        assert '【阿米娅】★★★★★ 术师' in event.replies[-1]
    finally:
        operators._RAW_TEXT = original_text
        operators._OPERATORS = None
        operators.load_builtin_operators()


def test_operator_update_command(monkeypatch):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)
    _set_update_command_switches(operator_enable=True)
    updated_payload = _amiya_operator_payload('命令更新版阿米娅', int(time.time()))
    monkeypatch.setattr(
        operators_update,
        'fetch_operator_payload',
        lambda: copy.deepcopy(updated_payload),
    )
    try:
        event = FakeEvent(message='/方舟 干员更新')
        plugin_main.Event.private_message(event, proc)
        assert '干员数据更新完成，共载入 1 名干员' in event.replies[-1]
        assert operators.get_operator('char_002_amiya')['name'] == '命令更新版阿米娅'

        event = FakeEvent(message='/方舟 更新干员')
        plugin_main.Event.private_message(event, proc)
        assert '干员数据更新完成，共载入 1 名干员' in event.replies[-1]

        monkeypatch.setattr(message.utils, 'save_json_file', lambda *args, **kwargs: False)
        event = FakeEvent(message='/方舟 干员更新')
        plugin_main.Event.private_message(event, proc)
        assert '写入文件失败，仅本次运行有效' in event.replies[-1]

        def failing_fetch():
            raise RuntimeError('网络错误')

        monkeypatch.setattr(operators_update, 'fetch_operator_payload', failing_fetch)
        event = FakeEvent(message='/方舟 干员更新')
        plugin_main.Event.private_message(event, proc)
        assert '干员数据更新失败：网络错误' in event.replies[-1]
        assert '已保留原有干员数据' in event.replies[-1]
    finally:
        operators.load_builtin_operators()


def test_guess_operator_group_shared_and_isolated(monkeypatch):
    _use_amiya_as_answer(monkeypatch)
    monkeypatch.setattr(image, 'render_single_profile', lambda *args, **kwargs: b'fake-single-image')
    proc = FakeProc()

    group_event = FakeEvent(message='/方舟 猜干员 开始', user_id=20001, group_id=456)
    private_event = FakeEvent(message='/方舟 猜干员 提示', user_id=20001, group_id=-1)
    guild_event = FakeEvent(message='/方舟 猜干员 提示', user_id=20001, group_id=789)
    guild_event.data.host_id = 'guild-a'
    assert utils.get_guess_scope_id(group_event) == 'group:456'
    assert utils.get_guess_scope_id(private_event) == '20001'
    assert utils.get_guess_scope_id(guild_event) == 'group:guild-a:789'

    plugin_main.Event.group_message(group_event, proc)
    started = group_event.replies[-1]
    assert '已开始猜干员！' in started
    assert '提示：' not in started
    assert '本局由群内成员共同参与' in started

    # 模拟插件重载：新进程对象仍应从 SQLite 读取到群进度
    reload_proc = FakeProc()
    guess_b = FakeEvent(message='/方舟 猜干员 银灰', user_id=20002, group_id=456)
    plugin_main.Event.group_message(guess_b, reload_proc)
    assert '不是【银灰】' in guess_b.replies[-1]
    assert '已猜 1 次' in guess_b.replies[-1]

    hint_c = FakeEvent(message='/方舟 猜干员 提示', user_id=20003, group_id=456)
    plugin_main.Event.group_message(hint_c, reload_proc)
    assert '提示 1/2' in hint_c.replies[-1]

    other_group = FakeEvent(message='/方舟 猜干员 提示', user_id=20001, group_id=789)
    plugin_main.Event.group_message(other_group, reload_proc)
    assert '还没有进行中的猜干员游戏' in other_group.replies[-1]

    private_other = FakeEvent(message='/方舟 猜干员 提示', user_id=20004)
    plugin_main.Event.private_message(private_other, reload_proc)
    assert '还没有进行中的猜干员游戏' in private_other.replies[-1]

    correct = FakeEvent(message='/方舟 猜干员 Amiya', user_id=20002, group_id=456)
    plugin_main.Event.group_message(correct, reload_proc)
    assert correct.replies[-1].startswith('[OP:image,file=base64://')
    assert '猜对了！答案就是 【阿米娅】' in correct.replies[-1]
    assert '共猜了 2 次。' in correct.replies[-1]
    assert storage.load_guess_state(reload_proc, group_event) == (None, None)


def test_guess_operator_persists_across_reload_for_private_chat(monkeypatch):
    _use_amiya_as_answer(monkeypatch)

    started = FakeEvent(message='/方舟 猜干员 开始', user_id=20001)
    plugin_main.Event.private_message(started, FakeProc())
    assert '已开始猜干员' in started.replies[-1]

    wrong = FakeEvent(message='/方舟 猜干员 银灰', user_id=20001)
    plugin_main.Event.private_message(wrong, FakeProc())
    assert '不是【银灰】' in wrong.replies[-1]
    assert '已猜 1 次' in wrong.replies[-1]

    state, error = storage.load_guess_state(FakeProc(), wrong)
    assert error is None
    assert state['char_id'] == 'char_002_amiya'
    assert state['guesses'] == 1
    assert 'char_172_svrash' in state['guessed_ids']

    hint = FakeEvent(message='/方舟 猜干员 提示', user_id=20001)
    plugin_main.Event.private_message(hint, FakeProc())
    assert '提示 1/2' in hint.replies[-1]
