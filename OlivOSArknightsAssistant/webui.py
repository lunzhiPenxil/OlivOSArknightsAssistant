"""插件 WebUI 后端：设置管理、缓存浏览与手动刷新缓存。

页面通过 OlivOS WebUI 插件页消息桥调用 Event.menu → 本模块；
响应只使用 JSON 可序列化数据，并通过原事件的 send('webui', request_id, response) 回包。
"""

import copy
import os
import threading
import time

from . import config, gacha, message, operators, storage, utils

EVENT_STATE = f'{config.plugin_name}_WebUI_State'
EVENT_SAVE_SETTINGS = f'{config.plugin_name}_WebUI_SaveSettings'
EVENT_REFRESH = f'{config.plugin_name}_WebUI_Refresh'
EVENT_BROWSE = f'{config.plugin_name}_WebUI_Browse'

_REFRESH_TARGETS = ('pools', 'operators')
_REFRESH_LABELS = {'pools': '卡池数据', 'operators': '干员数据'}
IMAGE_CACHE_LIMIT = 500

_refresh_lock = threading.Lock()
_refresh_status = {
    target: {'running': False, 'ok': None, 'message': '', 'finished_at': 0} for target in _REFRESH_TARGETS
}


def _ts_text(timestamp) -> str:
    try:
        value = int(timestamp)
    except (TypeError, ValueError):
        return ''
    if value <= 0:
        return ''
    try:
        return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(value))
    except (OverflowError, OSError, ValueError):
        return ''


def _display_path(path) -> str:
    try:
        relative = os.path.relpath(os.fspath(path))
    except (TypeError, ValueError):
        relative = str(path)
    return relative.replace('\\', '/')


def _file_info(path) -> dict:
    info = {'path': _display_path(path), 'exists': False, 'size': 0, 'mtime': 0, 'mtime_text': ''}
    try:
        stat = os.stat(path)
    except OSError:
        return info
    info.update(
        exists=True,
        size=int(stat.st_size),
        mtime=int(stat.st_mtime),
        mtime_text=_ts_text(stat.st_mtime),
    )
    return info


def _operator_snapshot() -> tuple[bool, dict, dict]:
    try:
        if not operators.has_operator_data():
            return False, {}, {'generated_at': 0, 'source': '', 'builtin': True}
        entries = operators.get_operators()
        info = operators.operator_data_info()
        return True, entries, info
    except ValueError:
        return False, {}, {'generated_at': 0, 'source': '', 'builtin': True}


def _pools_state() -> list[dict]:
    now = time.time()
    pools = []
    for pool in gacha.list_pools():
        up = []
        for rarity in sorted(pool.up, reverse=True):
            bucket = pool.up[rarity]
            if not bucket.operators:
                continue
            up.append({
                'rarity': rarity,
                'rate': round(float(bucket.rate), 6),
                'names': [operator.name for operator in bucket.operators],
            })
        counts = {str(rarity): len(pool.operators.get(rarity) or []) for rarity in sorted(pool.operators, reverse=True)}
        pools.append({
            'pool_id': pool.pool_id,
            'name': pool.name,
            'rule_type': pool.rule_type,
            'rule_label': gacha.rule_type_label(pool.rule_type),
            'open_time': int(pool.open_time),
            'end_time': int(pool.end_time),
            'open_text': _ts_text(pool.open_time),
            'end_text': _ts_text(pool.end_time),
            'active': bool(pool.open_time <= now <= pool.end_time),
            'up': up,
            'operator_counts': counts,
            'total_operators': sum(counts.values()),
        })
    return pools


def _operator_cache_state() -> dict:
    available, entries, info = _operator_snapshot()
    recruit_count = sum(1 for entry in entries.values() if entry.get('recruit')) if available else 0
    generated_at = 0
    try:
        generated_at = int(info.get('generated_at') or 0)
    except (TypeError, ValueError):
        generated_at = 0
    return {
        'available': available,
        'count': len(entries) if available else 0,
        'recruit_count': recruit_count,
        'generated_at': generated_at,
        'generated_text': _ts_text(generated_at),
        'source': str(info.get('source') or ''),
        'builtin': bool(info.get('builtin', True)),
        'cache_file': _file_info(storage.get_user_operators_path()),
    }


def _pool_cache_state() -> dict:
    file_info = _file_info(storage.get_user_pools_path())
    return {
        'source': '用户缓存' if file_info['exists'] else '内置快照',
        'cache_file': file_info,
    }


def _image_dir_info(directory: str, operator_names: dict) -> dict:
    result = {
        'path': _display_path(directory),
        'exists': os.path.isdir(directory),
        'count': 0,
        'total_size': 0,
        'files': [],
        'truncated': False,
    }
    if not result['exists']:
        return result
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return result
    files = []
    total_size = 0
    for name in names:
        full_path = os.path.join(directory, name)
        try:
            stat = os.stat(full_path)
        except OSError:
            continue
        if not os.path.isfile(full_path):
            continue
        total_size += int(stat.st_size)
        char_id = os.path.splitext(name)[0]
        files.append({
            'name': name,
            'char_id': char_id,
            'operator_name': operator_names.get(char_id, ''),
            'size': int(stat.st_size),
            'mtime': int(stat.st_mtime),
            'mtime_text': _ts_text(stat.st_mtime),
        })
    result['count'] = len(files)
    result['total_size'] = total_size
    result['truncated'] = len(files) > IMAGE_CACHE_LIMIT
    result['files'] = files[:IMAGE_CACHE_LIMIT]
    return result


def _image_cache_state() -> dict:
    available, entries, _info = _operator_snapshot()
    operator_names = {char_id: str(entry.get('name') or '') for char_id, entry in entries.items()} if available else {}
    return {
        'avatar': _image_dir_info(storage.get_avatar_dir(), operator_names),
        'art': _image_dir_info(storage.get_art_dir(), operator_names),
    }


def _files_state() -> list[dict]:
    entries = [
        ('全局配置', storage.get_global_config_path()),
        ('用户卡池缓存', storage.get_user_pools_path()),
        ('用户干员缓存', storage.get_user_operators_path()),
        ('抽卡记录数据库', storage.get_history_db_path()),
        ('提醒数据库', storage.get_reminder_db_path()),
    ]
    files = []
    for label, path in entries:
        info = _file_info(path)
        info['label'] = label
        files.append(info)
    return files


def get_refresh_status() -> dict:
    with _refresh_lock:
        return copy.deepcopy(_refresh_status)


def _finish_refresh(target: str, ok: bool, message_text: str) -> None:
    with _refresh_lock:
        _refresh_status[target].update(
            running=False,
            ok=ok,
            message=message_text,
            finished_at=int(time.time()),
        )


def _refresh_worker(Proc, target: str) -> None:
    label = _REFRESH_LABELS[target]
    try:
        if target == 'pools':
            pools, saved = message.refresh_pools_locked(Proc)
            detail = f'当前开放 {len(pools)} 个卡池'
        else:
            entries, saved = message.refresh_operators_locked(Proc)
            detail = f'共载入 {len(entries)} 名干员'
        notes = '' if saved else '（写入缓存文件失败，仅本次运行有效）'
        _finish_refresh(target, True, f'{label}刷新完成，{detail}{notes}')
        utils.info_log(Proc, f'WebUI 手动刷新{label}完成：{detail}{notes}')
    except Exception as exception_object:
        message_text = f'{label}刷新失败：{exception_object}'
        _finish_refresh(target, False, message_text)
        utils.error_log(Proc, f'WebUI 手动刷新{label}失败：{exception_object!r}')


def start_refresh(Proc, target: str) -> dict:
    """在后台线程启动手动刷新，立即返回，不阻塞 WebUI 事件线程。"""
    if target not in ('pools', 'operators', 'all'):
        return {'ok': False, 'error': '无效的刷新目标'}
    targets = list(_REFRESH_TARGETS) if target == 'all' else [target]
    started = []
    already_running = []
    for item in targets:
        with _refresh_lock:
            status = _refresh_status[item]
            if status['running']:
                already_running.append(item)
                continue
            status.update(running=True, ok=None, message=f'正在刷新{_REFRESH_LABELS[item]}…', finished_at=0)
            started.append(item)
        thread = threading.Thread(
            target=_refresh_worker,
            args=(Proc, item),
            name=f'{config.plugin_name}-webui-refresh-{item}',
            daemon=True,
        )
        thread.start()
    response = {
        'ok': True,
        'started': started,
        'already_running': already_running,
        'refresh': get_refresh_status(),
    }
    if started:
        labels = '、'.join(_REFRESH_LABELS[item] for item in started)
        response['message'] = f'已开始刷新：{labels}'
    else:
        response['message'] = '刷新任务已在进行中'
    return response


def build_state(Proc) -> dict:
    """构建 WebUI 总览状态：设置、卡池、干员缓存、图片缓存、文件与刷新状态。"""
    global_config = storage.load_global_config()
    settings = {
        'default_output_mode': global_config.get('default_output_mode', config.output_mode_image),
        'avatar_enable': bool(global_config.get('avatar_enable', True)),
        'pool_update_command_enable': bool(global_config.get('pool_update_command_enable', False)),
        'operator_update_command_enable': bool(global_config.get('operator_update_command_enable', False)),
    }
    now = int(time.time())
    return {
        'ok': True,
        'settings': settings,
        'pools': _pools_state(),
        'pool_cache': _pool_cache_state(),
        'operator_cache': _operator_cache_state(),
        'image_cache': _image_cache_state(),
        'files': _files_state(),
        'refresh': get_refresh_status(),
        'updated_at': now,
        'updated_text': _ts_text(now),
    }


def save_settings(payload) -> dict:
    if not isinstance(payload, dict):
        return {'ok': False, 'error': '设置数据格式不正确'}
    mode = payload.get('default_output_mode')
    avatar_enable = payload.get('avatar_enable')
    if mode not in (config.output_mode_image, config.output_mode_text):
        return {'ok': False, 'error': '默认输出模式无效'}
    if not isinstance(avatar_enable, bool):
        return {'ok': False, 'error': '头像开关必须为布尔值'}
    for bool_key in ('pool_update_command_enable', 'operator_update_command_enable'):
        if bool_key in payload and not isinstance(payload[bool_key], bool):
            return {'ok': False, 'error': '更新指令开关必须为布尔值'}
    global_config = storage.load_global_config()
    global_config['default_output_mode'] = mode
    global_config['avatar_enable'] = avatar_enable
    for bool_key in ('pool_update_command_enable', 'operator_update_command_enable'):
        if bool_key in payload:
            global_config[bool_key] = payload[bool_key]
    if not storage.save_global_config(global_config):
        return {'ok': False, 'error': '保存设置失败，请查看日志'}
    utils.info_log(utils.get_runtime_proc(), 'WebUI 已更新全局设置')
    return {'ok': True, 'settings': global_config, 'message': '设置已保存'}


def browse_operators() -> dict:
    available, entries, _info = _operator_snapshot()
    if not available:
        return {'ok': False, 'error': '干员数据尚未载入，请先刷新干员数据'}
    rows = []
    for char_id, entry in entries.items():
        rows.append({
            'char_id': char_id,
            'name': str(entry.get('name') or ''),
            'rarity': int(entry.get('rarity') or 0),
            'profession': str(entry.get('profession') or ''),
            'sub_profession': str(entry.get('sub_profession') or ''),
            'camp': str(entry.get('camp') or ''),
            'recruit': bool(entry.get('recruit')),
            'skills': len(entry.get('skills') or []),
        })
    return {'ok': True, 'target': 'operators', 'count': len(rows), 'operators': rows}


def handle_browse(payload) -> dict:
    if not isinstance(payload, dict):
        return {'ok': False, 'error': '浏览参数格式不正确'}
    target = payload.get('target')
    if target == 'operators':
        return browse_operators()
    if target == 'pools':
        return {'ok': True, 'target': 'pools', 'pools': _pools_state()}
    if target == 'images':
        return {'ok': True, 'target': 'images', 'cache': _image_cache_state()}
    if target == 'files':
        return {'ok': True, 'target': 'files', 'files': _files_state()}
    return {'ok': False, 'error': '未知的浏览目标'}


def dispatch_webui_event(Proc, event_name: str, payload) -> dict:
    if event_name == EVENT_STATE:
        return build_state(Proc)
    if event_name == EVENT_SAVE_SETTINGS:
        return save_settings(payload)
    if event_name == EVENT_REFRESH:
        if not isinstance(payload, dict) or not isinstance(payload.get('target'), str):
            return {'ok': False, 'error': '缺少刷新目标'}
        return start_refresh(Proc, payload['target'])
    if event_name == EVENT_BROWSE:
        return handle_browse(payload)
    return {'ok': False, 'error': '未知的 WebUI 事件'}


def handle_webui_event(plugin_event, Proc) -> None:
    """处理来自插件 WebUI 页面的请求。"""
    data = getattr(plugin_event, 'data', None)
    if getattr(data, 'namespace', None) != config.plugin_name:
        return
    context = getattr(data, 'webui', None)
    if not isinstance(context, dict):
        return
    request_id = context.get('request_id')
    if not isinstance(request_id, str) or not request_id or len(request_id) > 128:
        return
    event_name = getattr(data, 'event', '')
    payload = getattr(data, 'payload', None)
    try:
        response = dispatch_webui_event(Proc, event_name, payload)
    except Exception as exception_object:
        utils.error_log(Proc, f'WebUI 请求处理异常（{event_name}）：{exception_object!r}')
        response = {'ok': False, 'error': '插件内部错误，请查看日志'}
    if not isinstance(response, dict):
        response = {'ok': False, 'error': '插件返回了无效的数据'}
    try:
        sent = plugin_event.send('webui', request_id, response)
    except Exception as exception_object:
        utils.error_log(Proc, f'WebUI 回包发送异常（{event_name}）：{exception_object!r}')
        return
    if not sent:
        utils.error_log(Proc, f'WebUI 回包入队失败（{event_name}）')
