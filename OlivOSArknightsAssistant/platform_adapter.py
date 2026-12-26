"""KOOK / QQ 官方机器人平台适配：交互按钮与图文合成发送。

- QQ 官方机器人（qqGuildv2_link）：原生 Markdown + 键盘按钮（指令按钮 action.type=2）+ 本地图片合成
- KOOK（kaiheila_link）：卡片消息（content_type=10）+ action-group 指令按钮 + 图片模块
- 其他平台保持普通文本/图片回复，由 utils.reply_message 走原有路径
"""

import base64
import io
import json

_QQ_CHAT_TYPES = {'qq_group', 'qq_private', 'guild_channel', 'guild_private'}
_IMAGE_KEY = 'result'


def _log_error(message_text: str) -> None:
    from . import utils

    utils.error_log(utils.get_runtime_proc(), message_text)


def make_button(label: str, command: str, style: int = 1, mode: str = 'send') -> dict:
    """mode='input' 为输入框预填按钮（仅 QQ 官方机器人支持）。"""
    return {'label': str(label), 'command': str(command), 'style': int(style), 'mode': str(mode)}


MAX_BUTTONS_PER_ROW = 3

QUICK_GENERAL_BUTTONS = [
    [
        make_button('🎲 单抽', '/方舟 单抽', 1),
        make_button('🃏 卡池', '/方舟 卡池', 0),
    ],
    [make_button('🎰 十连', '/方舟 十连', 1)],
]
QUICK_DRAW_BUTTONS = [
    [
        make_button('🎲 单抽', '/方舟 单抽', 1),
        make_button('📊 状态', '/方舟 状态', 0),
    ],
    [make_button('🎰 十连', '/方舟 十连', 1)],
]
QUICK_GUESS_BUTTONS = [
    [
        make_button('💡 提示', '/方舟 猜干员 提示', 1),
        make_button('❓ 帮助', '/方舟 帮助', 0),
        make_button('🏳️ 放弃', '/方舟 猜干员 放弃', 0),
    ],
    [make_button('🎯 我猜是…', '/方舟 猜干员 ', 1, 'input')],
]
QUICK_GUESS_END_BUTTONS = [
    [make_button('❓ 帮助', '/方舟 帮助', 0)],
    [make_button('🎯 再来', '/方舟 猜干员', 1)],
]


def _layout_buttons(buttons, sdk: str) -> list[list[dict]]:
    """过滤当前平台不支持的按钮，保留显式分行并把超过 3 个的行拆成多行。"""
    rows: list[list[dict]] = []
    total = 0
    max_total = MAX_BUTTONS_PER_ROW * 5
    for row in buttons or []:
        if not isinstance(row, (list, tuple)):
            continue
        chunk: list[dict] = []
        for button in row:
            if not isinstance(button, dict):
                continue
            label = str(button.get('label') or '')
            command = str(button.get('command') or '')
            if not label or not command:
                continue
            mode = str(button.get('mode') or 'send')
            if mode == 'input' and sdk != 'qqGuildv2_link':
                continue
            chunk.append(button)
            total += 1
            if len(chunk) >= MAX_BUTTONS_PER_ROW:
                rows.append(chunk)
                chunk = []
            if total >= max_total:
                break
        if chunk:
            rows.append(chunk)
        if total >= max_total:
            break
    return rows


def _sdk(plugin_event) -> str:
    platform = getattr(plugin_event, 'platform', None)
    if isinstance(platform, dict):
        return str(platform.get('sdk') or '')
    return ''


def _func_type(plugin_event) -> str:
    info = getattr(plugin_event, 'plugin_info', None)
    if isinstance(info, dict):
        return str(info.get('func_type') or '')
    return ''


def _extend(plugin_event) -> dict:
    data = getattr(plugin_event, 'data', None)
    extend = getattr(data, 'extend', None)
    return extend if isinstance(extend, dict) else {}


def _clean_id(value) -> str:
    return '' if value in (None, '') else str(value)


def is_interactive_platform(plugin_event) -> bool:
    """当前事件是否来自支持交互消息的 KOOK / QQ 官方机器人。"""
    sdk = _sdk(plugin_event)
    if sdk not in ('qqGuildv2_link', 'kaiheila_link'):
        return False
    inde_api = getattr(plugin_event, 'indeAPI', None)
    if inde_api is None:
        return False
    has_api = getattr(inde_api, 'hasAPI', None)
    if callable(has_api):
        try:
            if sdk == 'qqGuildv2_link':
                return bool(has_api('create_markdown_message'))
            return bool(has_api('create_message'))
        except Exception:
            return False
    if sdk == 'qqGuildv2_link':
        return callable(getattr(inde_api, 'create_markdown_message', None))
    return callable(getattr(inde_api, 'create_message', None))


def _image_display_size(image_bytes: bytes, max_width: int = 720):
    try:
        from PIL import Image

        with Image.open(io.BytesIO(image_bytes)) as image_object:
            width, height = image_object.size
        if width <= 0 or height <= 0:
            return None
        if width > max_width:
            return (int(max_width), max(1, int(round(height * max_width / width))))
        return (int(width), int(height))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# QQ 官方机器人
# ---------------------------------------------------------------------------
def resolve_qq_target(plugin_event) -> dict | None:
    """解析 QQ 官方机器人事件的发送目标（cq 场景、频道场景与按钮点击场景）。"""
    data = getattr(plugin_event, 'data', None)
    extend = _extend(plugin_event)
    func_type = _func_type(plugin_event)
    if func_type == 'button_click' or (extend.get('chat_type') in _QQ_CHAT_TYPES and _clean_id(extend.get('chat_id'))):
        chat_type = extend.get('chat_type')
        chat_id = _clean_id(extend.get('chat_id'))
        if chat_type in _QQ_CHAT_TYPES and chat_id:
            return {
                'chat_type': chat_type,
                'chat_id': chat_id,
                'event_id': _clean_id(extend.get('event_id')) if func_type == 'button_click' else '',
                'is_button': func_type == 'button_click',
            }

    group_id = _clean_id(getattr(data, 'group_id', None))
    user_id = _clean_id(getattr(data, 'user_id', None))
    host_id = _clean_id(getattr(data, 'host_id', None))
    if group_id in ('-1', '0'):
        group_id = ''
    flag_from_qq = extend.get('flag_from_qq')
    is_group = func_type.startswith('group_message') or (not func_type and bool(group_id))
    is_private = func_type.startswith('private_message') or (not func_type and bool(user_id) and not group_id)
    if is_group:
        if flag_from_qq is False or (flag_from_qq is None and host_id):
            if group_id:
                return {'chat_type': 'guild_channel', 'chat_id': group_id, 'event_id': '', 'is_button': False}
            return None
        if group_id:
            return {'chat_type': 'qq_group', 'chat_id': group_id, 'event_id': '', 'is_button': False}
        return None
    if is_private:
        if not user_id:
            return None
        if flag_from_qq is False:
            return {'chat_type': 'guild_private', 'chat_id': user_id, 'event_id': '', 'is_button': False}
        return {'chat_type': 'qq_private', 'chat_id': user_id, 'event_id': '', 'is_button': False}
    return None


def _qq_keyboard(buttons) -> dict | None:
    rows_layout = _layout_buttons(buttons, 'qqGuildv2_link')
    if not rows_layout:
        return None
    rows = []
    counter = 0
    for row in rows_layout:
        row_buttons = []
        for button in row:
            label = str(button.get('label') or '')
            command = str(button.get('command') or '')
            counter += 1
            mode = str(button.get('mode') or 'send')
            row_buttons.append({
                'id': str(counter),
                'render_data': {
                    'label': label,
                    'visited_label': label,
                    'style': 1 if button.get('style', 1) else 0,
                },
                'action': {
                    'type': 2,
                    'permission': {'type': 2},
                    'data': command,
                    'enter': mode != 'input',
                    'reply': False,
                    'unsupport_tips': '当前客户端版本不支持该按钮，请升级后重试',
                },
            })
        if row_buttons:
            rows.append({'buttons': row_buttons})
    if not rows:
        return None
    return {'content': {'rows': rows}}


def _send_qq_image_message(plugin_event, chat_type: str, chat_id: str, image_bytes: bytes) -> bool:
    inde_api = getattr(plugin_event, 'indeAPI', None)
    send_message = getattr(inde_api, 'send_message', None)
    if not callable(send_message):
        return False
    image_b64 = base64.b64encode(image_bytes).decode('ascii')
    try:
        result = send_message(chat_type, chat_id, f'[OP:image,file=base64://{image_b64}]')
    except Exception as exception_object:
        _log_error(f'QQ 官方机器人单独发送图片失败：{exception_object!r}')
        return False
    return not (isinstance(result, dict) and result.get('active') is False)


def _send_qq(plugin_event, text: str, image_bytes: bytes | None, buttons) -> bool:
    target = resolve_qq_target(plugin_event)
    if target is None or target['chat_type'] == 'guild_private':
        return False
    inde_api = getattr(plugin_event, 'indeAPI', None)
    creator = getattr(inde_api, 'create_markdown_message', None)
    if not callable(creator):
        return False
    chat_type = target['chat_type']
    chat_id = target['chat_id']
    text_value = str(text or '')
    keyboard = _qq_keyboard(buttons) if buttons else None
    local_images = None
    image_sizes = None
    content = text_value

    if image_bytes is not None:
        if chat_type in ('qq_group', 'qq_private'):
            content = (content + '\n\n' if content else '') + '{{' + _IMAGE_KEY + '}}'
            local_images = {_IMAGE_KEY: 'base64://' + base64.b64encode(image_bytes).decode('ascii')}
            size = _image_display_size(image_bytes)
            if size is not None:
                image_sizes = {_IMAGE_KEY: size}
        else:
            if not _send_qq_image_message(plugin_event, chat_type, chat_id, image_bytes):
                return False
            if not content:
                content = '寻访结果'

    kwargs = {
        'chat_type': chat_type,
        'chat_id': chat_id,
        'markdown': {'content': content},
    }
    if keyboard is not None:
        kwargs['keyboard'] = keyboard
    if local_images is not None:
        kwargs['local_images'] = local_images
    if image_sizes is not None:
        kwargs['image_sizes'] = image_sizes
    if target.get('is_button') and target.get('event_id') and chat_type in ('qq_group', 'qq_private'):
        kwargs['event_id'] = target['event_id']
    try:
        result = creator(**kwargs)
    except Exception as exception_object:
        _log_error(f'QQ 官方机器人 Markdown 发送异常：{exception_object!r}')
        return False
    if isinstance(result, dict) and result.get('active') is True:
        return True
    detail = ''
    if isinstance(result, dict) and isinstance(result.get('data'), dict):
        detail = str(result['data'].get('error') or '')
    _log_error(f'QQ 官方机器人 Markdown 发送失败：{detail or result!r}')
    return False


# ---------------------------------------------------------------------------
# KOOK
# ---------------------------------------------------------------------------
def resolve_kook_target(plugin_event) -> dict | None:
    data = getattr(plugin_event, 'data', None)
    func_type = _func_type(plugin_event)
    group_id = _clean_id(getattr(data, 'group_id', None))
    if group_id in ('-1', '0'):
        group_id = ''
    user_id = _clean_id(getattr(data, 'user_id', None))
    is_group = func_type.startswith('group_message') or (not func_type and bool(group_id))
    if is_group and group_id:
        return {'chat_type': 'group', 'chat_id': group_id}
    if user_id:
        return {'chat_type': 'private', 'chat_id': user_id}
    return None


def _import_olivos():
    import OlivOS

    return OlivOS


def _kook_upload_image(plugin_event, image_bytes: bytes) -> str | None:
    try:
        olivos = _import_olivos()
        event_action = getattr(getattr(olivos, 'kaiheilaSDK', None), 'event_action', None)
        uploader = getattr(event_action, 'setResourceUploadFast', None)
        if not callable(uploader):
            return None
        data_uri = 'base64://' + base64.b64encode(image_bytes).decode('ascii')
        url = uploader(plugin_event, data_uri, 'images')
        if isinstance(url, str) and url.strip():
            return url.strip()
    except Exception as exception_object:
        _log_error(f'KOOK 图片上传失败：{exception_object!r}')
    return None


def _kook_theme(style) -> str:
    if isinstance(style, str) and style in ('primary', 'secondary', 'danger', 'warning', 'info', 'success'):
        return style
    mapping = {0: 'secondary', 1: 'primary', 2: 'danger', 3: 'success'}
    try:
        return mapping.get(int(style), 'primary')
    except (TypeError, ValueError):
        return 'primary'


def _send_kook(plugin_event, text: str, image_bytes: bytes | None, buttons) -> bool:
    target = resolve_kook_target(plugin_event)
    if target is None:
        return False
    inde_api = getattr(plugin_event, 'indeAPI', None)
    creator = getattr(inde_api, 'create_message', None)
    if not callable(creator):
        return False
    modules = []
    if image_bytes is not None:
        image_url = _kook_upload_image(plugin_event, image_bytes)
        if not image_url:
            return False
        modules.append({
            'type': 'image-group',
            'elements': [{'type': 'image', 'src': image_url}],
        })
    text_value = str(text or '').strip()
    if text_value:
        modules.append({
            'type': 'section',
            'text': {'type': 'plain-text', 'content': text_value},
        })
    if buttons:
        for row in _layout_buttons(buttons, 'kaiheila_link'):
            elements = []
            for button in row:
                label = str(button.get('label') or '')
                command = str(button.get('command') or '')
                elements.append({
                    'type': 'button',
                    'theme': _kook_theme(button.get('style', 1)),
                    'value': command,
                    'click': 'return-val',
                    'text': {'type': 'plain-text', 'content': label},
                })
            if elements:
                modules.append({'type': 'action-group', 'elements': elements})
    if not modules:
        return False
    card = {'type': 'card', 'theme': 'primary', 'size': 'lg', 'modules': modules}
    try:
        result = creator(target['chat_type'], target['chat_id'], 10, json.dumps([card], ensure_ascii=False))
    except Exception as exception_object:
        _log_error(f'KOOK 卡片消息发送异常：{exception_object!r}')
        return False
    if isinstance(result, dict):
        return result.get('active') is True
    return bool(result)


def send_interactive(plugin_event, text: str, image_bytes: bytes | None = None, buttons=None) -> bool:
    """在 KOOK / QQ 官方机器人发送带交互按钮的图文消息；不支持或失败返回 False。"""
    if image_bytes is None and not buttons:
        return False
    sdk = _sdk(plugin_event)
    try:
        if sdk == 'qqGuildv2_link':
            return _send_qq(plugin_event, text, image_bytes, buttons)
        if sdk == 'kaiheila_link':
            return _send_kook(plugin_event, text, image_bytes, buttons)
    except Exception as exception_object:
        _log_error(f'交互消息发送异常：{exception_object!r}')
    return False
