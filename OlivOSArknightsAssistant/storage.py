"""
持久化模块：全局配置（plugin/data 下的 JSON）与用户保底状态（Proc.database）。

- 全局配置：plugin/data/<namespace>/global_config.json，所有用户共用。
- 用户保底状态：每个用户一个配置项（平台 + 用户 ID），正好符合 Proc.database 的定位；
  读写由调用方持有的 state_lock 串行化，避免并发抽卡时丢失保底次数。
"""

import copy
import os
import threading
from typing import Any

from . import config, gacha, utils

state_lock = threading.RLock()


def get_data_dir() -> str:
    """插件可写数据目录。"""
    return config.plugin_data_dir


def get_avatar_dir() -> str:
    """干员头像缓存目录。"""
    return os.path.join(config.plugin_data_dir, config.avatar_folder_name)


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


def ensure_data_dir() -> None:
    """初始化数据目录（包含头像与立绘缓存目录）。"""
    try:
        utils.ensure_folder(get_avatar_dir())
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
    for bool_key in ('avatar_enable', 'pool_update_command_enable', 'operator_update_command_enable'):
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


def load_user_state(Proc, plugin_event, pool: gacha.Pool) -> tuple[dict, str | None]:
    """读取用户保底状态，返回 (state, 错误提示或 None)。"""
    platform = utils.get_platform_from_event(plugin_event)
    user_id = utils.get_sender_id_from_event(plugin_event)
    if not user_id:
        return gacha.initial_state(pool), '无法获取发送者 ID，本次按初始保底计算'

    database = getattr(Proc, 'database', None) if Proc is not None else None
    if database is None:
        return gacha.initial_state(pool), '用户配置数据库不可用，本次按初始保底计算'

    try:
        raw = database.get_user_config(
            config.plugin_name,
            config.user_state_config_key,
            platform,
            user_id,
            default_value=None,
            pkl=True,
        )
    except Exception as exception_object:
        error_text = f'读取保底状态失败：{exception_object!r}'
        utils.error_log(Proc, error_text)
        return gacha.initial_state(pool), error_text

    return gacha.normalize_state(raw, pool), None


def save_user_state(Proc, plugin_event, state: dict) -> bool:
    """保存用户保底状态，返回是否写入成功。"""
    platform = utils.get_platform_from_event(plugin_event)
    user_id = utils.get_sender_id_from_event(plugin_event)
    if not user_id:
        return False

    database = getattr(Proc, 'database', None) if Proc is not None else None
    if database is None:
        return False

    try:
        database.set_user_config(
            config.plugin_name,
            config.user_state_config_key,
            state,
            platform,
            user_id,
            pkl=True,
        )
        return True
    except Exception as exception_object:
        utils.error_log(Proc, f'保存保底状态失败：{exception_object!r}')
        return False


def load_guess_state(Proc, plugin_event) -> tuple[dict | None, str | None]:
    """读取用户进行中的猜干员会话，返回 (state, 错误提示或 None)。"""
    platform = utils.get_platform_from_event(plugin_event)
    user_id = utils.get_sender_id_from_event(plugin_event)
    if not user_id:
        return None, '无法获取发送者 ID'
    database = getattr(Proc, 'database', None) if Proc is not None else None
    if database is None:
        return None, '用户配置数据库不可用'
    try:
        raw = database.get_user_config(
            config.plugin_name,
            config.guess_state_config_key,
            platform,
            user_id,
            default_value=None,
            pkl=True,
        )
    except Exception as exception_object:
        error_text = f'读取猜干员进度失败：{exception_object!r}'
        utils.error_log(Proc, error_text)
        return None, error_text
    return (raw if isinstance(raw, dict) else None), None


def save_guess_state(Proc, plugin_event, state: dict) -> bool:
    """保存猜干员会话，返回是否写入成功。"""
    platform = utils.get_platform_from_event(plugin_event)
    user_id = utils.get_sender_id_from_event(plugin_event)
    if not user_id:
        return False
    database = getattr(Proc, 'database', None) if Proc is not None else None
    if database is None:
        return False
    try:
        database.set_user_config(
            config.plugin_name,
            config.guess_state_config_key,
            state,
            platform,
            user_id,
            pkl=True,
        )
        return True
    except Exception as exception_object:
        utils.error_log(Proc, f'保存猜干员进度失败：{exception_object!r}')
        return False


def clear_guess_state(Proc, plugin_event) -> bool:
    """清除猜干员会话。"""
    platform = utils.get_platform_from_event(plugin_event)
    user_id = utils.get_sender_id_from_event(plugin_event)
    if not user_id:
        return False
    database = getattr(Proc, 'database', None) if Proc is not None else None
    if database is None:
        return False
    try:
        database.set_user_config(
            config.plugin_name,
            config.guess_state_config_key,
            None,
            platform,
            user_id,
            pkl=True,
        )
        return True
    except Exception as exception_object:
        utils.error_log(Proc, f'清除猜干员进度失败：{exception_object!r}')
        return False
