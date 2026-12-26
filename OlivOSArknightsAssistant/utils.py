"""
通用工具模块：事件字段提取、OP 码处理、指令解析、JSON 文件读写与日志。
"""

import base64
import copy
import json
import os
import re
import threading
import time
from typing import Any

from . import config

gProc = None

_file_lock = threading.RLock()

_reply_segment_pattern = re.compile(r'^\[(?:OP|CQ):reply,[^\]]*\]\s*')
_at_segment_pattern = re.compile(r'^\[(?:OP|CQ):at,(?P<params>[^\]]*)\]\s*')


def safe_str(value: Any) -> str:
    """把任意对象安全转成字符串。"""
    try:
        return str(value)
    except Exception:
        return ''


def op_escape(value: Any) -> str:
    """转义 OP 码参数中的保留字符。"""
    return safe_str(value).replace('&', '&amp;').replace('[', '&#91;').replace(']', '&#93;').replace(',', '&#44;')


def set_runtime_proc(Proc) -> None:
    """保存插件加载器进程对象，便于后续主动发送等场景取用。"""
    global gProc
    gProc = Proc


def get_runtime_proc():
    """获取当前插件加载器进程对象。"""
    return gProc


def log_message(Proc, log_level: int, level_name: str, message_text: str) -> None:
    """输出日志；脱离 OlivOS 环境时退化为 stdout，方便单测排查。"""
    full_message = f'[{config.plugin_name}][{level_name}] {safe_str(message_text)}'
    if Proc is not None and hasattr(Proc, 'log'):
        try:
            Proc.log(log_level, full_message, [])
            return
        except Exception as exception_object:
            print(f'[日志输出失败] {exception_object!r} {full_message}')
            return
    print(full_message)


def debug_log(Proc, message_text: str) -> None:
    """Debug 级日志。"""
    log_message(Proc, 0, 'DEBUG', message_text)


def info_log(Proc, message_text: str) -> None:
    """Info 级日志。"""
    log_message(Proc, 2, 'INFO', message_text)


def error_log(Proc, message_text: str) -> None:
    """Error 级日志。"""
    log_message(Proc, 4, 'ERROR', message_text)


def get_message_text_from_event(plugin_event) -> str:
    """获取当前事件的原始消息字符串。"""
    data = getattr(plugin_event, 'data', None)
    return safe_str(getattr(data, 'message', ''))


def get_platform_from_event(plugin_event) -> str:
    """获取事件来源平台标识。"""
    platform = getattr(plugin_event, 'platform', None)
    if isinstance(platform, dict):
        return safe_str(platform.get('platform', 'unknown'))
    return 'unknown'


def get_sender_id_from_event(plugin_event) -> str:
    """获取发送者 user_id。"""
    data = getattr(plugin_event, 'data', None)
    return safe_str(getattr(data, 'user_id', ''))


def get_sender_name_from_event(plugin_event) -> str:
    """获取发送者昵称。"""
    data = getattr(plugin_event, 'data', None)
    sender = getattr(data, 'sender', None)
    if isinstance(sender, dict):
        return safe_str(sender.get('name', ''))
    return ''


def get_group_id_from_event(plugin_event) -> str:
    """获取 group_id；私聊场景由调用方判断 group_id == -1。"""
    data = getattr(plugin_event, 'data', None)
    return safe_str(getattr(data, 'group_id', '') or '')


def get_user_key(plugin_event) -> str:
    """用于抽卡历史存储的用户键（平台:用户 ID）；取不到用户 ID 时返回空字符串。"""
    user_id = get_sender_id_from_event(plugin_event)
    if not user_id:
        return ''
    return f'{get_platform_from_event(plugin_event)}:{user_id}'


def get_guess_scope_id(plugin_event) -> str:
    """猜干员会话作用域：群聊按群共享，私聊按用户 ID。"""
    group_id = get_group_id_from_event(plugin_event).strip()
    if group_id not in ('', '-1', '0'):
        data = getattr(plugin_event, 'data', None)
        host_id = safe_str(getattr(data, 'host_id', '')).strip()
        if host_id and host_id not in ('-1', '0'):
            return f'group:{host_id}:{group_id}'
        return f'group:{group_id}'
    return get_sender_id_from_event(plugin_event)


def get_current_bot_target_ids(plugin_event) -> list[str]:
    """返回所有可用于指名当前 Bot 的账号 ID（self_id、bot_info.id、sub_self_id）。"""
    target_id_list = []
    base_info = getattr(plugin_event, 'base_info', None)
    if isinstance(base_info, dict):
        target_id_list.append(base_info.get('self_id'))
    else:
        target_id_list.append(getattr(base_info, 'self_id', None))
    bot_info = getattr(plugin_event, 'bot_info', None)
    target_id_list.append(getattr(bot_info, 'id', None))
    extend = getattr(getattr(plugin_event, 'data', None), 'extend', None)
    if isinstance(extend, dict):
        target_id_list.append(extend.get('sub_self_id'))
    normalized_id_list: list[str] = []
    for target_id in target_id_list:
        normalized_id = safe_str(target_id).strip() if target_id is not None else ''
        if normalized_id and normalized_id not in normalized_id_list:
            normalized_id_list.append(normalized_id)
    return normalized_id_list


_bot_name_lock = threading.RLock()
_bot_name_cache: dict[tuple[str, str, str], frozenset] = {}


def _get_current_bot_names(plugin_event) -> set[str]:
    """获取当前 Bot 的昵称集合（QQ 官方群/C2C 的 @ 段可能只带昵称可匹配）。"""
    platform = getattr(plugin_event, 'platform', None)
    sdk = safe_str(platform.get('sdk', '')) if isinstance(platform, dict) else ''
    if sdk != 'qqGuildv2_link':
        return set()
    bot_info = getattr(plugin_event, 'bot_info', None)
    bot_hash = safe_str(getattr(bot_info, 'hash', '') or '')
    base_info = getattr(plugin_event, 'base_info', None)
    if isinstance(base_info, dict):
        self_id = safe_str(base_info.get('self_id', ''))
    else:
        self_id = safe_str(getattr(base_info, 'self_id', ''))
    cache_key = (sdk, bot_hash, self_id)
    with _bot_name_lock:
        cached = _bot_name_cache.get(cache_key)
        if cached is not None:
            return set(cached)
    names: set[str] = set()
    extends = getattr(bot_info, 'extends', None)
    if isinstance(extends, dict):
        for key in ('name', 'nickname', 'username'):
            value = extends.get(key)
            if isinstance(value, str) and value.strip():
                names.add(value.strip())
    get_login_info = getattr(plugin_event, 'get_login_info', None)
    if callable(get_login_info):
        try:
            result = get_login_info()
            if isinstance(result, dict):
                data = result.get('data') if isinstance(result.get('data'), dict) else {}
                for value in (result.get('name'), data.get('name'), data.get('username')):
                    if isinstance(value, str) and value.strip():
                        names.add(value.strip())
        except Exception:
            pass
    if names:
        with _bot_name_lock:
            _bot_name_cache[cache_key] = frozenset(names)
    return names


def strip_reply_segment(message_text: str) -> str:
    """去掉消息开头可能存在的 [OP:reply,id=xxx] 引用段。"""
    remaining_text = safe_str(message_text)
    while True:
        remaining_text = remaining_text.lstrip()
        matched_reply = _reply_segment_pattern.match(remaining_text)
        if not matched_reply:
            return remaining_text
        remaining_text = remaining_text[matched_reply.end() :]


def parse_at_segments(message_text: str) -> tuple[list[dict[str, str]], str]:
    """解析消息开头连续出现的 at 段，返回 (at 列表, 剩余文本)。"""
    remaining_text = safe_str(message_text)
    at_item_list: list[dict[str, str]] = []
    while True:
        remaining_text = remaining_text.lstrip()
        matched_at = _at_segment_pattern.match(remaining_text)
        if not matched_at:
            break
        params: dict[str, str] = {}
        for item in safe_str(matched_at.group('params')).split(','):
            key, separator, value = item.partition('=')
            if separator:
                params[key.strip().casefold()] = value.strip()
        at_item_list.append({
            'id': safe_str(params.get('id') or params.get('qq') or ''),
            'name': safe_str(params.get('name') or ''),
        })
        remaining_text = remaining_text[matched_at.end() :]
    return at_item_list, remaining_text.lstrip()


def is_at_to_current_bot(at_item_list: list[dict[str, str]], plugin_event) -> bool:
    """判断 at 列表里是否包含当前 bot 或 all。

    QQ 官方群/C2C 的 @ 段可能使用群内 openid 或只带机器人昵称，不能只比较 bot id；
    优先参考适配器标记的 qq_at_bot，并用机器人昵称兜底匹配。
    """
    extend = getattr(getattr(plugin_event, 'data', None), 'extend', None)
    if isinstance(extend, dict) and extend.get('qq_at_bot') is True:
        return True
    current_bot_id_set = set(get_current_bot_target_ids(plugin_event))
    current_bot_id_set.add('all')
    for at_item in at_item_list:
        if safe_str(at_item.get('id', '')).strip() in current_bot_id_set:
            return True
    bot_names = _get_current_bot_names(plugin_event)
    if bot_names:
        for at_item in at_item_list:
            name = safe_str(at_item.get('name', '')).strip().lstrip('@')
            if name and name in bot_names:
                return True
    return False


def split_first_token(message_text: str) -> tuple[str, str]:
    """从头部切出第一个空白分隔的 token，返回 (token, 剩余文本)。"""
    stripped_text = safe_str(message_text).lstrip()
    if not stripped_text:
        return '', ''
    token_list = stripped_text.split(None, 1)
    return token_list[0], (token_list[1] if len(token_list) > 1 else '')


def parse_arknights_command(
    message_text: str,
    prefix_list: list[str] | None = None,
) -> dict[str, Any]:
    """
    解析 /方舟 子命令 形式的指令。

    命中返回 {'is_command': True, 'prefix': '/', 'subcommand': '单抽', 'argument': '文字'}；
    未命中（无前缀、不是「方舟」开头或没有子命令）返回 is_command=False。
    同时支持 /方舟 单抽 与 /方舟单抽 两种写法。
    """
    cleaned_text = strip_reply_segment(safe_str(message_text)).strip()
    real_prefix_list = list(prefix_list if prefix_list is not None else config.allowed_prefix_list)
    matched_prefix = ''
    remaining_text = cleaned_text
    for prefix_text in real_prefix_list:
        if cleaned_text.startswith(prefix_text):
            matched_prefix = prefix_text
            remaining_text = cleaned_text[len(prefix_text) :].lstrip()
            break

    empty_result = {
        'is_command': False,
        'prefix': '',
        'subcommand': '',
        'argument': '',
        'remaining_text': cleaned_text,
    }
    if not matched_prefix:
        return empty_result
    if not remaining_text.startswith(config.command_root):
        return empty_result

    rest = remaining_text[len(config.command_root) :].strip()
    if not rest:
        return empty_result

    subcommand, argument = split_first_token(rest)
    return {
        'is_command': bool(subcommand),
        'prefix': matched_prefix,
        'subcommand': subcommand,
        'argument': argument,
        'remaining_text': remaining_text,
    }


def reply_message(
    plugin_event,
    message_text: str,
    flag_log: bool = True,
    image_bytes: bytes | None = None,
    buttons=None,
) -> Any:
    """统一回复封装：回复失败只记录日志，不向上抛出。

    KOOK / QQ 官方机器人事件传入 buttons 或 image_bytes 时优先发送交互消息；
    其他平台或富消息失败时回退为文本/OP 图片回复。
    flag_log=False 时关闭 OlivOS 的回复日志记录（用于 base64 图片等超长消息，
    避免把整段图片数据写入日志拖慢回复）。
    """
    if image_bytes is not None or buttons is not None:
        try:
            from . import platform_adapter

            if platform_adapter.send_interactive(
                plugin_event,
                message_text,
                image_bytes=image_bytes,
                buttons=buttons,
            ):
                return True
        except Exception as exception_object:
            error_log(get_runtime_proc(), f'交互消息发送失败，回退普通回复：{exception_object!r}')
    if image_bytes is not None:
        try:
            image_b64 = base64.b64encode(image_bytes).decode('ascii')
            message_text = f'[OP:image,file=base64://{image_b64}]\n{message_text}'
            flag_log = False
        except Exception as exception_object:
            error_log(get_runtime_proc(), f'图片消息编码失败：{exception_object!r}')
    try:
        if flag_log:
            return plugin_event.reply(message_text)
        return plugin_event.reply(message_text, flag_log=False)
    except Exception as exception_object:
        error_log(get_runtime_proc(), f'回复消息失败：{exception_object!r}')
        return None


def deep_copy_default(default_value: Any) -> Any:
    """对默认值做深拷贝，避免把模块级默认字典改脏。"""
    return copy.deepcopy(default_value)


def ensure_folder(folder_path: str) -> str:
    """确保目录存在；空路径直接返回。"""
    if folder_path:
        os.makedirs(folder_path, exist_ok=True)
    return folder_path


def read_json_file(file_path: str, default_value: Any, kind: str = 'JSON') -> Any:
    """
    读取 JSON 文件，失败时返回默认值。

    文件不存在是首次运行的正常情况；解析失败时把损坏文件归档为
    <文件名>.corrupt-<时间戳>，避免后续覆盖写回时把现场抹掉。
    """
    file_path = os.fspath(file_path)
    if not os.path.exists(file_path):
        return deep_copy_default(default_value)

    with _file_lock:
        try:
            with open(file_path, encoding='utf-8') as file_object:
                return json.load(file_object)
        except Exception as exception_object:
            error_log(
                get_runtime_proc(),
                f'{kind} 读取失败：{file_path}（{type(exception_object).__name__}: {exception_object}）',
            )
            try:
                archive_path = f'{file_path}.corrupt-{int(time.time())}'
                os.replace(file_path, archive_path)
                error_log(get_runtime_proc(), f'损坏的 {kind} 已归档为 {archive_path}')
            except Exception as archive_exception:
                error_log(
                    get_runtime_proc(),
                    f'归档损坏的 {kind} 失败（{file_path}）：{archive_exception!r}',
                )
            return deep_copy_default(default_value)


def save_json_file(file_path: str, data: Any, kind: str = 'JSON') -> bool:
    """保存 JSON 文件，成功返回 True。

    写盘顺序：同目录临时文件 → fsync → 原子替换，避免留下半个 JSON。
    """
    file_path = os.fspath(file_path)
    with _file_lock:
        temp_path = ''
        try:
            ensure_folder(os.path.dirname(file_path))
            temp_path = f'{file_path}.tmp-{os.getpid()}-{threading.get_ident()}'
            with open(temp_path, 'w', encoding='utf-8') as file_object:
                json.dump(data, file_object, ensure_ascii=False, indent=2)
                file_object.flush()
                os.fsync(file_object.fileno())
            os.replace(temp_path, file_path)
            return True
        except Exception as exception_object:
            error_log(
                get_runtime_proc(),
                f'{kind} 保存失败：{file_path}（{type(exception_object).__name__}: {exception_object}）',
            )
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except Exception as remove_exception:
                    error_log(
                        get_runtime_proc(),
                        f'清理临时文件失败（{temp_path}）：{remove_exception!r}',
                    )
            return False
