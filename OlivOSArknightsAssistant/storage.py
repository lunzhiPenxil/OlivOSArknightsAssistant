"""
持久化模块：全局配置（plugin/data 下的 JSON）、用户保底状态（SQLite）与猜干员会话（SQLite）。

- 全局配置：plugin/data/<namespace>/global_config.json，所有用户共用。
- 用户保底状态：plugin/data/<namespace>/gacha.db（SQLite），按平台 + 用户 ID 隔离，
  不依赖 OlivOS 自带的 Proc.database；读写由 state_lock 串行化，避免并发抽卡时丢失保底次数。
- 猜干员会话：plugin/data/<namespace>/guess.db（SQLite），群聊按群共享、私聊按用户，
  独立于插件进程与 Proc 缓存，跨插件重载保留进行中的游戏进度；读写由 guess_lock 串行化。
"""

import copy
import json
import os
import sqlite3
import threading
import time
from typing import Any

from . import config, gacha, utils

state_lock = threading.RLock()
guess_lock = threading.RLock()


def get_data_dir() -> str:
    """插件可写数据目录。"""
    return config.plugin_data_dir


def get_avatar_dir() -> str:
    """干员头像缓存目录。"""
    return os.path.join(config.plugin_data_dir, config.avatar_folder_name)


def get_avatar_icon_dir() -> str:
    """干员方形头像图标缓存目录。"""
    return os.path.join(config.plugin_data_dir, config.avatar_icon_folder_name)


def get_material_icon_dir() -> str:
    """材料图标缓存目录。"""
    return os.path.join(config.plugin_data_dir, config.material_icon_folder_name)


def get_art_dir() -> str:
    """单抽精一立绘缓存目录。"""
    return os.path.join(config.plugin_data_dir, config.art_folder_name)


def get_global_config_path() -> str:
    """全局配置文件路径。"""
    return os.path.join(config.plugin_data_dir, config.global_config_file_name)


def get_user_pools_path() -> str:
    """用户在线更新后的卡池数据文件路径。"""
    return os.path.join(config.plugin_data_dir, config.user_pools_file_name)


def get_user_operators_path() -> str:
    """用户在线更新后的干员数据文件路径。"""
    return os.path.join(config.plugin_data_dir, config.user_operators_file_name)


def get_history_db_path() -> str:
    """抽卡历史 SQLite 数据库路径。"""
    return os.path.join(config.plugin_data_dir, config.history_db_file_name)


def get_reminder_db_path() -> str:
    """提醒 SQLite 数据库路径。"""
    return os.path.join(config.plugin_data_dir, config.reminder_db_file_name)


def get_gacha_db_path() -> str:
    """用户保底状态 SQLite 数据库路径。"""
    return os.path.join(config.plugin_data_dir, config.gacha_db_file_name)


def get_guess_db_path() -> str:
    """猜干员会话 SQLite 数据库路径。"""
    return os.path.join(config.plugin_data_dir, config.guess_db_file_name)


def ensure_data_dir() -> None:
    """初始化数据目录（包含头像与立绘缓存目录）。"""
    try:
        utils.ensure_folder(get_avatar_dir())
        utils.ensure_folder(get_avatar_icon_dir())
        utils.ensure_folder(get_material_icon_dir())
        utils.ensure_folder(get_art_dir())
    except Exception as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'创建插件数据目录失败：{exception_object!r}')


def load_global_config() -> dict[str, Any]:
    """读取全局配置；缺失或损坏时回退默认值。"""
    config_path = get_global_config_path()
    raw = utils.read_json_file(config_path, None, kind='全局配置')
    normalized = copy.deepcopy(config.default_global_config)
    if not isinstance(raw, dict):
        return normalized

    output_mode = raw.get('default_output_mode')
    if output_mode in (config.output_mode_image, config.output_mode_text):
        normalized['default_output_mode'] = output_mode
    for bool_key in ('pool_update_command_enable', 'operator_update_command_enable'):
        if isinstance(raw.get(bool_key), bool):
            normalized[bool_key] = raw[bool_key]
    return normalized


def save_global_config(global_config: dict[str, Any]) -> bool:
    """保存全局配置，返回是否写入成功。"""
    return utils.save_json_file(get_global_config_path(), global_config, kind='全局配置')


def ensure_global_config() -> None:
    """首次运行时写出默认全局配置文件，方便用户查找和修改。"""
    config_path = get_global_config_path()
    if os.path.exists(config_path):
        return
    try:
        utils.ensure_folder(os.path.dirname(config_path))
    except Exception as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'创建插件数据目录失败：{exception_object!r}')
        return
    save_global_config(copy.deepcopy(config.default_global_config))


_GACHA_SCHEMA = """
CREATE TABLE IF NOT EXISTS gacha_states (
    user_key TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    updated_ts INTEGER NOT NULL
);
"""


def _open_gacha_db() -> sqlite3.Connection:
    """打开保底状态数据库并确保表结构存在（调用方持有 state_lock 并负责关闭）。"""
    utils.ensure_folder(config.plugin_data_dir)
    connection = sqlite3.connect(get_gacha_db_path(), timeout=5)
    connection.executescript(_GACHA_SCHEMA)
    return connection


def init_gacha_db() -> bool:
    """初始化用户保底状态数据库（插件 init 时调用）；失败返回 False。"""
    try:
        with state_lock:
            connection = _open_gacha_db()
            connection.close()
        return True
    except (sqlite3.Error, OSError) as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'初始化保底状态数据库失败：{exception_object!r}')
        return False


def _get_user_state_key(plugin_event) -> str:
    """保底状态主键：平台 + 用户 ID。"""
    platform = utils.get_platform_from_event(plugin_event)
    user_id = utils.get_sender_id_from_event(plugin_event)
    if not user_id:
        return ''
    return f'{platform}:{user_id}'


def _clear_user_state(Proc, user_key: str) -> bool:
    """清除指定用户的保底状态记录。"""
    try:
        with state_lock:
            connection = _open_gacha_db()
            try:
                connection.execute('DELETE FROM gacha_states WHERE user_key = ?', (user_key,))
                connection.commit()
            finally:
                connection.close()
        return True
    except (sqlite3.Error, OSError) as exception_object:
        utils.error_log(Proc or utils.get_runtime_proc(), f'清除保底状态失败：{exception_object!r}')
        return False


def load_user_state(Proc, plugin_event, pool: gacha.Pool) -> tuple[dict, str | None]:
    """读取用户保底状态，返回 (state, 错误提示或 None)。"""
    user_key = _get_user_state_key(plugin_event)
    if not user_key:
        return gacha.initial_state(pool), '无法获取发送者 ID，本次按初始保底计算'

    try:
        with state_lock:
            connection = _open_gacha_db()
            try:
                row = connection.execute(
                    'SELECT state_json FROM gacha_states WHERE user_key = ?',
                    (user_key,),
                ).fetchone()
            finally:
                connection.close()
    except (sqlite3.Error, OSError) as exception_object:
        error_text = f'读取保底状态失败：{exception_object!r}'
        utils.error_log(Proc or utils.get_runtime_proc(), error_text)
        return gacha.initial_state(pool), error_text
    if row is None:
        return gacha.initial_state(pool), None
    try:
        raw = json.loads(row[0])
    except (TypeError, ValueError) as exception_object:
        error_text = f'保底状态数据损坏，已重置：{exception_object!r}'
        utils.error_log(Proc or utils.get_runtime_proc(), error_text)
        _clear_user_state(Proc, user_key)
        return gacha.initial_state(pool), error_text
    return gacha.normalize_state(raw, pool), None


def save_user_state(Proc, plugin_event, state: dict) -> bool:
    """保存用户保底状态，返回是否写入成功。"""
    user_key = _get_user_state_key(plugin_event)
    if not user_key:
        return False
    try:
        state_json = json.dumps(state, ensure_ascii=False, separators=(',', ':'))
        with state_lock:
            connection = _open_gacha_db()
            try:
                connection.execute(
                    'INSERT INTO gacha_states (user_key, state_json, updated_ts) VALUES (?, ?, ?) '
                    'ON CONFLICT(user_key) DO UPDATE SET '
                    'state_json = excluded.state_json, updated_ts = excluded.updated_ts',
                    (user_key, state_json, int(time.time())),
                )
                connection.commit()
            finally:
                connection.close()
        return True
    except (sqlite3.Error, OSError, TypeError, ValueError) as exception_object:
        utils.error_log(Proc or utils.get_runtime_proc(), f'保存保底状态失败：{exception_object!r}')
        return False


_GUESS_SCHEMA = """
CREATE TABLE IF NOT EXISTS guess_games (
    scope_key TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    updated_ts INTEGER NOT NULL
);
"""


def _open_guess_db() -> sqlite3.Connection:
    """打开猜干员数据库并确保表结构存在（调用方持有 guess_lock 并负责关闭）。"""
    utils.ensure_folder(config.plugin_data_dir)
    connection = sqlite3.connect(get_guess_db_path(), timeout=5)
    connection.executescript(_GUESS_SCHEMA)
    return connection


def init_guess_db() -> bool:
    """初始化猜干员会话数据库（插件 init 时调用）；失败返回 False。"""
    try:
        with guess_lock:
            connection = _open_guess_db()
            connection.close()
        return True
    except (sqlite3.Error, OSError) as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'初始化猜干员数据库失败：{exception_object!r}')
        return False


def _get_guess_scope_key(plugin_event) -> str:
    """猜干员会话主键：平台 + 会话作用域（群聊按群、私聊按用户）。"""
    platform = utils.get_platform_from_event(plugin_event)
    scope_id = utils.get_guess_scope_id(plugin_event)
    if not scope_id:
        return ''
    return f'{platform}:{scope_id}'


def load_guess_state(Proc, plugin_event) -> tuple[dict | None, str | None]:
    """读取进行中的猜干员会话（群聊共享/私聊按用户），返回 (state, 错误提示或 None)。"""
    scope_key = _get_guess_scope_key(plugin_event)
    if not scope_key:
        return None, '无法获取用户或群 ID'
    try:
        with guess_lock:
            connection = _open_guess_db()
            try:
                row = connection.execute(
                    'SELECT state_json FROM guess_games WHERE scope_key = ?',
                    (scope_key,),
                ).fetchone()
            finally:
                connection.close()
    except (sqlite3.Error, OSError) as exception_object:
        error_text = f'读取猜干员进度失败：{exception_object!r}'
        utils.error_log(Proc or utils.get_runtime_proc(), error_text)
        return None, error_text
    if row is None:
        return None, None
    try:
        state = json.loads(row[0])
    except (TypeError, ValueError) as exception_object:
        utils.error_log(Proc or utils.get_runtime_proc(), f'猜干员进度数据损坏，已清除：{exception_object!r}')
        clear_guess_state(Proc, plugin_event)
        return None, None
    return (state if isinstance(state, dict) else None), None


def save_guess_state(Proc, plugin_event, state: dict) -> bool:
    """保存猜干员会话（群聊共享/私聊按用户），返回是否写入成功。"""
    scope_key = _get_guess_scope_key(plugin_event)
    if not scope_key:
        return False
    try:
        state_json = json.dumps(state, ensure_ascii=False, separators=(',', ':'))
        with guess_lock:
            connection = _open_guess_db()
            try:
                connection.execute(
                    'INSERT INTO guess_games (scope_key, state_json, updated_ts) VALUES (?, ?, ?) '
                    'ON CONFLICT(scope_key) DO UPDATE SET '
                    'state_json = excluded.state_json, updated_ts = excluded.updated_ts',
                    (scope_key, state_json, int(time.time())),
                )
                connection.commit()
            finally:
                connection.close()
        return True
    except (sqlite3.Error, OSError, TypeError, ValueError) as exception_object:
        utils.error_log(Proc or utils.get_runtime_proc(), f'保存猜干员进度失败：{exception_object!r}')
        return False


def clear_guess_state(Proc, plugin_event) -> bool:
    """清除猜干员会话（群聊共享/私聊按用户）。"""
    scope_key = _get_guess_scope_key(plugin_event)
    if not scope_key:
        return False
    try:
        with guess_lock:
            connection = _open_guess_db()
            try:
                connection.execute('DELETE FROM guess_games WHERE scope_key = ?', (scope_key,))
                connection.commit()
            finally:
                connection.close()
        return True
    except (sqlite3.Error, OSError) as exception_object:
        utils.error_log(Proc or utils.get_runtime_proc(), f'清除猜干员进度失败：{exception_object!r}')
        return False
