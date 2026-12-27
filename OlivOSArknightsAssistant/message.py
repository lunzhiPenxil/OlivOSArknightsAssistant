"""
消息处理模块：解析 /方舟 指令、执行抽卡并把结果以图片或纯文字回复。

指令：
- /方舟 单抽 [图片|文字]
- /方舟 十连 [图片|文字]
- /方舟 卡池                    查看可用卡池列表
- /方舟 卡池 <编号|名称>        切换当前抽卡卡池
- /方舟 卡池更新                从公开数据源在线更新卡池
- /方舟 记录 [条数] [图片|文字] 查看最近抽卡记录
- /方舟 统计 [图片|文字]         查看寻访统计
- /方舟 box [图片|文字]          查看已获得的干员
- /方舟 干员 <名称> [图片|文字]  查询干员档案（属性/天赋/技能）
- /方舟 材料 <名称> [图片|文字]  查询干员培养材料（精英化/技能/专精）
- /方舟 干员更新                从公开数据源在线更新干员数据
- /方舟 公招 <标签...> [图片|文字] 公开招募标签组合计算
- /方舟 理智 <当前理智> [上限]  计算理智回满时间
- /方舟 合成玉 [天数]           估算可获得合成玉
- /方舟 理智提醒 <当前理智> [上限]  理智回满时主动提醒
- /方舟 签到提醒 [HH:MM]        设置每日签到提醒
- /方舟 提醒列表                查看当前会话的提醒
- /方舟 取消提醒 <编号|全部>    取消提醒
- /方舟 猜干员 [开始|答案|提示|放弃] 猜干员小游戏
- /方舟 状态
- /方舟 帮助

输出模式默认值来自 plugin/data/<namespace>/global_config.json 的
default_output_mode 字段，统一控制所有图片/文字指令；支持模式参数的指令可用
末尾的 图片/文字 临时覆盖（猜干员遵循默认输出模式）。
"""

import os
import threading
import time
from datetime import datetime, timedelta

from . import (
    calc,
    card_image,
    config,
    gacha,
    guess,
    guess_table,
    history,
    image,
    operators,
    operators_update,
    platform_adapter,
    pools_update,
    reminders,
    storage,
    utils,
)

_pool_update_lock = threading.Lock()
_operator_update_lock = threading.Lock()


def _quick_buttons(plugin_event, buttons=None):
    """KOOK / QQ 官方机器人返回快捷按钮；其他平台返回 None（保持纯文本/图片）。"""
    if platform_adapter.is_interactive_platform(plugin_event):
        return buttons if buttons is not None else platform_adapter.QUICK_GENERAL_BUTTONS
    return None


def _extract_output_mode_argument(tokens: list[str]) -> tuple[list[str], str | None]:
    """从参数 token 中提取 图片/文字 覆盖标记，其余参数保持原顺序。"""
    remaining: list[str] = []
    mode_argument = None
    for token in tokens:
        normalized = utils.safe_str(token).strip().casefold()
        if normalized in config.output_mode_text_alias or normalized in config.output_mode_image_alias:
            mode_argument = token
        else:
            remaining.append(token)
    return remaining, mode_argument


def _command_output_mode(mode_argument: str | None, global_config: dict) -> str:
    """确定指令输出模式：参数标记优先，未传时使用全局默认输出模式。"""
    if mode_argument:
        resolved = resolve_output_mode(mode_argument, global_config)
        if resolved is not None:
            return resolved
    return global_config.get('default_output_mode', config.output_mode_image)


def _is_image_output(global_config: dict | None = None) -> bool:
    config_data = global_config if global_config is not None else storage.load_global_config()
    return config_data.get('default_output_mode', config.output_mode_image) != config.output_mode_text


def _render_card_image(Proc, label: str, renderer):
    """生成单张卡片图片；失败只记日志并返回 None，由调用方回退纯文本。"""
    try:
        return renderer()
    except Exception as exception_object:
        utils.error_log(Proc, f'{label}图片生成失败：{exception_object!r}')
        return None


def _guess_table_image(operator: dict, normalized: dict, Proc):
    """按历史猜测生成对比表格 PNG；无猜测记录或生成失败返回 None。"""
    guessed_ids = normalized.get('guessed_ids') or []
    guessed_operators = []
    seen = set()
    for char_id in guessed_ids:
        if char_id in seen:
            continue
        item = operators.get_operator(char_id)
        if item is not None:
            guessed_operators.append(item)
            seen.add(char_id)
    if not guessed_operators:
        return None
    try:
        return guess_table.render_guess_table(
            operator,
            guessed_operators,
            avatar_icon_dir=storage.get_avatar_icon_dir(),
        )
    except Exception as exception_object:
        utils.error_log(Proc, f'猜干员对比表生成失败：{exception_object!r}')
        return None


def handle_init(plugin_event, Proc) -> None:
    """插件 init：准备可写数据目录、配置与数据库，载入本地缓存，并异步启动卡池/干员数据更新检查。"""
    utils.set_runtime_proc(Proc)
    storage.ensure_data_dir()
    storage.ensure_global_config()
    history.init_db()
    reminders.init_db()
    storage.init_gacha_db()
    storage.init_guess_db()
    _load_user_pools(Proc)
    _load_user_operators(Proc)
    utils.info_log(Proc, '明日方舟助手 init 完成')
    start_background_updates(Proc)


def handle_init_after(plugin_event, Proc) -> None:
    """插件 init_after：初始化完成确认。"""
    utils.debug_log(Proc, '明日方舟助手 init_after 已执行')


def handle_private_message(plugin_event, Proc) -> None:
    """私聊消息入口。"""
    handle_message(plugin_event, Proc)


def handle_group_message(plugin_event, Proc) -> None:
    """群聊消息入口。"""
    handle_message(plugin_event, Proc)


def handle_save(plugin_event, Proc) -> None:
    """用户保底状态已实时写入 gacha.db，保存事件无需额外落盘。"""
    utils.debug_log(Proc, '明日方舟助手 save 事件完成')


def _load_user_pools(Proc) -> None:
    """若用户目录存在在线更新过的卡池数据文件，则用它替换内置卡池。"""
    user_pools_path = storage.get_user_pools_path()
    if not os.path.isfile(user_pools_path):
        return
    payload = utils.read_json_file(user_pools_path, None, kind='卡池数据')
    if payload is None:
        return
    try:
        gacha.apply_pool_payload(payload)
    except (ValueError, KeyError, TypeError) as exception_object:
        utils.error_log(Proc, f'读取用户卡池数据失败，继续使用内置卡池：{exception_object!r}')
        return
    utils.info_log(Proc, f'已载入用户卡池数据（{len(gacha.list_pools())} 个卡池）')


def _load_user_operators(Proc) -> None:
    """init 时载入内置干员数据，并在用户目录存在更新的 operators.json 时覆盖。"""
    builtin_ok = True
    try:
        operators.load_builtin_operators()
    except operators.OperatorDataUnavailable:
        builtin_ok = False
        utils.info_log(Proc, '未找到内置干员数据，等待在线同步或在 WebUI 缓存页刷新干员数据')
    except Exception as exception_object:
        builtin_ok = False
        utils.error_log(Proc, f'载入内置干员数据失败：{exception_object!r}')
    builtin_generated_at = 0
    if builtin_ok:
        try:
            builtin_generated_at = operators.operator_data_generated_at()
        except Exception:
            builtin_generated_at = 0
    user_operators_path = storage.get_user_operators_path()
    if not os.path.isfile(user_operators_path):
        return
    payload = utils.read_json_file(user_operators_path, None, kind='干员数据')
    if not isinstance(payload, dict):
        utils.error_log(Proc, '用户干员数据损坏，继续使用内置干员数据')
        return
    try:
        generated_at = int(payload.get('generated_at') or 0)
    except (TypeError, ValueError):
        generated_at = 0
    if builtin_ok and generated_at <= builtin_generated_at:
        utils.info_log(Proc, '内置干员数据不早于用户数据，使用内置干员数据')
        return
    try:
        entries = operators.apply_operator_payload(payload)
    except ValueError as exception_object:
        utils.error_log(Proc, f'用户干员数据无效，继续使用内置干员数据：{exception_object!r}')
        return
    utils.info_log(Proc, f'已载入用户干员数据（{len(entries)} 名干员，生成时间戳 {generated_at}）')


def _run_update_task(Proc, task_name: str, target) -> None:
    """后台更新线程入口：捕获异常，避免线程静默退出。"""
    try:
        target()
    except Exception as exception_object:
        utils.error_log(Proc, f'后台更新任务 {task_name} 异常：{exception_object!r}')


def start_background_updates(Proc) -> list:
    """在初始化时异步启动卡池与干员数据检查，不阻塞启动流程；返回启动的线程列表。"""
    tasks = (
        ('pool_auto_update', lambda: check_and_update_pools(Proc)),
        ('operator_auto_update', lambda: check_and_update_operators(Proc)),
    )
    threads = []
    for task_name, target in tasks:
        thread = threading.Thread(
            target=_run_update_task,
            args=(Proc, task_name, target),
            name=f'{config.plugin_name}-{task_name}',
            daemon=True,
        )
        thread.start()
        threads.append(thread)
    return threads


def get_state_pool(state: dict) -> gacha.Pool:
    """取用户当前选择的卡池；找不到（如卡池已下线）时回退到默认卡池。"""
    pool = gacha.get_pool(state.get('selected_pool_id'))
    return pool if pool is not None else gacha.default_pool()


def resolve_output_mode(argument: str, global_config: dict):
    """解析输出模式参数；未传参数时取全局配置，无效参数返回 None。"""
    normalized = utils.safe_str(argument).strip().casefold()
    if not normalized:
        return global_config.get('default_output_mode', config.output_mode_image)
    if normalized in config.output_mode_text_alias:
        return config.output_mode_text
    if normalized in config.output_mode_image_alias:
        return config.output_mode_image
    return None


def build_text_result(pool: gacha.Pool, results: list, state: dict) -> str:
    """把抽卡结果汇总成纯文字消息。"""
    count = len(results)
    draw_name = '十连' if count > 1 else '单抽'
    lines = [f'【寻访结果 · {pool.name} · {draw_name}】']
    for rarity in (6, 5, 4, 3):
        rarity_operators = [operator for operator in results if operator.rarity == rarity]
        if not rarity_operators:
            continue
        counter: dict = {}
        for operator in rarity_operators:
            counter[operator.name] = counter.get(operator.name, 0) + 1
        detail = '、'.join(f'{name} ×{number}' if number > 1 else name for name, number in counter.items())
        lines.append(f'{"★" * rarity} {detail}')
    group = gacha.get_pity_group(state, pool)
    lines.append(f'连续未出6★：{group["pity_6"]} 抽 · 下次6★概率：{gacha.six_star_rate(group["pity_6"]):.0%}')
    return '\n'.join(lines)


def build_help_text(pool: gacha.Pool, global_config: dict | None = None) -> str:
    """帮助文本，包含指令说明与当前选中卡池信息（更新指令仅在 WebUI 开关启用时显示）。"""
    config_data = global_config or {}
    lines = [
        '【方舟助手 · 帮助】',
        '/方舟 单抽 [图片|文字] — 在当前卡池单抽 1 次',
        '/方舟 十连 [图片|文字] — 在当前卡池十连 10 次',
        '/方舟 卡池 — 查看可用卡池列表',
        '/方舟 卡池 <编号|名称> — 切换当前抽卡卡池',
    ]
    if config_data.get('pool_update_command_enable', False):
        lines.append('/方舟 卡池更新 — 从 PRTS 在线更新卡池数据')
    lines.extend([
        '/方舟 记录 [条数] [图片|文字] — 查看最近抽卡记录',
        '/方舟 统计 [图片|文字] — 查看寻访统计',
        '/方舟 box [图片|文字] — 查看已获得的干员',
        '/方舟 干员 <名称> [图片|文字] — 查询干员档案（属性/天赋/技能）',
        '/方舟 材料 <名称> [图片|文字] — 查询干员培养材料（精英化/技能/专精）',
    ])
    if config_data.get('operator_update_command_enable', False):
        lines.append('/方舟 干员更新 — 从公开数据源在线更新干员数据')
    lines.extend([
        '/方舟 公招 <标签...> [图片|文字] — 公开招募标签组合计算',
        '/方舟 理智 <当前理智> [上限] — 计算理智回满时间',
        '/方舟 合成玉 [天数] — 估算可获得合成玉',
        '/方舟 理智提醒 <当前理智> [上限] — 理智回满时主动提醒',
        '/方舟 签到提醒 [HH:MM] — 设置每日签到提醒（默认 09:00）',
        '/方舟 提醒列表 / 取消提醒 <编号|全部> — 管理提醒',
        '/方舟 猜干员 [开始|答案|提示|放弃] — 猜干员小游戏',
        '/方舟 状态 — 查看当前卡池与保底进度',
        '/方舟 帮助 — 显示本帮助',
        '默认输出模式（图片/文字）可在 WebUI 设置中切换，指令后的图片/文字可临时覆盖',
        f'当前卡池：{pool.name}（{gacha.rule_type_label(pool.rule_type)}）',
    ])
    up_lines = gacha.format_up_summary(pool)
    lines.extend(up_lines if up_lines else ['当前卡池无 UP 干员'])
    return '\n'.join(lines)


def build_status_text(state: dict, global_config: dict) -> str:
    """状态文本：当前卡池、默认输出模式与保底进度。"""
    pool = get_state_pool(state)
    group = gacha.get_pity_group(state, pool)
    mode_text = '图片模式' if global_config.get('default_output_mode') == config.output_mode_image else '文字模式'
    guard_remaining = group.get('guarantee_5_remaining', 0)
    guard_text = f'剩余 {guard_remaining} 抽内必得 5★+' if guard_remaining > 0 else '已用完'
    pity_6 = group['pity_6']
    return '\n'.join([
        '【方舟助手 · 状态】',
        f'当前卡池：{pool.name}（{gacha.rule_type_label(pool.rule_type)}）',
        f'默认输出：{mode_text}',
        f'连续未出6★：{pity_6} 抽 · 下次6★概率：{gacha.six_star_rate(pity_6):.0%}',
        f'新寻访特惠：{guard_text}',
        f'累计寻访：{state["total_draws"]} 抽',
    ])


def handle_help(plugin_event, Proc) -> None:
    """回复帮助文本。"""
    global_config = storage.load_global_config()
    with storage.state_lock:
        state, _load_error = storage.load_user_state(Proc, plugin_event, gacha.default_pool())
    utils.reply_message(
        plugin_event,
        build_help_text(get_state_pool(state), global_config),
        buttons=_quick_buttons(plugin_event),
    )


def handle_status(plugin_event, Proc) -> None:
    """回复当前卡池与保底状态。"""
    global_config = storage.load_global_config()
    with storage.state_lock:
        state, load_error = storage.load_user_state(Proc, plugin_event, gacha.default_pool())
    text = build_status_text(state, global_config)
    if load_error:
        text += f'\n（提示：{load_error}）'
    utils.reply_message(plugin_event, text, buttons=_quick_buttons(plugin_event))


def handle_draw(plugin_event, Proc, count: int, argument: str) -> None:
    """执行一次单抽或十连并回复结果。"""
    draw_name = '十连' if count > 1 else '单抽'
    global_config = storage.load_global_config()
    output_mode = resolve_output_mode(argument, global_config)
    if output_mode is None:
        utils.reply_message(
            plugin_event,
            f'未知的输出模式参数：{utils.safe_str(argument).strip()}\n用法：/方舟 {draw_name} [图片|文字]',
        )
        return

    with storage.state_lock:
        state, load_error = storage.load_user_state(Proc, plugin_event, gacha.default_pool())
        pool = get_state_pool(state)
        if state.get('selected_pool_id') != pool.pool_id:
            state['selected_pool_id'] = pool.pool_id
        results = gacha.draw(pool, state, count)
        saved = storage.save_user_state(Proc, plugin_event, state)

    group = gacha.get_pity_group(state, pool)
    history_key = utils.get_user_key(plugin_event)
    recorded = True
    if history_key:
        recorded = history.record_draws(history_key, pool, results)

    notice_lines = []
    if load_error:
        notice_lines.append(f'（提示：{load_error}）')
    if not saved:
        notice_lines.append('（提示：保底状态保存失败，本次抽卡进度可能未记录）')
    if history_key and not recorded:
        notice_lines.append('（提示：抽卡记录写入失败，本次结果未计入统计）')

    buttons = _quick_buttons(plugin_event, platform_adapter.QUICK_DRAW_BUTTONS)
    if output_mode == config.output_mode_text:
        text = build_text_result(pool, results, state)
        utils.reply_message(plugin_event, '\n'.join([text] + notice_lines), buttons=buttons)
        return

    try:
        image_bytes = image.render_result(
            pool,
            results,
            state,
            avatar_dir=storage.get_avatar_dir(),
            art_dir=storage.get_art_dir(),
        )
        summary = (
            f'{pool.name} · 连续未出6★：{group["pity_6"]} 抽（下次6★概率 {gacha.six_star_rate(group["pity_6"]):.0%}）'
        )
        reply_text = summary
        if notice_lines:
            reply_text += '\n' + '\n'.join(notice_lines)
        # 图片 base64 很长，关闭回复日志记录，避免整段图片数据写入日志拖慢回复
        utils.reply_message(plugin_event, reply_text, flag_log=False, image_bytes=image_bytes, buttons=buttons)
    except Exception as exception_object:
        utils.error_log(Proc, f'抽卡结果图片生成失败：{exception_object!r}')
        text = build_text_result(pool, results, state)
        lines = [text, '（图片生成失败，已回退文字模式）'] + notice_lines
        utils.reply_message(plugin_event, '\n'.join(lines))


def _pool_up_lines(pool: gacha.Pool) -> list[str]:
    up_lines = gacha.format_up_summary(pool)
    return up_lines if up_lines else ['常驻干员池（无 UP）']


def pool_status_text(pool: gacha.Pool, now: float | None = None) -> str:
    """返回卡池开放状态描述（进行中 / 未开始 / 已结束）；没有时间数据时返回空串。"""
    if not pool.open_time or not pool.end_time:
        return ''
    now = time.time() if now is None else now
    if now < pool.open_time:
        start_text = time.strftime('%m-%d %H:%M', time.localtime(pool.open_time))
        return f'未开始 · {start_text} 开放'
    if now > pool.end_time:
        end_text = time.strftime('%m-%d %H:%M', time.localtime(pool.end_time))
        return f'已结束 · {end_text}'
    end_text = time.strftime('%m-%d %H:%M', time.localtime(pool.end_time))
    return f'进行中 · 至 {end_text}'


def handle_pool_list(plugin_event, Proc) -> None:
    """回复可用卡池列表（标注当前选中的卡池与开放状态）。"""
    with storage.state_lock:
        state, _load_error = storage.load_user_state(Proc, plugin_event, gacha.default_pool())
    current = get_state_pool(state)
    pools = gacha.list_pools()
    lines = [f'【卡池列表】当前：{current.name}']
    for index, pool in enumerate(pools, start=1):
        marker = ' ← 当前' if pool.pool_id == current.pool_id else ''
        status_text = pool_status_text(pool)
        status_suffix = f' · {status_text}' if status_text else ''
        lines.append(f'{index}. {pool.name}（{gacha.rule_type_label(pool.rule_type)}）{status_suffix}{marker}')
        for up_line in _pool_up_lines(pool):
            lines.append(f'   {up_line}')
    lines.append('发送 /方舟 卡池 <编号|名称> 切换卡池')
    utils.reply_message(plugin_event, '\n'.join(lines), buttons=_quick_buttons(plugin_event))


def handle_pool_switch(plugin_event, Proc, argument: str) -> None:
    """切换用户当前抽卡卡池（按列表编号、pool_id 或名称匹配）。"""
    arg = utils.safe_str(argument).strip()
    if not arg:
        utils.reply_message(plugin_event, '用法：/方舟 卡池 <编号|名称>\n发送 /方舟 卡池 查看可用卡池列表')
        return
    if arg in ('更新', 'update'):
        handle_pool_update(plugin_event, Proc)
        return

    pools = gacha.list_pools()
    target = None
    if arg.isdigit():
        index = int(arg) - 1
        if 0 <= index < len(pools):
            target = pools[index]
    else:
        folded = arg.casefold()
        exact = [pool for pool in pools if pool.pool_id.casefold() == folded or pool.name.casefold() == folded]
        if exact:
            target = exact[0]
        else:
            matches = [pool for pool in pools if folded in pool.pool_id.casefold() or folded in pool.name.casefold()]
            if len(matches) == 1:
                target = matches[0]
            elif len(matches) > 1:
                names = '、'.join(f'{index + 1}.{pool.name}' for index, pool in enumerate(pools) if pool in matches)
                utils.reply_message(plugin_event, f'匹配到多个卡池：{names}\n请使用编号或完整名称切换')
                return

    if target is None:
        utils.reply_message(
            plugin_event,
            f'没有找到卡池：{arg}\n发送 /方舟 卡池 查看可用卡池列表',
        )
        return

    with storage.state_lock:
        state, load_error = storage.load_user_state(Proc, plugin_event, gacha.default_pool())
        state['selected_pool_id'] = target.pool_id
        saved = storage.save_user_state(Proc, plugin_event, state)

    lines = [f'已切换到卡池：{target.name}（{gacha.rule_type_label(target.rule_type)}）']
    lines.extend(_pool_up_lines(target))
    if load_error:
        lines.append(f'（提示：{load_error}）')
    if not saved:
        lines.append('（提示：卡池选择保存失败，本次切换仅本次运行有效）')
    utils.reply_message(plugin_event, '\n'.join(lines), buttons=_quick_buttons(plugin_event))


def refresh_pools(Proc) -> tuple[list, bool]:
    """抓取当前开放卡池并替换内存卡池、写入用户数据目录；返回 (pools, 文件是否写入成功)。"""
    pool_dicts = pools_update.fetch_active_pools()
    pools = gacha.replace_pools(pool_dicts)
    payload = {
        'version': 1,
        'generated_at': int(time.time()),
        'pools': pool_dicts,
    }
    saved = utils.save_json_file(storage.get_user_pools_path(), payload, kind='卡池数据')
    return pools, saved


def refresh_pools_locked(Proc) -> tuple[list, bool]:
    """带互斥锁的卡池刷新，供 WebUI 后台刷新等外部入口使用。"""
    with _pool_update_lock:
        return refresh_pools(Proc)


def has_active_pool(now: float | None = None) -> bool:
    """当前卡池列表中是否有正处于开放期内的卡池。"""
    now = time.time() if now is None else now
    return any(pool.open_time <= now <= pool.end_time for pool in gacha.list_pools())


def check_and_update_pools(Proc, force: bool = False) -> None:
    """定时任务入口：force 或当前卡池已全部过期时，自动在线更新卡池数据（失败保留旧数据）。"""
    with _pool_update_lock:
        if not force and has_active_pool():
            utils.debug_log(Proc, '当前卡池数据仍在开放期内，跳过自动更新')
            return
        try:
            pools, saved = refresh_pools(Proc)
        except Exception as exception_object:
            utils.error_log(Proc, f'自动更新卡池失败：{exception_object!r}')
            return
        note = '' if saved else '（写入文件失败，仅本次运行有效）'
        utils.info_log(Proc, f'自动更新卡池完成：{len(pools)} 个开放卡池{note}')


def refresh_operators(Proc) -> tuple[dict, bool]:
    """抓取最新干员数据、热替换内存数据并写入用户目录；返回 (operators, 文件是否写入成功)。"""
    payload = operators_update.fetch_operator_payload()
    entries = operators.apply_operator_payload(payload)
    saved = utils.save_json_file(storage.get_user_operators_path(), payload, kind='干员数据')
    return entries, saved


def refresh_operators_locked(Proc) -> tuple[dict, bool]:
    """带互斥锁的干员数据刷新，供 WebUI 后台刷新等外部入口使用。"""
    with _operator_update_lock:
        return refresh_operators(Proc)


def check_and_update_operators(Proc, force: bool = False) -> None:
    """定时任务入口：干员数据过期（默认 7 天）或 force 时联网重建（失败保留旧数据）。"""
    with _operator_update_lock:
        if not force:
            try:
                generated_at = operators.operator_data_generated_at()
            except Exception as exception_object:
                utils.error_log(Proc, f'读取干员数据元信息失败：{exception_object!r}')
                generated_at = 0
            try:
                data_version = operators.operator_data_version()
            except Exception as exception_object:
                utils.error_log(Proc, f'读取干员数据版本失败：{exception_object!r}')
                data_version = 0
            interval_seconds = max(1, int(config.operators_auto_update_days)) * 86400
            age = time.time() - generated_at
            if (
                generated_at > 0
                and 0 <= age < interval_seconds
                and data_version >= config.operators_payload_version
            ):
                utils.debug_log(Proc, '干员数据仍在有效期内，跳过自动更新')
                return
        try:
            entries, saved = refresh_operators(Proc)
        except Exception as exception_object:
            utils.error_log(Proc, f'自动更新干员数据失败：{exception_object!r}')
            return
        note = '' if saved else '（写入文件失败，仅本次运行有效）'
        utils.info_log(Proc, f'自动更新干员数据完成：{len(entries)} 名干员{note}')


def _update_command_enabled(config_key: str) -> bool:
    return bool(storage.load_global_config().get(config_key, False))


def handle_operator_update(plugin_event, Proc) -> None:
    """在线更新干员数据：抓取公开数据源 → 热替换内存数据 → 写入用户数据目录。"""
    if not _update_command_enabled('operator_update_command_enable'):
        utils.reply_message(plugin_event, '干员更新指令未启用，请在 WebUI 设置中开启')
        return
    try:
        entries, saved = refresh_operators_locked(Proc)
    except Exception as exception_object:
        utils.error_log(Proc, f'干员数据更新失败：{exception_object!r}')
        utils.reply_message(plugin_event, f'干员数据更新失败：{exception_object}\n已保留原有干员数据')
        return
    lines = [f'干员数据更新完成，共载入 {len(entries)} 名干员']
    if not saved:
        lines.append('（提示：写入文件失败，仅本次运行有效）')
    utils.reply_message(plugin_event, '\n'.join(lines))


def handle_pool_update(plugin_event, Proc) -> None:
    """在线更新卡池数据：抓取公开数据源 → 替换内存卡池 → 写入用户数据目录。"""
    if not _update_command_enabled('pool_update_command_enable'):
        utils.reply_message(plugin_event, '卡池更新指令未启用，请在 WebUI 设置中开启')
        return
    try:
        pools, saved = refresh_pools_locked(Proc)
    except Exception as exception_object:
        utils.error_log(Proc, f'卡池更新失败：{exception_object!r}')
        utils.reply_message(plugin_event, f'卡池更新失败：{exception_object}\n已保留原有卡池数据')
        return

    lines = [f'卡池更新完成，当前开放 {len(pools)} 个卡池：']
    for index, pool in enumerate(pools, start=1):
        lines.append(f'{index}. {pool.name}（{gacha.rule_type_label(pool.rule_type)}）')
    lines.append('发送 /方舟 卡池 查看详情')
    if not saved:
        lines.append('（提示：卡池数据写入文件失败，本次更新仅在当前运行期间有效）')
    utils.reply_message(plugin_event, '\n'.join(lines))


def handle_history(plugin_event, Proc, argument: str) -> None:
    """查看最近抽卡记录。"""
    raw = utils.safe_str(argument).strip()
    tokens = raw.split() if raw else []
    remaining, mode_argument = _extract_output_mode_argument(tokens)
    limit = 10
    if remaining:
        if len(remaining) != 1 or not remaining[0].isdigit():
            utils.reply_message(plugin_event, '用法：/方舟 记录 [条数] [图片|文字]（条数 1~30）')
            return
        limit = max(1, min(int(remaining[0]), 30))
    output_mode = _command_output_mode(mode_argument, storage.load_global_config())
    user_key = utils.get_user_key(plugin_event)
    if not user_key:
        utils.reply_message(plugin_event, '无法获取用户 ID，暂时无法查询抽卡记录')
        return
    records = history.get_recent(user_key, limit)
    if records is None:
        utils.reply_message(plugin_event, '读取抽卡记录失败，请查看日志')
        return
    if not records:
        utils.reply_message(plugin_event, '还没有抽卡记录，先来一发抽卡吧')
        return
    with storage.state_lock:
        state, _load_error = storage.load_user_state(Proc, plugin_event, gacha.default_pool())
    total_draws = state.get('total_draws', 0)
    lines = [f'【最近抽卡记录】累计 {total_draws} 抽，显示最近 {len(records)} 条']
    for index, record in enumerate(records, start=1):
        time_text = time.strftime('%m-%d %H:%M', time.localtime(record['ts']))
        up_tag = ' [UP]' if record['is_up'] else ''
        lines.append(f'{index}. {time_text} · {record["rarity"]}★ {record["name"]}{up_tag} · {record["pool_name"]}')
    text = '\n'.join(lines)
    if output_mode == config.output_mode_text:
        utils.reply_message(plugin_event, text, buttons=_quick_buttons(plugin_event))
        return
    image_bytes = _render_card_image(
        Proc,
        '抽卡记录',
        lambda: card_image.render_history(
            records,
            total_draws,
            avatar_icon_dir=storage.get_avatar_icon_dir(),
        ),
    )
    caption = lines[0] if image_bytes is not None else text
    utils.reply_message(plugin_event, caption, image_bytes=image_bytes, buttons=_quick_buttons(plugin_event))


def handle_stats(plugin_event, Proc, argument: str = '') -> None:
    """查看抽卡统计（各稀有度数量/占比、UP 数、平均 6★ 间隔与当前保底）。"""
    tokens = utils.safe_str(argument).split()
    remaining, mode_argument = _extract_output_mode_argument(tokens)
    if remaining:
        utils.reply_message(plugin_event, '用法：/方舟 统计 [图片|文字]')
        return
    output_mode = _command_output_mode(mode_argument, storage.load_global_config())
    user_key = utils.get_user_key(plugin_event)
    if not user_key:
        utils.reply_message(plugin_event, '无法获取用户 ID，暂时无法查询抽卡统计')
        return
    stats = history.get_stats(user_key)
    if stats is None:
        utils.reply_message(plugin_event, '读取抽卡统计失败，请查看日志')
        return
    if stats['total'] <= 0:
        utils.reply_message(plugin_event, '还没有抽卡记录，先来一发抽卡吧')
        return

    with storage.state_lock:
        state, _load_error = storage.load_user_state(Proc, plugin_event, gacha.default_pool())
    pool = get_state_pool(state)
    group = gacha.get_pity_group(state, pool)
    total = stats['total']
    by_rarity = stats['by_rarity']
    lines = ['【寻访统计】', f'累计抽卡：{total} 抽']
    for rarity in (6, 5, 4, 3):
        count = by_rarity.get(rarity, 0)
        percent = count / total * 100 if total else 0.0
        lines.append(f'{rarity}★：{count}（{percent:.1f}%）')
    six_count = by_rarity.get(6, 0)
    if six_count > 0:
        lines.append(f'平均 6★ 间隔：{total / six_count:.1f} 抽')
    lines.append(f'UP 干员：{stats["up_count"]} 名')
    lines.append(f'当前卡池保底：连续未出6★ {group["pity_6"]} 抽（下次 {gacha.six_star_rate(group["pity_6"]):.0%}）')
    next_six_rate = gacha.six_star_rate(group['pity_6'])
    text = '\n'.join(lines)
    if output_mode == config.output_mode_text:
        utils.reply_message(plugin_event, text, buttons=_quick_buttons(plugin_event))
        return
    image_bytes = _render_card_image(
        Proc,
        '寻访统计',
        lambda: card_image.render_stats(
            stats,
            group['pity_6'],
            next_six_rate,
            pool_name=pool.name,
        ),
    )
    caption = f'【寻访统计】累计 {total} 抽' if image_bytes is not None else text
    utils.reply_message(plugin_event, caption, image_bytes=image_bytes, buttons=_quick_buttons(plugin_event))


def handle_box(plugin_event, Proc, argument: str = '') -> None:
    """查看已获得的干员（按稀有度汇总，去重并标注获得次数）。"""
    tokens = utils.safe_str(argument).split()
    remaining, mode_argument = _extract_output_mode_argument(tokens)
    if remaining:
        utils.reply_message(plugin_event, '用法：/方舟 box [图片|文字]')
        return
    output_mode = _command_output_mode(mode_argument, storage.load_global_config())
    user_key = utils.get_user_key(plugin_event)
    if not user_key:
        utils.reply_message(plugin_event, '无法获取用户 ID，暂时无法查询干员 Box')
        return
    box = history.get_box(user_key)
    if box is None:
        utils.reply_message(plugin_event, '读取干员 Box 失败，请查看日志')
        return
    if not box:
        utils.reply_message(plugin_event, '还没有获得任何干员，先来一发抽卡吧')
        return
    lines = [f'【干员 Box】已获得 {len(box)} 名']
    for rarity in (6, 5, 4, 3):
        items = [row for row in box if row['rarity'] == rarity]
        if not items:
            continue
        detail = '、'.join(f'{row["name"]}×{row["count"]}' if row['count'] > 1 else row['name'] for row in items)
        lines.append(f'{rarity}★（{len(items)}）：{detail}')
    text = '\n'.join(lines)
    if output_mode == config.output_mode_text:
        utils.reply_message(plugin_event, text, buttons=_quick_buttons(plugin_event))
        return
    image_bytes = _render_card_image(
        Proc,
        '干员 Box',
        lambda: card_image.render_box(
            box,
            avatar_icon_dir=storage.get_avatar_icon_dir(),
        ),
    )
    caption = lines[0] if image_bytes is not None else text
    utils.reply_message(plugin_event, caption, image_bytes=image_bytes, buttons=_quick_buttons(plugin_event))


def _resolve_operator(plugin_event, argument: str, usage_text: str) -> dict | None:
    """按名称查找唯一干员；无参数 / 未找到 / 多个匹配时直接回复并返回 None。"""
    query = utils.safe_str(argument).strip()
    if not query:
        utils.reply_message(plugin_event, usage_text)
        return None
    try:
        matches = operators.find_operators(query)
    except operators.OperatorDataUnavailable:
        utils.reply_message(plugin_event, '干员数据尚未载入，正在自动同步；也可在 WebUI 缓存页手动刷新干员数据')
        return None
    if not matches:
        utils.reply_message(plugin_event, f'没有找到干员：{query}\n请尝试完整名称、英文名或干员 ID')
        return None
    if len(matches) > 1:
        lines = [f'匹配到 {len(matches)} 名干员，请使用更完整的名称：']
        for index, operator in enumerate(matches[:8], start=1):
            sub = operator.get('sub_profession') or ''
            profession = str(operator.get('profession') or '') + (f'·{sub}' if sub else '')
            lines.append(f'{index}. {operator["name"]}（{operator.get("rarity", 0)}★ {profession}）')
        if len(matches) > 8:
            lines.append(f'…… 共 {len(matches)} 名')
        utils.reply_message(plugin_event, '\n'.join(lines))
        return None
    return matches[0]


def handle_operator(plugin_event, Proc, argument: str) -> None:
    """按名称查询干员档案：基础信息、特性、满级属性、天赋与技能。"""
    tokens = utils.safe_str(argument).split()
    remaining, mode_argument = _extract_output_mode_argument(tokens)
    query = ' '.join(remaining).strip()
    output_mode = _command_output_mode(mode_argument, storage.load_global_config())
    operator = _resolve_operator(
        plugin_event,
        query,
        '用法：/方舟 干员 <名称> [图片|文字]\n例如：/方舟 干员 阿米娅',
    )
    if operator is not None:
        text = operators.format_operator(operator)
        if output_mode == config.output_mode_text:
            utils.reply_message(plugin_event, text, buttons=_quick_buttons(plugin_event))
            return
        image_bytes = _render_card_image(
            Proc,
            '干员档案',
            lambda: card_image.render_operator_profile(
                operator,
                avatar_icon_dir=storage.get_avatar_icon_dir(),
            ),
        )
        caption = text.splitlines()[0] if image_bytes is not None else text
        utils.reply_message(plugin_event, caption, image_bytes=image_bytes, buttons=_quick_buttons(plugin_event))


def handle_materials(plugin_event, Proc, argument: str) -> None:
    """按名称查询干员培养材料：精英化、技能升级与专精消耗。"""
    tokens = utils.safe_str(argument).split()
    remaining, mode_argument = _extract_output_mode_argument(tokens)
    query = ' '.join(remaining).strip()
    output_mode = _command_output_mode(mode_argument, storage.load_global_config())
    operator = _resolve_operator(
        plugin_event,
        query,
        '用法：/方舟 材料 <名称> [图片|文字]\n例如：/方舟 材料 阿米娅',
    )
    if operator is not None:
        text = operators.format_materials(operator)
        if output_mode == config.output_mode_text:
            utils.reply_message(plugin_event, text, buttons=_quick_buttons(plugin_event))
            return
        image_bytes = _render_card_image(
            Proc,
            '培养材料',
            lambda: card_image.render_operator_materials(
                operator,
                avatar_icon_dir=storage.get_avatar_icon_dir(),
                material_icon_dir=storage.get_material_icon_dir(),
            ),
        )
        caption = text.splitlines()[0] if image_bytes is not None else text
        utils.reply_message(plugin_event, caption, image_bytes=image_bytes, buttons=_quick_buttons(plugin_event))


def handle_recruit(plugin_event, Proc, argument: str) -> None:
    """公开招募标签组合计算：给定 1~3 个标签，输出可能出现的干员与星级。"""
    raw_tags = operators.split_tags(argument)
    raw_tags, mode_argument = _extract_output_mode_argument(raw_tags)
    output_mode = _command_output_mode(mode_argument, storage.load_global_config())
    if not raw_tags:
        utils.reply_message(
            plugin_event,
            '用法：/方舟 公招 <标签1> <标签2> ...（最多 3 个标签）\n'
            '例如：/方舟 公招 高级资深干员 术师干员\n'
            '可用标签：' + '、'.join(operators.valid_tags()),
        )
        return
    tags: list[str] = []
    unknown: list[str] = []
    for raw_tag in raw_tags:
        normalized = operators.normalize_tag(raw_tag)
        if normalized is None:
            unknown.append(raw_tag)
        elif normalized not in tags:
            tags.append(normalized)
    if unknown:
        utils.reply_message(
            plugin_event,
            f'未知标签：{"、".join(unknown)}\n可用标签：' + '、'.join(operators.valid_tags()),
        )
        return
    if len(tags) > 3:
        utils.reply_message(plugin_event, '公招最多同时选择 3 个标签，请减少后重试')
        return
    try:
        result = operators.calculate_recruit(tags)
    except operators.OperatorDataUnavailable:
        utils.reply_message(plugin_event, '干员数据尚未载入，正在自动同步；也可在 WebUI 缓存页手动刷新干员数据')
        return
    text = operators.format_recruit_result(result)
    if output_mode == config.output_mode_text:
        utils.reply_message(plugin_event, text, buttons=_quick_buttons(plugin_event))
        return
    image_bytes = _render_card_image(
        Proc,
        '公招结果',
        lambda: card_image.render_recruit_result(result),
    )
    caption = text.splitlines()[0] if image_bytes is not None else text
    utils.reply_message(plugin_event, caption, image_bytes=image_bytes, buttons=_quick_buttons(plugin_event))


def _parse_int(text: str) -> int | None:
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def _sanity_arguments(argument: str) -> tuple[int | None, int | None]:
    parts = utils.safe_str(argument).split()
    if not parts or len(parts) > 2:
        return None, None
    current = _parse_int(parts[0])
    cap = calc.DEFAULT_SANITY_CAP if len(parts) == 1 else _parse_int(parts[1])
    return current, cap


def handle_sanity(plugin_event, Proc, argument: str) -> None:
    """理智计算：根据当前理智与上限计算回满所需时间。"""
    usage = '用法：/方舟 理智 <当前理智> [上限]\n例如：/方舟 理智 30 135（默认上限 135，每 6 分钟恢复 1 点）'
    current, cap = _sanity_arguments(argument)
    if current is None or cap is None:
        utils.reply_message(plugin_event, usage)
        return
    try:
        plan = calc.sanity_plan(current, cap)
    except ValueError as exception_object:
        utils.reply_message(plugin_event, f'参数有误：{exception_object}\n{usage}')
        return
    utils.reply_message(plugin_event, calc.format_sanity_plan(plan))


def handle_orundum(plugin_event, Proc, argument: str) -> None:
    """合成玉计算：按日常/周常/剿灭估算指定天数可获得的合成玉。"""
    usage = '用法：/方舟 合成玉 [天数]\n例如：/方舟 合成玉 7（默认 7 天，按日常任务 + 周常任务 + 剿灭作战整周估算）'
    parts = utils.safe_str(argument).split()
    if not parts:
        days = 7
    elif len(parts) == 1:
        days = _parse_int(parts[0])
        if days is None or days < 1 or days > 365:
            utils.reply_message(plugin_event, f'参数有误：天数需为 1~365 的整数\n{usage}')
            return
    else:
        utils.reply_message(plugin_event, usage)
        return
    utils.reply_message(plugin_event, calc.format_orundum_plan(calc.orundum_plan(days)))


def _reminder_context(plugin_event) -> dict | None:
    """从消息事件提取提醒目标上下文（会话类型、目标 ID、机器人 hash）。"""
    user_key = utils.get_user_key(plugin_event)
    user_id = utils.get_sender_id_from_event(plugin_event)
    group_id = utils.get_group_id_from_event(plugin_event)
    platform_info = getattr(plugin_event, 'platform', None)
    sdk = platform_info.get('sdk', '') if isinstance(platform_info, dict) else ''
    bot_info = getattr(plugin_event, 'bot_info', None)
    bot_hash = utils.safe_str(getattr(bot_info, 'hash', ''))
    if not user_key or not bot_hash:
        return None
    if group_id not in ('', '-1', '0'):
        send_type = 'group'
        target_id = group_id
        host_id = getattr(getattr(plugin_event, 'data', None), 'host_id', None)
    else:
        send_type = 'private'
        target_id = user_id
        host_id = None
    return {
        'user_key': user_key,
        'bot_hash': bot_hash,
        'platform': utils.get_platform_from_event(plugin_event),
        'sdk': sdk,
        'send_type': send_type,
        'target_id': target_id,
        'host_id': host_id,
    }


def _parse_hhmm(text: str) -> tuple[int, int] | None:
    value = utils.safe_str(text).strip().replace('：', ':')
    if not value:
        return 9, 0
    parts = value.split(':')
    if len(parts) == 1:
        hour_text, minute_text = parts[0], '0'
    elif len(parts) == 2:
        hour_text, minute_text = parts
    else:
        return None
    try:
        hour = int(hour_text)
        minute = int(minute_text)
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def handle_sanity_reminder(plugin_event, Proc, argument: str) -> None:
    """设置理智回满提醒：在各用户/会话中到期时主动发送消息。"""
    usage = '用法：/方舟 理智提醒 <当前理智> [上限]\n例如：/方舟 理智提醒 30 135'
    current, cap = _sanity_arguments(argument)
    if current is None or cap is None:
        utils.reply_message(plugin_event, usage)
        return
    now = datetime.now()
    try:
        plan = calc.sanity_plan(current, cap, now=now)
    except ValueError as exception_object:
        utils.reply_message(plugin_event, f'参数有误：{exception_object}\n{usage}')
        return
    if plan['full']:
        utils.reply_message(plugin_event, '理智已经满了，无需设置提醒')
        return
    context = _reminder_context(plugin_event)
    if context is None:
        utils.reply_message(plugin_event, '无法获取当前会话或机器人信息，暂时无法设置提醒')
        return
    due_ts = int(now.timestamp()) + plan['minutes'] * 60
    message_text = f'【明日方舟助手】理智已回满（上限 {cap}），记得上线清理理智～'
    reminder_id = reminders.add_reminder(context, 'sanity', message_text, due_ts, 'once')
    if reminder_id is None:
        utils.reply_message(plugin_event, '保存提醒失败，请查看日志')
        return
    utils.reply_message(
        plugin_event,
        f'已设置理智提醒（#{reminder_id}）：预计 {plan["due"].strftime("%m-%d %H:%M")} 理智回满时提醒',
    )


def handle_signin_reminder(plugin_event, Proc, argument: str) -> None:
    """设置每日签到提醒（默认 09:00，可指定 HH:MM）。"""
    usage = '用法：/方舟 签到提醒 [HH:MM]\n例如：/方舟 签到提醒 09:00（默认 09:00，每天定时提醒）'
    parts = utils.safe_str(argument).split()
    if len(parts) > 1:
        utils.reply_message(plugin_event, usage)
        return
    parsed = _parse_hhmm(parts[0] if parts else '')
    if parsed is None:
        utils.reply_message(plugin_event, f'时间格式有误，请使用 HH:MM（00:00~23:59）\n{usage}')
        return
    hour, minute = parsed
    context = _reminder_context(plugin_event)
    if context is None:
        utils.reply_message(plugin_event, '无法获取当前会话或机器人信息，暂时无法设置提醒')
        return
    now = datetime.now()
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if due <= now:
        due += timedelta(days=1)
    message_text = '【明日方舟助手】该签到啦！别忘了上线签到和完成每日任务～'
    reminder_id = reminders.upsert_daily_reminder(context, 'signin', message_text, int(due.timestamp()))
    if reminder_id is None:
        utils.reply_message(plugin_event, '保存提醒失败，请查看日志')
        return
    utils.reply_message(
        plugin_event,
        f'已设置每日签到提醒（#{reminder_id}）：每天 {hour:02d}:{minute:02d}，下次 {due.strftime("%m-%d %H:%M")}',
    )


def handle_reminder_list(plugin_event, Proc) -> None:
    """查看当前会话中待触发的提醒。"""
    context = _reminder_context(plugin_event)
    if context is None:
        utils.reply_message(plugin_event, '无法获取当前会话或机器人信息，暂时无法查询提醒')
        return
    items = reminders.list_reminders(context['send_type'], context['target_id'])
    if items is None:
        utils.reply_message(plugin_event, '读取提醒列表失败，请查看日志')
        return
    if not items:
        utils.reply_message(plugin_event, '当前会话还没有待触发的提醒')
        return
    kind_labels = {'sanity': '理智', 'signin': '签到'}
    lines = [f'【提醒列表】共 {len(items)} 条']
    for item in items:
        kind_label = kind_labels.get(item['kind'], item['kind'])
        repeat_label = '每日' if item['repeat_mode'] == 'daily' else '单次'
        time_text = time.strftime('%m-%d %H:%M', time.localtime(item['due_ts']))
        lines.append(f'#{item["id"]} [{kind_label}·{repeat_label}] {time_text} — {item["message"]}')
    utils.reply_message(plugin_event, '\n'.join(lines))


def handle_reminder_cancel(plugin_event, Proc, argument: str) -> None:
    """取消当前会话的指定提醒或全部提醒。"""
    usage = '用法：/方舟 取消提醒 <编号|全部>\n编号可通过 /方舟 提醒列表 查看'
    context = _reminder_context(plugin_event)
    if context is None:
        utils.reply_message(plugin_event, '无法获取当前会话或机器人信息，暂时无法取消提醒')
        return
    raw = utils.safe_str(argument).strip()
    if not raw:
        utils.reply_message(plugin_event, usage)
        return
    if raw.casefold() in ('全部', 'all'):
        count = reminders.cancel_all(context['send_type'], context['target_id'])
        if count < 0:
            utils.reply_message(plugin_event, '取消提醒失败，请查看日志')
        else:
            utils.reply_message(plugin_event, f'已取消当前会话的 {count} 条提醒')
        return
    reminder_id = _parse_int(raw)
    if reminder_id is None or reminder_id <= 0:
        utils.reply_message(plugin_event, usage)
        return
    if reminders.cancel_reminder(context['send_type'], context['target_id'], reminder_id):
        utils.reply_message(plugin_event, f'已取消提醒 #{reminder_id}')
    else:
        utils.reply_message(plugin_event, f'未找到提醒 #{reminder_id}（可能已触发或不属于当前会话）')


def check_reminders(Proc) -> int:
    """定时任务回调：发送到期的提醒消息。"""
    try:
        sent_count = reminders.process_due(Proc)
        if sent_count:
            utils.info_log(Proc, f'已发送 {sent_count} 条到期提醒')
        return sent_count
    except Exception as exception_object:
        utils.error_log(Proc, f'检查到期提醒异常：{exception_object!r}')
        return 0


def _format_operator_brief(operator: dict) -> str:
    stars = '★' * int(operator.get('rarity') or 0)
    branch = str(operator.get('sub_profession') or '').strip()
    suffix = f' 分支：{branch}' if branch else ''
    return f'【{operator.get("name", "")}】{stars}{suffix}'


def _guess_continue_guide(normalized: dict) -> str:
    """根据剩余提示数量给出可实际执行的后续指令引导。"""
    remaining = max(0, guess.HINT_LIMIT - int(normalized.get('hints') or 0))
    if remaining > 0:
        return f'发送 /方舟 猜干员 提示 可获取提示（剩余 {remaining} 条）。'
    return '提示已用完，发送 /方舟 猜干员 放弃 可查看答案。'


def _guess_result_image(Proc, operator: dict):
    """按当前输出模式生成猜干员结算干员图（答对/放弃共用）；失败返回 None。"""
    if not _is_image_output():
        return None
    try:
        return image.render_single_profile(
            operator,
            avatar_dir=storage.get_avatar_dir(),
            art_dir=storage.get_art_dir(),
        )
    except Exception as exception_object:
        utils.error_log(Proc, f'猜干员结算图片生成失败：{exception_object!r}')
        return None


def _load_guess_operator(plugin_event, Proc) -> tuple[dict | None, dict | None]:
    """读取当前猜干员会话与谜底干员；异常或无会话时直接回复并返回 (None, None)。"""
    state, error = storage.load_guess_state(Proc, plugin_event)
    if error:
        utils.error_log(Proc, error)
        utils.reply_message(plugin_event, '读取猜干员进度失败，请查看日志')
        return None, None
    if state is None:
        utils.reply_message(plugin_event, '还没有进行中的猜干员游戏，发送 /方舟 猜干员 开始')
        return None, None
    try:
        normalized = guess.normalize_state(state)
    except operators.OperatorDataUnavailable:
        utils.reply_message(plugin_event, '干员数据尚未载入，正在自动同步；也可在 WebUI 缓存页手动刷新干员数据')
        return None, None
    if normalized is None:
        storage.clear_guess_state(Proc, plugin_event)
        utils.reply_message(plugin_event, '猜干员进度已失效，请发送 /方舟 猜干员 重新开始')
        return None, None
    operator = operators.get_operator(normalized['char_id'])
    if operator is None:
        storage.clear_guess_state(Proc, plugin_event)
        utils.reply_message(plugin_event, '猜干员进度已失效，请发送 /方舟 猜干员 重新开始')
        return None, None
    return normalized, operator


def handle_guess(plugin_event, Proc, argument: str) -> None:
    """猜干员小游戏入口：群聊按群共享、私聊按用户；加锁避免同群并发覆盖状态。"""
    with storage.guess_lock:
        _handle_guess_locked(plugin_event, Proc, argument)


def _handle_guess_locked(plugin_event, Proc, argument: str) -> None:
    """猜干员小游戏：无参数或「开始」开局，提示、放弃或提交答案。"""
    raw = utils.safe_str(argument).strip()
    keyword = raw.casefold()
    if not raw or keyword in ('开始', 'start', '新游戏', '重新开始'):
        try:
            state = guess.start_game()
        except operators.OperatorDataUnavailable:
            utils.reply_message(plugin_event, '干员数据尚未载入，正在自动同步；也可在 WebUI 缓存页手动刷新干员数据')
            return
        if not storage.save_guess_state(Proc, plugin_event, state):
            utils.reply_message(plugin_event, '保存猜干员进度失败，请查看日志')
            return
        operator = operators.get_operator(state['char_id'])
        if operator is None:
            utils.reply_message(plugin_event, '猜干员数据异常，请稍后重试')
            return
        group_id = utils.get_group_id_from_event(plugin_event).strip()
        is_group = group_id not in ('', '-1', '0')
        start_lines = ['已开始猜干员！']
        if is_group:
            start_lines.append('本局由群内成员共同参与，任意成员都可以作答、提示或放弃。')
        start_lines.append(
            '发送 /方舟 猜干员 <干员名> 作答，/方舟 猜干员 提示 获取提示（位置/星级），'
            '/方舟 猜干员 放弃 查看答案。'
        )
        utils.reply_message(
            plugin_event,
            '\n'.join(start_lines),
            buttons=_quick_buttons(plugin_event, platform_adapter.QUICK_GUESS_BUTTONS),
        )
        return

    if keyword in ('提示', 'hint'):
        normalized, operator = _load_guess_operator(plugin_event, Proc)
        if normalized is None or operator is None:
            return
        if normalized['hints'] >= guess.HINT_LIMIT:
            utils.reply_message(
                plugin_event,
                f'提示已经全部用完了（{guess.HINT_LIMIT} 条）。'
                '发送 /方舟 猜干员 <干员名> 继续作答，或发送 /方舟 猜干员 放弃 查看答案。',
                buttons=_quick_buttons(plugin_event, platform_adapter.QUICK_GUESS_BUTTONS),
            )
            return
        hint = guess.hint_list(operator)[normalized['hints']]
        normalized['hints'] += 1
        if not storage.save_guess_state(Proc, plugin_event, normalized):
            utils.error_log(Proc, '保存猜干员进度失败')
        buttons = _quick_buttons(plugin_event, platform_adapter.QUICK_GUESS_BUTTONS)
        table_bytes = None
        if buttons is not None and _is_image_output():
            table_bytes = _guess_table_image(operator, normalized, Proc)
        utils.reply_message(
            plugin_event,
            f'提示 {normalized["hints"]}/{guess.HINT_LIMIT}：{hint}',
            buttons=buttons,
            image_bytes=table_bytes,
        )
        return

    if keyword in ('放弃', '结束', '答案', 'giveup'):
        normalized, operator = _load_guess_operator(plugin_event, Proc)
        if normalized is None or operator is None:
            return
        storage.clear_guess_state(Proc, plugin_event)
        image_bytes = _guess_result_image(Proc, operator)
        utils.reply_message(
            plugin_event,
            f'已放弃本次猜干员，答案是 {_format_operator_brief(operator)}。想要再玩请发送 /方舟 猜干员 开始',
            buttons=_quick_buttons(plugin_event, platform_adapter.QUICK_GUESS_END_BUTTONS),
            image_bytes=image_bytes,
        )
        return

    normalized, operator = _load_guess_operator(plugin_event, Proc)
    if normalized is None or operator is None:
        return
    if guess.check_guess(operator, raw):
        storage.clear_guess_state(Proc, plugin_event)
        image_bytes = _guess_result_image(Proc, operator)
        utils.reply_message(
            plugin_event,
            f'猜对了！答案就是 {_format_operator_brief(operator)}，共猜了 {normalized["guesses"] + 1} 次。',
            buttons=_quick_buttons(plugin_event, platform_adapter.QUICK_GUESS_END_BUTTONS),
            image_bytes=image_bytes,
        )
        return
    guessed = guess.identify_operator(raw)
    if guessed is None:
        display_text = raw if len(raw) <= 30 else raw[:30] + '…'
        utils.reply_message(
            plugin_event,
            f'没有找到名为「{display_text}」的干员，本次不计入猜测。'
            f'请确认干员名称后再试；{_guess_continue_guide(normalized)}',
            buttons=_quick_buttons(plugin_event, platform_adapter.QUICK_GUESS_BUTTONS),
        )
        return
    normalized['guesses'] += 1
    guessed_ids = list(normalized.get('guessed_ids') or [])
    if guessed['char_id'] not in guessed_ids:
        guessed_ids.append(guessed['char_id'])
    normalized['guessed_ids'] = guessed_ids[-guess.GUESS_HISTORY_LIMIT :]
    feedback = guess.compare_guess(operator, guessed)
    if not storage.save_guess_state(Proc, plugin_event, normalized):
        utils.error_log(Proc, '保存猜干员进度失败')
    buttons = _quick_buttons(plugin_event, platform_adapter.QUICK_GUESS_BUTTONS)
    table_bytes = None
    if buttons is not None and _is_image_output():
        table_bytes = _guess_table_image(operator, normalized, Proc)
    utils.reply_message(
        plugin_event,
        f'{feedback}\n已猜 {normalized["guesses"]} 次，继续加油！{_guess_continue_guide(normalized)}',
        buttons=buttons,
        image_bytes=table_bytes,
    )


def dispatch_message(plugin_event, Proc) -> None:
    """解析消息并分派到对应子命令；无关消息静默返回。"""
    original_text = utils.get_message_text_from_event(plugin_event)
    cleaned_text = utils.strip_reply_segment(original_text)
    at_item_list, remaining_text = utils.parse_at_segments(cleaned_text)
    if at_item_list and not utils.is_at_to_current_bot(at_item_list, plugin_event):
        return

    command_info = utils.parse_arknights_command(remaining_text, prefix_list=config.allowed_prefix_list)
    if not command_info['is_command']:
        return

    subcommand = command_info['subcommand']
    argument = command_info['argument']

    if subcommand == '单抽':
        handle_draw(plugin_event, Proc, config.single_draw_count, argument)
        return
    if subcommand == '十连':
        handle_draw(plugin_event, Proc, config.ten_draw_count, argument)
        return
    if subcommand in ('卡池更新', '更新卡池'):
        handle_pool_update(plugin_event, Proc)
        return
    if subcommand == '卡池':
        if argument.strip():
            handle_pool_switch(plugin_event, Proc, argument)
        else:
            handle_pool_list(plugin_event, Proc)
        return
    if subcommand in ('记录', '历史'):
        handle_history(plugin_event, Proc, argument)
        return
    if subcommand in ('统计', 'stats'):
        handle_stats(plugin_event, Proc, argument)
        return
    if subcommand.casefold() in ('box',):
        handle_box(plugin_event, Proc, argument)
        return
    if subcommand in ('干员更新', '更新干员'):
        handle_operator_update(plugin_event, Proc)
        return
    if subcommand in ('干员', '干员查询'):
        handle_operator(plugin_event, Proc, argument)
        return
    if subcommand in ('材料', '培养', '养成'):
        handle_materials(plugin_event, Proc, argument)
        return
    if subcommand in ('公招', '招募', '公开招募'):
        handle_recruit(plugin_event, Proc, argument)
        return
    if subcommand == '理智':
        handle_sanity(plugin_event, Proc, argument)
        return
    if subcommand in ('合成玉', '玉'):
        handle_orundum(plugin_event, Proc, argument)
        return
    if subcommand == '理智提醒':
        handle_sanity_reminder(plugin_event, Proc, argument)
        return
    if subcommand == '签到提醒':
        handle_signin_reminder(plugin_event, Proc, argument)
        return
    if subcommand in ('提醒列表', '提醒'):
        handle_reminder_list(plugin_event, Proc)
        return
    if subcommand in ('取消提醒', '删除提醒'):
        handle_reminder_cancel(plugin_event, Proc, argument)
        return
    if subcommand in ('猜干员', '猜'):
        handle_guess(plugin_event, Proc, argument)
        return
    if subcommand in ('帮助', 'help'):
        handle_help(plugin_event, Proc)
        return
    if subcommand in ('状态', 'status'):
        handle_status(plugin_event, Proc)
        return

    utils.reply_message(plugin_event, f'未知指令：{subcommand}\n发送 /方舟 帮助 查看可用指令')


def handle_message(plugin_event, Proc) -> None:
    """统一消息处理入口：异常只记录日志并告知用户，不向宿主抛出。"""
    try:
        dispatch_message(plugin_event, Proc)
    except Exception as exception_object:
        utils.error_log(Proc, f'处理消息时发生异常：{exception_object!r}')
        utils.reply_message(plugin_event, '处理指令时发生内部错误，请稍后重试或查看日志。')
