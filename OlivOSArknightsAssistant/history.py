"""
抽卡历史记录模块（SQLite）：抽卡记录、统计与 Box 查询。

- 数据文件：plugin/data/<namespace>/history.db
- 按用户键（平台:用户 ID）隔离；每个用户最多保留 config.history_max_rows 条记录（超出删除最早记录）。
- 每用户每次抽卡只追加 1~10 条记录；数据库操作失败只记日志，不影响抽卡主流程。
"""

import os
import sqlite3
import threading
import time

from . import config, gacha, utils

_history_lock = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS draws (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_key TEXT NOT NULL,
    ts INTEGER NOT NULL,
    pool_id TEXT NOT NULL,
    pool_name TEXT NOT NULL,
    char_id TEXT NOT NULL,
    name TEXT NOT NULL,
    rarity INTEGER NOT NULL,
    is_up INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_draws_user_id ON draws(user_key, id);
"""


def get_history_db_path() -> str:
    """抽卡历史数据库文件路径。"""
    return os.path.join(config.plugin_data_dir, config.history_db_file_name)


def _open() -> sqlite3.Connection:
    """打开数据库并确保表结构存在（调用方加锁并负责关闭）。"""
    utils.ensure_folder(config.plugin_data_dir)
    connection = sqlite3.connect(get_history_db_path(), timeout=5)
    connection.executescript(_SCHEMA)
    return connection


def init_db() -> bool:
    """初始化数据库表（插件 init 时调用）；失败返回 False。"""
    try:
        with _history_lock:
            connection = _open()
            connection.close()
        return True
    except sqlite3.Error as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'初始化抽卡历史数据库失败：{exception_object!r}')
        return False


def record_draws(user_key: str, pool: gacha.Pool, operators: list, timestamp: int | None = None) -> bool:
    """记录一次抽卡结果（1 或 10 条），成功返回 True。"""
    if not user_key or not operators:
        return False
    ts = int(time.time() if timestamp is None else timestamp)
    rows = [
        (
            user_key,
            ts,
            pool.pool_id,
            pool.name,
            operator.char_id,
            operator.name,
            operator.rarity,
            1 if operator.is_up else 0,
        )
        for operator in operators
    ]
    try:
        with _history_lock:
            connection = _open()
            try:
                connection.executemany(
                    'INSERT INTO draws (user_key, ts, pool_id, pool_name, char_id, name, rarity, is_up) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                    rows,
                )
                connection.execute(
                    'DELETE FROM draws WHERE user_key = ? AND id NOT IN '
                    '(SELECT id FROM draws WHERE user_key = ? ORDER BY id DESC LIMIT ?)',
                    (user_key, user_key, config.history_max_rows),
                )
                connection.commit()
            finally:
                connection.close()
        return True
    except sqlite3.Error as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'写入抽卡历史失败：{exception_object!r}')
        return False


def get_recent(user_key: str, limit: int = 10) -> list[dict] | None:
    """返回最近 limit 条抽卡记录（新→旧）；失败返回 None。"""
    limit = max(1, min(int(limit), 50))
    try:
        with _history_lock:
            connection = _open()
            try:
                rows = connection.execute(
                    'SELECT ts, pool_id, pool_name, char_id, name, rarity, is_up '
                    'FROM draws WHERE user_key = ? ORDER BY id DESC LIMIT ?',
                    (user_key, limit),
                ).fetchall()
            finally:
                connection.close()
    except sqlite3.Error as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'读取抽卡历史失败：{exception_object!r}')
        return None
    return [
        {
            'ts': row[0],
            'pool_id': row[1],
            'pool_name': row[2],
            'char_id': row[3],
            'name': row[4],
            'rarity': row[5],
            'is_up': bool(row[6]),
        }
        for row in rows
    ]


def get_stats(user_key: str) -> dict | None:
    """返回用户抽卡统计：总抽数、各稀有度数量、UP 数量；失败返回 None。"""
    try:
        with _history_lock:
            connection = _open()
            try:
                total = connection.execute(
                    'SELECT COUNT(*) FROM draws WHERE user_key = ?',
                    (user_key,),
                ).fetchone()[0]
                rarity_rows = connection.execute(
                    'SELECT rarity, COUNT(*) FROM draws WHERE user_key = ? GROUP BY rarity',
                    (user_key,),
                ).fetchall()
                up_count = connection.execute(
                    'SELECT COUNT(*) FROM draws WHERE user_key = ? AND is_up = 1',
                    (user_key,),
                ).fetchone()[0]
            finally:
                connection.close()
    except sqlite3.Error as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'读取抽卡统计失败：{exception_object!r}')
        return None
    return {
        'total': int(total),
        'by_rarity': {int(rarity): int(count) for rarity, count in rarity_rows},
        'up_count': int(up_count),
    }


def get_box(user_key: str) -> list[dict] | None:
    """返回已获得干员（按稀有度从高到低、获得次数从多到少去重）；失败返回 None。"""
    try:
        with _history_lock:
            connection = _open()
            try:
                rows = connection.execute(
                    'SELECT rarity, name, MIN(char_id), COUNT(*) FROM draws WHERE user_key = ? '
                    'GROUP BY rarity, name ORDER BY rarity DESC, COUNT(*) DESC, name ASC',
                    (user_key,),
                ).fetchall()
            finally:
                connection.close()
    except sqlite3.Error as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'读取干员 Box 失败：{exception_object!r}')
        return None
    return [{'rarity': int(row[0]), 'name': row[1], 'char_id': row[2], 'count': int(row[3])} for row in rows]
