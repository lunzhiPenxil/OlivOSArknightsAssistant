"""定时提醒存储与主动发送（理智提醒 / 每日签到提醒）。

提醒数据保存在 plugin/data/<namespace>/reminders.db（SQLite）。
定时任务由 main.Event 的 scheduleAPI.interval 每分钟触发 process_due，
通过 fake_sdk_event 构造无事件上下文并主动发送到创建提醒的会话。
"""

import os
import sqlite3
import threading
import time

from . import config, storage, utils

_lock = threading.RLock()
_process_lock = threading.RLock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_key TEXT NOT NULL,
    bot_hash TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT '',
    sdk TEXT NOT NULL DEFAULT '',
    send_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    host_id TEXT,
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    due_ts INTEGER NOT NULL,
    repeat_mode TEXT NOT NULL DEFAULT 'once',
    fired INTEGER NOT NULL DEFAULT 0,
    created_ts INTEGER NOT NULL
)
"""


def _connect() -> sqlite3.Connection | None:
    try:
        path = storage.get_reminder_db_path()
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        connection = sqlite3.connect(path, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection
    except (sqlite3.Error, OSError) as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'打开提醒数据库失败：{exception_object!r}')
        return None


def init_db() -> bool:
    """初始化提醒数据库表。"""
    connection = _connect()
    if connection is None:
        return False
    try:
        with _lock:
            connection.execute(_SCHEMA)
            connection.execute('CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders(fired, due_ts)')
            connection.commit()
        return True
    except sqlite3.Error as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'初始化提醒数据库失败：{exception_object!r}')
        return False
    finally:
        connection.close()


def _insert_reminder(
    connection: sqlite3.Connection,
    context: dict,
    kind: str,
    message: str,
    due_ts: int,
    repeat_mode: str,
    now: int,
) -> int:
    cursor = connection.execute(
        'INSERT INTO reminders '
        '(user_key, bot_hash, platform, sdk, send_type, target_id, host_id, kind, message, due_ts, '
        'repeat_mode, fired, created_ts) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)',
        (
            str(context.get('user_key') or ''),
            str(context.get('bot_hash') or ''),
            str(context.get('platform') or ''),
            str(context.get('sdk') or ''),
            str(context.get('send_type') or ''),
            str(context.get('target_id') or ''),
            None if context.get('host_id') in (None, '') else str(context.get('host_id')),
            kind,
            message,
            int(due_ts),
            repeat_mode,
            int(now),
        ),
    )
    return int(cursor.lastrowid)


def _valid_context(context: dict) -> bool:
    for key in ('user_key', 'bot_hash', 'send_type', 'target_id'):
        if not context.get(key):
            return False
    return True


def add_reminder(
    context: dict,
    kind: str,
    message: str,
    due_ts: int,
    repeat_mode: str = 'once',
    now: int | None = None,
) -> int | None:
    """新增一条提醒，返回提醒 ID；失败返回 None。"""
    if not _valid_context(context):
        return None
    now = int(time.time()) if now is None else int(now)
    connection = _connect()
    if connection is None:
        return None
    try:
        with _lock:
            reminder_id = _insert_reminder(connection, context, kind, message, due_ts, repeat_mode, now)
            connection.commit()
        return reminder_id
    except sqlite3.Error as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'保存提醒失败：{exception_object!r}')
        return None
    finally:
        connection.close()


def upsert_daily_reminder(
    context: dict,
    kind: str,
    message: str,
    due_ts: int,
    now: int | None = None,
) -> int | None:
    """新增或更新同一会话的每日提醒（按 user_key + send_type + target_id + kind 合并）。"""
    if not _valid_context(context):
        return None
    now = int(time.time()) if now is None else int(now)
    connection = _connect()
    if connection is None:
        return None
    try:
        with _lock:
            row = connection.execute(
                'SELECT id FROM reminders WHERE user_key = ? AND send_type = ? AND target_id = ? '
                "AND kind = ? AND repeat_mode = 'daily' AND fired = 0 ORDER BY id LIMIT 1",
                (
                    str(context['user_key']),
                    str(context['send_type']),
                    str(context['target_id']),
                    kind,
                ),
            ).fetchone()
            if row is not None:
                reminder_id = int(row['id'])
                connection.execute(
                    'UPDATE reminders SET bot_hash = ?, platform = ?, sdk = ?, host_id = ?, message = ?, due_ts = ? '
                    'WHERE id = ?',
                    (
                        str(context['bot_hash']),
                        str(context.get('platform') or ''),
                        str(context.get('sdk') or ''),
                        None if context.get('host_id') in (None, '') else str(context.get('host_id')),
                        message,
                        int(due_ts),
                        reminder_id,
                    ),
                )
            else:
                reminder_id = _insert_reminder(connection, context, kind, message, due_ts, 'daily', now)
            connection.commit()
        return reminder_id
    except sqlite3.Error as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'保存每日提醒失败：{exception_object!r}')
        return None
    finally:
        connection.close()


def list_reminders(send_type: str, target_id: str | int) -> list[dict] | None:
    """列出某会话中未触发的提醒（按触发时间排序）。"""
    connection = _connect()
    if connection is None:
        return None
    try:
        with _lock:
            rows = connection.execute(
                'SELECT * FROM reminders WHERE fired = 0 AND send_type = ? AND target_id = ? ORDER BY due_ts, id',
                (send_type, str(target_id)),
            ).fetchall()
        return [dict(row) for row in rows]
    except sqlite3.Error as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'读取提醒列表失败：{exception_object!r}')
        return None
    finally:
        connection.close()


def cancel_reminder(send_type: str, target_id: str | int, reminder_id: int) -> bool:
    """取消某会话中的指定提醒，返回是否找到并删除。"""
    connection = _connect()
    if connection is None:
        return False
    try:
        with _lock:
            cursor = connection.execute(
                'DELETE FROM reminders WHERE id = ? AND send_type = ? AND target_id = ? AND fired = 0',
                (int(reminder_id), send_type, str(target_id)),
            )
            connection.commit()
            return cursor.rowcount > 0
    except (sqlite3.Error, ValueError) as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'取消提醒失败：{exception_object!r}')
        return False
    finally:
        connection.close()


def cancel_all(send_type: str, target_id: str | int) -> int:
    """取消某会话中的所有未触发提醒，返回删除数量；失败返回 -1。"""
    connection = _connect()
    if connection is None:
        return -1
    try:
        with _lock:
            cursor = connection.execute(
                'DELETE FROM reminders WHERE send_type = ? AND target_id = ? AND fired = 0',
                (send_type, str(target_id)),
            )
            connection.commit()
            return int(cursor.rowcount)
    except sqlite3.Error as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'清空提醒失败：{exception_object!r}')
        return -1
    finally:
        connection.close()


def get_due_reminders(now: int | None = None) -> list[dict] | None:
    """获取到期待发送的提醒。"""
    now = int(time.time()) if now is None else int(now)
    connection = _connect()
    if connection is None:
        return None
    try:
        with _lock:
            rows = connection.execute(
                'SELECT * FROM reminders WHERE fired = 0 AND due_ts <= ? ORDER BY due_ts, id',
                (int(now),),
            ).fetchall()
        return [dict(row) for row in rows]
    except sqlite3.Error as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'读取到期提醒失败：{exception_object!r}')
        return None
    finally:
        connection.close()


def _mark_sent(reminder: dict, now: int) -> bool:
    """发送成功后更新提醒状态：单次标记已触发，每日提醒顺延到下一次。"""
    connection = _connect()
    if connection is None:
        return False
    try:
        with _lock:
            if reminder.get('repeat_mode') == 'daily':
                next_due = int(reminder['due_ts']) + 86400
                while next_due <= now:
                    next_due += 86400
                connection.execute('UPDATE reminders SET due_ts = ? WHERE id = ?', (next_due, reminder['id']))
            else:
                connection.execute('UPDATE reminders SET fired = 1 WHERE id = ?', (reminder['id'],))
            connection.commit()
        return True
    except sqlite3.Error as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'更新提醒状态失败：{exception_object!r}')
        return False
    finally:
        connection.close()


def _import_olivos():
    import OlivOS

    return OlivOS


def _coerce_target(value):
    text = str(value)
    if text.lstrip('-').isdigit():
        return int(text)
    return value


def send_active_message(Proc, reminder: dict) -> bool:
    """使用 fake_sdk_event 主动发送提醒消息到原会话。"""
    proc_data = getattr(Proc, 'Proc_data', None)
    bot_info_dict = proc_data.get('bot_info_dict') if isinstance(proc_data, dict) else None
    bot_hash = reminder.get('bot_hash')
    bot_info = bot_info_dict.get(bot_hash) if isinstance(bot_info_dict, dict) else None
    if bot_info is None:
        utils.error_log(Proc, f'主动发送失败：找不到机器人账号 {bot_hash}')
        return False
    try:
        olivos = _import_olivos()
        sdk_event = olivos.contentAPI.fake_sdk_event(
            bot_info,
            fakename=config.plugin_name,
            plugin_namespace=config.plugin_name,
            message_mode_tx='olivos_string',
        )
        event = olivos.API.Event(sdk_event, Proc.log)
        kwargs = {}
        if reminder.get('host_id') not in (None, ''):
            kwargs['host_id'] = _coerce_target(reminder['host_id'])
        result = event.send(
            reminder['send_type'],
            _coerce_target(reminder['target_id']),
            reminder['message'],
            **kwargs,
        )
    except Exception as exception_object:
        utils.error_log(Proc, f'主动发送提醒异常：{exception_object!r}')
        return False
    if result is False:
        return False
    if isinstance(result, dict) and result.get('active') is False:
        detail = result.get('data')
        utils.error_log(Proc, f'主动发送提醒失败：{detail!r}')
        return False
    return True


def process_due(Proc, now: int | None = None, sender=None) -> int:
    """发送所有到期提醒，返回成功发送数量。"""
    now = int(time.time()) if now is None else int(now)
    sender = send_active_message if sender is None else sender
    with _process_lock:
        due_reminders = get_due_reminders(now)
        if not due_reminders:
            return 0
        sent_count = 0
        for reminder in due_reminders:
            try:
                ok = bool(sender(Proc, reminder))
            except Exception as exception_object:
                utils.error_log(Proc, f'发送提醒异常：{exception_object!r}')
                ok = False
            if not ok:
                utils.error_log(Proc, f'发送提醒失败：id={reminder.get("id")} kind={reminder.get("kind")}')
                continue
            if _mark_sent(reminder, now):
                sent_count += 1
            else:
                utils.error_log(Proc, f'标记提醒状态失败：id={reminder.get("id")}')
        return sent_count
