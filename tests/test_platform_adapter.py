"""平台适配（platform_adapter）测试：QQ 官方 / KOOK 交互按钮、图片合成与回退。"""

import io
import json
from types import SimpleNamespace

from fakes import FakeEvent, FakeProc
from PIL import Image

import OlivOSArknightsAssistant.guess as guess
import OlivOSArknightsAssistant.guess_table as guess_table
import OlivOSArknightsAssistant.image as image
import OlivOSArknightsAssistant.main as plugin_main
import OlivOSArknightsAssistant.operators as operators
import OlivOSArknightsAssistant.platform_adapter as platform_adapter
import OlivOSArknightsAssistant.storage as storage
import OlivOSArknightsAssistant.utils as utils


class FakeIndeAPI:
    def __init__(self, supported=True):
        self.supported = supported
        self.calls = []
        self.markdown_result = {'active': True, 'data': {}}
        self.send_result = {'active': True}
        self.create_result = {'active': True}

    def hasAPI(self, name):
        return self.supported

    def create_markdown_message(self, **kwargs):
        self.calls.append(('markdown', kwargs))
        if isinstance(self.markdown_result, Exception):
            raise self.markdown_result
        return self.markdown_result

    def send_message(self, *args, **kwargs):
        self.calls.append(('send_message', args, kwargs))
        if isinstance(self.send_result, Exception):
            raise self.send_result
        return self.send_result

    def create_message(self, chat_type, chat_id, content_type, content):
        self.calls.append(('create_message', chat_type, chat_id, content_type, content))
        if isinstance(self.create_result, Exception):
            raise self.create_result
        return self.create_result


def _png_bytes(width=64, height=32, color=(30, 120, 200)):
    buffer = io.BytesIO()
    Image.new('RGB', (width, height), color).save(buffer, format='PNG')
    return buffer.getvalue()


def _make_event(
    sdk,
    message='',
    func_type='group_message',
    group_id='group-1',
    user_id='user-1',
    extend=None,
    inde_api=None,
):
    event = FakeEvent(message=message, user_id=user_id, group_id=group_id)
    event.platform = {
        'platform': 'qq' if sdk == 'qqGuildv2_link' else 'kook',
        'sdk': sdk,
        'model': 'default',
    }
    event.plugin_info = {'func_type': func_type}
    event.data.extend = {} if extend is None else dict(extend)
    event.indeAPI = inde_api if inde_api is not None else FakeIndeAPI()
    return event


def _kook_fake_olivos(upload_url='https://img.kook.test/result.png', uploader_error=None):
    class EventAction:
        @staticmethod
        def setResourceUploadFast(plugin_event, url, type_path='images'):
            if uploader_error is not None:
                raise uploader_error
            return upload_url

    return SimpleNamespace(kaiheilaSDK=SimpleNamespace(event_action=EventAction))


def test_interactive_platform_detection_and_button_constants():
    qq_event = _make_event('qqGuildv2_link', extend={'flag_from_qq': True})
    kook_event = _make_event('kaiheila_link')
    onebot_event = FakeEvent()
    assert platform_adapter.is_interactive_platform(qq_event) is True
    assert platform_adapter.is_interactive_platform(kook_event) is True
    assert platform_adapter.is_interactive_platform(onebot_event) is False

    unsupported = _make_event('qqGuildv2_link', inde_api=FakeIndeAPI(supported=False))
    assert platform_adapter.is_interactive_platform(unsupported) is False
    no_api = _make_event('qqGuildv2_link')
    no_api.indeAPI = None
    assert platform_adapter.is_interactive_platform(no_api) is False
    no_has_api = _make_event('kaiheila_link')
    no_has_api.indeAPI = SimpleNamespace()
    assert platform_adapter.is_interactive_platform(no_has_api) is False
    method_only = _make_event('kaiheila_link')
    method_only.indeAPI = SimpleNamespace(create_message=lambda *args: {'active': True})
    assert platform_adapter.is_interactive_platform(method_only) is True

    commands = [button['command'] for row in platform_adapter.QUICK_GENERAL_BUTTONS for button in row]
    assert '/方舟 单抽' in commands
    assert '/方舟 卡池' in commands
    assert all(len(row) <= 3 for row in platform_adapter.QUICK_GENERAL_BUTTONS)
    assert all(len(row) <= 3 for row in platform_adapter.QUICK_DRAW_BUTTONS)
    assert [[button['command'] for button in row] for row in platform_adapter.QUICK_GENERAL_BUTTONS] == [
        ['/方舟 单抽', '/方舟 卡池'],
        ['/方舟 十连'],
    ]
    assert [[button['command'] for button in row] for row in platform_adapter.QUICK_DRAW_BUTTONS] == [
        ['/方舟 单抽', '/方舟 状态'],
        ['/方舟 十连'],
    ]
    end_rows = platform_adapter.QUICK_GUESS_END_BUTTONS
    assert [[button['command'] for button in row] for row in end_rows] == [
        ['/方舟 帮助'],
        ['/方舟 猜干员'],
    ]
    guess_buttons = [button for row in platform_adapter.QUICK_GUESS_BUTTONS for button in row]
    guess_commands = [button['command'] for button in guess_buttons]
    assert '/方舟 猜干员 ' in guess_commands
    assert '/方舟 猜干员 提示' in guess_commands
    assert '/方舟 猜干员 放弃' in guess_commands
    assert any(button['mode'] == 'input' and button['command'] == '/方舟 猜干员 ' for button in guess_buttons)

    four_buttons = [
        [
            platform_adapter.make_button('1', '/a'),
            platform_adapter.make_button('2', '/b'),
            platform_adapter.make_button('3', '/c'),
            platform_adapter.make_button('4', '/d'),
        ]
    ]
    qq_rows = platform_adapter._layout_buttons(four_buttons, 'qqGuildv2_link')
    assert [len(row) for row in qq_rows] == [3, 1]
    kook_input_buttons = [
        [
            platform_adapter.make_button('猜', '/方舟 猜干员 ', 1, 'input'),
            platform_adapter.make_button('提示', '/方舟 猜干员 提示'),
            platform_adapter.make_button('结束', '/方舟 猜干员 放弃', 0),
            platform_adapter.make_button('帮助', '/方舟 帮助', 0),
        ]
    ]
    kook_rows = platform_adapter._layout_buttons(kook_input_buttons, 'kaiheila_link')
    assert len(kook_rows) == 1
    assert [button['command'] for button in kook_rows[0]] == [
        '/方舟 猜干员 提示',
        '/方舟 猜干员 放弃',
        '/方舟 帮助',
    ]


def test_qq_group_markdown_image_and_keyboard():
    inde_api = FakeIndeAPI()
    event = _make_event('qqGuildv2_link', extend={'flag_from_qq': True}, inde_api=inde_api)
    png = _png_bytes(1024, 576)
    assert (
        platform_adapter.send_interactive(
            event,
            '抽卡摘要',
            image_bytes=png,
            buttons=platform_adapter.QUICK_DRAW_BUTTONS,
        )
        is True
    )
    assert len(inde_api.calls) == 1
    name, kwargs = inde_api.calls[0]
    assert name == 'markdown'
    assert kwargs['chat_type'] == 'qq_group'
    assert kwargs['chat_id'] == 'group-1'
    assert kwargs['markdown']['content'] == '抽卡摘要\n\n{{result}}'
    assert kwargs['local_images']['result'].startswith('base64://')
    assert kwargs['image_sizes'] == {'result': (720, 405)}
    keyboard = kwargs['keyboard']
    buttons = keyboard['content']['rows'][0]['buttons']
    assert [item['render_data']['label'] for item in buttons][0] == '🎲 单抽'
    first = buttons[0]
    assert first['render_data']['style'] == 1
    assert first['render_data']['visited_label'] == first['render_data']['label']
    assert first['action']['type'] == 2
    assert first['action']['permission'] == {'type': 2}
    assert first['action']['data'] == '/方舟 单抽'
    assert first['action']['enter'] is True
    assert first['action']['reply'] is False
    assert 'unsupport_tips' in first['action']


def test_qq_private_and_text_only_markdown():
    inde_api = FakeIndeAPI()
    event = _make_event(
        'qqGuildv2_link',
        func_type='private_message',
        group_id=-1,
        user_id='user-open',
        extend={'flag_from_qq': True, 'flag_from_direct': True},
        inde_api=inde_api,
    )
    assert (
        platform_adapter.send_interactive(
            event,
            '提示文本',
            buttons=platform_adapter.QUICK_GUESS_BUTTONS,
        )
        is True
    )
    _name, kwargs = inde_api.calls[0]
    assert kwargs['chat_type'] == 'qq_private'
    assert kwargs['chat_id'] == 'user-open'
    assert kwargs['markdown']['content'] == '提示文本'
    assert 'local_images' not in kwargs
    rows = kwargs['keyboard']['content']['rows']
    assert len(rows) == 2
    assert [button['action']['data'] for button in rows[0]['buttons']] == [
        '/方舟 猜干员 提示',
        '/方舟 帮助',
        '/方舟 猜干员 放弃',
    ]
    assert [button['render_data']['label'] for button in rows[0]['buttons']] == [
        '💡 提示',
        '❓ 帮助',
        '🏳️ 放弃',
    ]
    assert [button['render_data']['style'] for button in rows[0]['buttons']] == [1, 0, 0]
    assert all(button['action']['enter'] is True for button in rows[0]['buttons'])
    assert [button['action']['data'] for button in rows[1]['buttons']] == ['/方舟 猜干员 ']
    input_button = rows[1]['buttons'][0]
    assert input_button['action']['enter'] is False
    assert input_button['render_data']['style'] == 1
    assert input_button['render_data']['label'] == '🎯 我猜是…'
    end_labels = [
        button['label']
        for row in platform_adapter.QUICK_GUESS_END_BUTTONS
        for button in row
    ]
    assert end_labels == ['❓ 帮助', '🎯 再来']


def test_qq_guild_channel_splits_image_and_markdown():
    inde_api = FakeIndeAPI()
    event = _make_event(
        'qqGuildv2_link',
        extend={'flag_from_qq': False},
        inde_api=inde_api,
    )
    event.data.host_id = 'guild-1'
    png = _png_bytes()
    assert (
        platform_adapter.send_interactive(
            event,
            '频道结果',
            image_bytes=png,
            buttons=platform_adapter.QUICK_GENERAL_BUTTONS,
        )
        is True
    )
    assert len(inde_api.calls) == 2
    first, second = inde_api.calls
    assert first[0] == 'send_message'
    assert first[1][0] == 'guild_channel'
    assert first[1][1] == 'group-1'
    assert first[1][2].startswith('[OP:image,file=base64://')
    assert second[0] == 'markdown'
    kwargs = second[1]
    assert kwargs['chat_type'] == 'guild_channel'
    assert kwargs['markdown']['content'] == '频道结果'
    assert 'local_images' not in kwargs
    assert 'keyboard' in kwargs

    fail_send_api = FakeIndeAPI()
    fail_send_api.send_result = {'active': False}
    fail_event = _make_event(
        'qqGuildv2_link',
        extend={'flag_from_qq': False},
        inde_api=fail_send_api,
    )
    assert platform_adapter.send_interactive(fail_event, '文本', image_bytes=png) is False
    assert len(fail_send_api.calls) == 1


def test_qq_failures_and_guild_private():
    event = _make_event('qqGuildv2_link', extend={'flag_from_qq': True})
    event.indeAPI.markdown_result = {'active': False, 'data': {'error': 'denied'}}
    assert platform_adapter.send_interactive(event, '文本', buttons=platform_adapter.QUICK_GENERAL_BUTTONS) is False

    raising = _make_event('qqGuildv2_link', extend={'flag_from_qq': True})
    raising.indeAPI.markdown_result = RuntimeError('boom')
    assert platform_adapter.send_interactive(raising, '文本', buttons=platform_adapter.QUICK_GENERAL_BUTTONS) is False

    guild_private = _make_event(
        'qqGuildv2_link',
        func_type='private_message',
        group_id=-1,
        user_id='user-1',
        extend={'flag_from_qq': False, 'flag_from_direct': True},
    )
    assert platform_adapter.resolve_qq_target(guild_private)['chat_type'] == 'guild_private'
    assert (
        platform_adapter.send_interactive(guild_private, '文本', buttons=platform_adapter.QUICK_GENERAL_BUTTONS)
        is False
    )

    no_target = _make_event('qqGuildv2_link', func_type='other', group_id=-1, user_id='')
    assert platform_adapter.resolve_qq_target(no_target) is None
    no_creator = _make_event('qqGuildv2_link', extend={'flag_from_qq': True})
    no_creator.indeAPI = SimpleNamespace(hasAPI=lambda name: True)
    assert (
        platform_adapter.send_interactive(no_creator, '文本', buttons=platform_adapter.QUICK_GENERAL_BUTTONS) is False
    )

    empty_image_size = platform_adapter._image_display_size(b'not-an-image')
    assert empty_image_size is None


def test_qq_button_click_target_and_bad_buttons():
    inde_api = FakeIndeAPI()
    event = _make_event('qqGuildv2_link', func_type='button_click', inde_api=inde_api)
    event.data.extend = {
        'flag_from_qq': True,
        'chat_type': 'qq_group',
        'chat_id': 'group-2',
        'event_id': 'event-123',
    }
    assert (
        platform_adapter.send_interactive(
            event,
            '按钮结果',
            buttons=platform_adapter.QUICK_GENERAL_BUTTONS,
        )
        is True
    )
    kwargs = inde_api.calls[0][1]
    assert kwargs['event_id'] == 'event-123'

    buttons = [
        [
            {'label': '', 'command': '/x'},
            {'label': 'ok', 'command': ''},
            'bad',
            platform_adapter.make_button('好', '/方舟 帮助', 1),
        ]
    ]
    assert platform_adapter.send_interactive(event, '文本', buttons=buttons) is True
    keyboard = inde_api.calls[1][1]['keyboard']
    assert len(keyboard['content']['rows'][0]['buttons']) == 1
    assert (
        platform_adapter.send_interactive(
            _make_event('qqGuildv2_link', extend={'flag_from_qq': True}),
            '文本',
            buttons=[],
        )
        is False
    )


def test_kook_card_sends_image_text_and_buttons(monkeypatch):
    monkeypatch.setattr(
        platform_adapter,
        '_import_olivos',
        lambda: _kook_fake_olivos('https://img.kook.test/result.png'),
    )
    inde_api = FakeIndeAPI()
    event = _make_event('kaiheila_link', group_id='channel-1', inde_api=inde_api)
    png = _png_bytes()
    assert (
        platform_adapter.send_interactive(
            event,
            'KOOK 文本',
            image_bytes=png,
            buttons=platform_adapter.QUICK_GUESS_BUTTONS,
        )
        is True
    )
    assert len(inde_api.calls) == 1
    call = inde_api.calls[0]
    assert call[0] == 'create_message'
    assert call[1] == 'group'
    assert call[2] == 'channel-1'
    assert call[3] == 10
    cards = json.loads(call[4])
    assert cards[0]['type'] == 'card'
    modules = cards[0]['modules']
    assert modules[0] == {
        'type': 'image-group',
        'elements': [{'type': 'image', 'src': 'https://img.kook.test/result.png'}],
    }
    assert modules[1] == {'type': 'section', 'text': {'type': 'plain-text', 'content': 'KOOK 文本'}}
    action_group = modules[2]
    assert action_group['type'] == 'action-group'
    first = action_group['elements'][0]
    assert first['type'] == 'button'
    assert first['click'] == 'return-val'
    assert first['value'] == '/方舟 猜干员 提示'
    assert first['theme'] == 'primary'
    assert first['text'] == {'type': 'plain-text', 'content': '💡 提示'}
    assert action_group['elements'][1]['theme'] == 'secondary'


def test_kook_private_text_only_and_failures(monkeypatch):
    monkeypatch.setattr(
        platform_adapter,
        '_import_olivos',
        lambda: _kook_fake_olivos('https://img.kook.test/result.png'),
    )
    inde_api = FakeIndeAPI()
    event = _make_event(
        'kaiheila_link',
        func_type='private_message',
        group_id=-1,
        user_id='user-9',
        inde_api=inde_api,
    )
    assert (
        platform_adapter.send_interactive(
            event,
            '私聊按钮',
            buttons=platform_adapter.QUICK_GENERAL_BUTTONS,
        )
        is True
    )
    call = inde_api.calls[0]
    assert call[1] == 'private'
    assert call[2] == 'user-9'
    modules = json.loads(call[4])[0]['modules']
    assert modules[0]['type'] == 'section'
    assert modules[1]['type'] == 'action-group'

    monkeypatch.setattr(platform_adapter, '_import_olivos', lambda: _kook_fake_olivos(None))
    fail_api = FakeIndeAPI()
    fail_event = _make_event('kaiheila_link', inde_api=fail_api)
    assert (
        platform_adapter.send_interactive(
            fail_event, '文本', image_bytes=_png_bytes(), buttons=platform_adapter.QUICK_GENERAL_BUTTONS
        )
        is False
    )
    assert fail_api.calls == []

    monkeypatch.setattr(
        platform_adapter,
        '_import_olivos',
        lambda: _kook_fake_olivos(uploader_error=RuntimeError('upload down')),
    )
    assert platform_adapter.send_interactive(fail_event, '文本', image_bytes=_png_bytes()) is False

    monkeypatch.setattr(
        platform_adapter,
        '_import_olivos',
        lambda: _kook_fake_olivos('https://img.kook.test/result.png'),
    )
    fail_api.create_result = {'active': False}
    assert (
        platform_adapter.send_interactive(fail_event, '文本', buttons=platform_adapter.QUICK_GENERAL_BUTTONS) is False
    )
    fail_api.create_result = RuntimeError('boom')
    assert (
        platform_adapter.send_interactive(fail_event, '文本', buttons=platform_adapter.QUICK_GENERAL_BUTTONS) is False
    )

    no_target = _make_event('kaiheila_link', func_type='other', group_id=-1, user_id='')
    assert platform_adapter.resolve_kook_target(no_target) is None
    assert platform_adapter.send_interactive(no_target, '文本', buttons=platform_adapter.QUICK_GENERAL_BUTTONS) is False

    no_creator = _make_event('kaiheila_link')
    no_creator.indeAPI = SimpleNamespace(hasAPI=lambda name: True)
    assert (
        platform_adapter.send_interactive(no_creator, '文本', buttons=platform_adapter.QUICK_GENERAL_BUTTONS) is False
    )


def test_reply_message_interactive_and_fallback(monkeypatch):
    proc = FakeProc()
    utils.set_runtime_proc(proc)
    qq_event = _make_event('qqGuildv2_link', extend={'flag_from_qq': True})
    assert (
        utils.reply_message(
            qq_event,
            '交互文本',
            buttons=platform_adapter.QUICK_GENERAL_BUTTONS,
        )
        is True
    )
    assert qq_event.replies == []
    assert qq_event.indeAPI.calls[0][0] == 'markdown'

    fallback_event = _make_event('qqGuildv2_link', extend={'flag_from_qq': True})
    fallback_event.indeAPI.markdown_result = {'active': False}
    png = _png_bytes()
    utils.reply_message(
        fallback_event,
        '回退文本',
        image_bytes=png,
        buttons=platform_adapter.QUICK_GENERAL_BUTTONS,
    )
    assert fallback_event.replies[0].startswith('[OP:image,file=base64://')
    assert fallback_event.replies[0].endswith('\n回退文本')
    assert fallback_event.reply_kwargs[0] == {'flag_log': False}

    onebot_event = FakeEvent(message='/x')
    utils.reply_message(
        onebot_event,
        '普通文本',
        buttons=platform_adapter.QUICK_GENERAL_BUTTONS,
    )
    assert onebot_event.replies == ['普通文本']

    broken_event = _make_event('qqGuildv2_link', extend={'flag_from_qq': True})

    def raising_send(*args, **kwargs):
        raise RuntimeError('send broken')

    monkeypatch.setattr(platform_adapter, 'send_interactive', raising_send)
    utils.reply_message(broken_event, '异常回退', buttons=[])
    assert broken_event.replies == ['异常回退']


def test_qq_guess_text_mode_omits_table_image(monkeypatch):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)
    amiya = operators.find_operators('阿米娅')[0]
    monkeypatch.setattr(guess, 'choose_operator', lambda rng=None: amiya)
    start_event = _make_event('qqGuildv2_link', message='/方舟 猜干员', extend={'flag_from_qq': True})
    plugin_main.Event.group_message(start_event, proc)
    assert start_event.replies == []

    storage.save_global_config({'default_output_mode': 'text'})
    wrong_event = _make_event('qqGuildv2_link', message='/方舟 猜干员 银灰', extend={'flag_from_qq': True})
    plugin_main.Event.group_message(wrong_event, proc)
    assert wrong_event.replies == []
    wrong_call = wrong_event.indeAPI.calls[0]
    assert wrong_call[0] == 'markdown'
    assert '不是【银灰】' in wrong_call[1]['markdown']['content']
    assert '{{result}}' not in wrong_call[1]['markdown']['content']
    assert 'local_images' not in wrong_call[1]


def test_qq_draw_and_guess_use_interactive_messages(monkeypatch):
    proc = FakeProc()
    plugin_main.Event.init(FakeEvent(), proc)
    png = _png_bytes(320, 180)
    monkeypatch.setattr(image, 'render_result', lambda *args, **kwargs: png)
    monkeypatch.setattr(guess_table, 'render_guess_table', lambda *args, **kwargs: png)

    draw_event = _make_event(
        'qqGuildv2_link',
        message='/方舟 单抽',
        extend={'flag_from_qq': True},
    )
    plugin_main.Event.group_message(draw_event, proc)
    assert draw_event.replies == []
    draw_call = draw_event.indeAPI.calls[0]
    assert draw_call[0] == 'markdown'
    assert '{{result}}' in draw_call[1]['markdown']['content']
    draw_buttons = draw_call[1]['keyboard']['content']['rows'][0]['buttons']
    assert any(button['action']['data'] == '/方舟 单抽' for button in draw_buttons)

    amiya = operators.find_operators('阿米娅')[0]
    monkeypatch.setattr(guess, 'choose_operator', lambda rng=None: amiya)
    start_event = _make_event('qqGuildv2_link', message='/方舟 猜干员', extend={'flag_from_qq': True})
    plugin_main.Event.group_message(start_event, proc)
    assert start_event.replies == []
    start_call = start_event.indeAPI.calls[0]
    assert '已开始猜干员' in start_call[1]['markdown']['content']
    start_rows = start_call[1]['keyboard']['content']['rows']
    assert [button['action']['data'] for button in start_rows[0]['buttons']] == [
        '/方舟 猜干员 提示',
        '/方舟 帮助',
        '/方舟 猜干员 放弃',
    ]
    assert [button['action']['data'] for button in start_rows[1]['buttons']] == ['/方舟 猜干员 ']
    assert start_rows[1]['buttons'][0]['action']['enter'] is False
    assert start_rows[1]['buttons'][0]['render_data']['label'] == '🎯 我猜是…'

    wrong_event = _make_event('qqGuildv2_link', message='/方舟 猜干员 银灰', extend={'flag_from_qq': True})
    plugin_main.Event.group_message(wrong_event, proc)
    assert wrong_event.replies == []
    wrong_call = wrong_event.indeAPI.calls[0]
    assert '不是【银灰】' in wrong_call[1]['markdown']['content']
    assert '{{result}}' in wrong_call[1]['markdown']['content']
    assert 'local_images' in wrong_call[1]
    assert wrong_call[1]['keyboard'] is not None

    monkeypatch.setattr(image, 'render_single_profile', lambda *args, **kwargs: png)
    correct_event = _make_event(
        'qqGuildv2_link',
        message='/方舟 猜干员 阿米娅',
        extend={'flag_from_qq': True},
    )
    plugin_main.Event.group_message(correct_event, proc)
    assert correct_event.replies == []
    correct_call = correct_event.indeAPI.calls[0]
    assert '猜对了！答案就是' in correct_call[1]['markdown']['content']
    assert '{{result}}' in correct_call[1]['markdown']['content']
    assert 'local_images' in correct_call[1]
    end_commands = [
        button['action']['data'] for row in correct_call[1]['keyboard']['content']['rows'] for button in row['buttons']
    ]
    assert '/方舟 猜干员' in end_commands
    assert '/方舟 帮助' in end_commands

    storage.clear_guess_state(proc, correct_event)
