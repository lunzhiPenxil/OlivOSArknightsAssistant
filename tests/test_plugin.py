"""插件契约与指令流程测试。"""

import base64
import io
import json
import os
import time
from pathlib import Path

import pytest
from fakes import FakeEvent, FakeProc
from PIL import Image

import OlivOSArknightsAssistant.config as config
import OlivOSArknightsAssistant.gacha as gacha
import OlivOSArknightsAssistant.image as image
import OlivOSArknightsAssistant.main as plugin_main
import OlivOSArknightsAssistant.message as message
import OlivOSArknightsAssistant.pools_update as pools_update
import OlivOSArknightsAssistant.storage as storage
import OlivOSArknightsAssistant.utils as utils

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = REPO_ROOT / 'OlivOSArknightsAssistant'


def test_manifest_is_clean_utf8_json():
    raw = (PLUGIN_ROOT / 'app.json').read_bytes()
    assert raw.startswith(b'{')
    manifest = json.loads(raw.decode('utf-8'))
    assert manifest['namespace'] == config.plugin_name
    assert manifest['message_mode'] == 'olivos_string'
    assert manifest['name']
    assert manifest['support']
    assert 'menu_config' not in manifest
    assert 'webui_config' not in manifest


def test_plugin_ships_no_optional_ui():
    assert not (PLUGIN_ROOT / 'gui.py').exists()
    assert not (PLUGIN_ROOT / 'webui.py').exists()
    assert not (PLUGIN_ROOT / 'webui').exists()
    assert (PLUGIN_ROOT / 'data' / 'pools.json').is_file()


def test_event_callbacks_exposed():
    for name in ('init', 'init_after', 'private_message', 'group_message', 'save'):
        assert callable(getattr(plugin_main.Event, name, None))


def test_event_does_not_expose_unneeded_callbacks():
    assert not hasattr(plugin_main.Event, 'menu')
    assert not hasattr(plugin_main.Event, 'poke')


def test_init_creates_data_dir_and_default_config():
    event = FakeEvent()
    proc = FakeProc()
    plugin_main.Event.init(event, proc)
    assert Path(config.plugin_data_dir).is_dir()
    assert Path(config.plugin_data_dir, config.global_config_file_name).is_file()
    assert Path(config.plugin_data_dir, config.avatar_folder_name).is_dir()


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
    stored = next(iter(proc.database.user_configs.values()))
    assert stored['total_draws'] == 1

    event2 = FakeEvent(message='/方舟 十连 文字')
    plugin_main.Event.group_message(event2, proc)
    stored = next(iter(proc.database.user_configs.values()))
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

    storage.save_global_config({'default_output_mode': 'text', 'avatar_enable': False})
    event_text = FakeEvent(message='/方舟 单抽')
    plugin_main.Event.group_message(event_text, proc)
    assert '【寻访结果' in event_text.replies[-1]

    event_image = FakeEvent(message='/方舟 单抽 图片')
    plugin_main.Event.group_message(event_image, proc)
    assert event_image.replies[-1].startswith('[OP:image,file=base64://')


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


def test_save_failure_is_reported_to_user():
    proc = FakeProc()
    proc.database.set_error = RuntimeError('disk full')
    event = FakeEvent(message='/方舟 单抽 文字')
    plugin_main.Event.group_message(event, proc)
    assert '保底状态保存失败' in event.replies[-1]
    assert '【寻访结果' in event.replies[-1]


def test_load_failure_is_reported_to_user():
    proc = FakeProc()
    proc.database.get_error = RuntimeError('db down')
    event = FakeEvent(message='/方舟 单抽 文字')
    plugin_main.Event.group_message(event, proc)
    assert '读取保底状态失败' in event.replies[-1]


def test_status_reports_load_failure():
    proc = FakeProc()
    proc.database.get_error = RuntimeError('db down')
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
    state = next(iter(proc.database.user_configs.values()))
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
    assert '最近抽卡记录' in records_text
    assert '累计 10 抽' in records_text

    stats_event = FakeEvent(message='/方舟 统计')
    plugin_main.Event.group_message(stats_event, proc)
    stats_text = stats_event.replies[-1]
    assert '寻访统计' in stats_text
    assert '累计抽卡：10 抽' in stats_text

    box_event = FakeEvent(message='/方舟 box')
    plugin_main.Event.group_message(box_event, proc)
    assert '干员 Box' in box_event.replies[-1]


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


def test_pool_update_command_success(monkeypatch):
    proc = FakeProc()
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


def test_scheduled_tasks_declared_when_schedule_api_available():
    if plugin_main.scheduleAPI is None:
        pytest.skip('当前测试环境的 OlivOS 核心不含 scheduleAPI')
    assert callable(getattr(plugin_main.Event, 'daily_pool_update', None))
    assert callable(getattr(plugin_main.Event, 'pool_auto_check', None))


def test_operator_command_profile_usage_and_not_found():
    proc = FakeProc()

    event = FakeEvent(message='/方舟 干员')
    plugin_main.Event.private_message(event, proc)
    assert '用法：/方舟 干员 <名称>' in event.replies[-1]

    event = FakeEvent(message='/方舟 干员 阿米娅')
    plugin_main.Event.private_message(event, proc)
    profile = event.replies[-1]
    assert profile.startswith('【阿米娅】★★★★★ 术师')
    assert '天赋：' in profile
    assert '技能：' in profile

    event = FakeEvent(message='/方舟 干员 绝对不存在的干员')
    plugin_main.Event.private_message(event, proc)
    assert '没有找到干员：绝对不存在的干员' in event.replies[-1]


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
    assert materials.startswith('【阿米娅 · 培养材料】')
    assert '精英一：' in materials
    assert '技能 1→7 级：' in materials
    assert '专精一：' in materials

    event = FakeEvent(message='/方舟 养成 绝对不存在的干员')
    plugin_main.Event.private_message(event, proc)
    assert '没有找到干员：绝对不存在的干员' in event.replies[-1]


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
    assert '【公招计算】标签：高级资深干员、术师干员' in result
    assert '必出 6★ 干员' in result
    assert '伊芙利特' in result

    event = FakeEvent(message='/方舟 公开招募 资深 医疗 治疗')
    plugin_main.Event.private_message(event, proc)
    result = event.replies[-1]
    assert '必出 5★ 或以上干员' in result
    assert '白面鸮' in result

    event = FakeEvent(message='/方舟 招募 近战 输出 群攻')
    plugin_main.Event.private_message(event, proc)
    result = event.replies[-1]
    assert '断崖' in result

    event = FakeEvent(message='/方舟 公招 近战 近战位 输出 生存')
    plugin_main.Event.private_message(event, proc)
    result = event.replies[-1]
    assert '【公招计算】标签：近战位、输出、生存' in result
