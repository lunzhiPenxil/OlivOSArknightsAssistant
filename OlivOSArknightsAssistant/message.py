"""
消息处理模块：解析 /方舟 指令、执行抽卡并把结果以图片或纯文字回复。

指令：
- /方舟 单抽 [图片|文字]
- /方舟 十连 [图片|文字]
- /方舟 状态
- /方舟 帮助

输出模式默认值来自 plugin/data/<namespace>/global_config.json 的
default_output_mode 字段，命令参数可以临时覆盖。
"""

import base64

from . import config, gacha, image, storage, utils


def handle_init(plugin_event, Proc) -> None:
    """插件 init：准备可写数据目录与默认全局配置。"""
    utils.set_runtime_proc(Proc)
    storage.ensure_data_dir()
    storage.ensure_global_config()
    utils.info_log(Proc, '明日方舟助手 init 完成')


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
    """用户保底状态已实时写入 Proc.database，保存事件无需额外落盘。"""
    utils.debug_log(Proc, '明日方舟助手 save 事件完成')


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
    lines.append(f'连续未出6★：{state["pity_6"]} 抽 · 下次6★概率：{gacha.six_star_rate(state["pity_6"]):.0%}')
    return '\n'.join(lines)


def build_help_text() -> str:
    """帮助文本，包含当前卡池与 UP 信息。"""
    pool = gacha.BUILTIN_POOL
    lines = [
        '【方舟助手 · 帮助】',
        '/方舟 单抽 [图片|文字] — 单抽 1 次',
        '/方舟 十连 [图片|文字] — 十连 10 次',
        '/方舟 状态 — 查看当前卡池与保底进度',
        '/方舟 帮助 — 显示本帮助',
        f'当前卡池：{pool.name}',
    ]
    lines.extend(gacha.format_up_summary(pool))
    return '\n'.join(lines)


def build_status_text(state: dict, global_config: dict) -> str:
    """状态文本：当前卡池、默认输出模式与保底进度。"""
    mode_text = '图片模式' if global_config.get('default_output_mode') == config.output_mode_image else '文字模式'
    guard_remaining = state.get('guarantee_5_remaining', 0)
    guard_text = f'剩余 {guard_remaining} 抽内必得 5★+' if guard_remaining > 0 else '已用完'
    return '\n'.join([
        '【方舟助手 · 状态】',
        f'当前卡池：{gacha.BUILTIN_POOL.name}',
        f'默认输出：{mode_text}',
        f'连续未出6★：{state["pity_6"]} 抽 · 下次6★概率：{gacha.six_star_rate(state["pity_6"]):.0%}',
        f'新寻访特惠：{guard_text}',
        f'累计寻访：{state["total_draws"]} 抽',
    ])


def handle_help(plugin_event) -> None:
    """回复帮助文本。"""
    utils.reply_message(plugin_event, build_help_text())


def handle_status(plugin_event, Proc) -> None:
    """回复当前卡池与保底状态。"""
    global_config = storage.load_global_config()
    with storage.state_lock:
        state, load_error = storage.load_user_state(Proc, plugin_event, gacha.BUILTIN_POOL)
    text = build_status_text(state, global_config)
    if load_error:
        text += f'\n（提示：{load_error}）'
    utils.reply_message(plugin_event, text)


def handle_draw(plugin_event, Proc, count: int, argument: str) -> None:
    """执行一次单抽或十连并回复结果。"""
    pool = gacha.BUILTIN_POOL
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
        state, load_error = storage.load_user_state(Proc, plugin_event, pool)
        results = gacha.draw(pool, state, count)
        saved = storage.save_user_state(Proc, plugin_event, state)

    notice_lines = []
    if load_error:
        notice_lines.append(f'（提示：{load_error}）')
    if not saved:
        notice_lines.append('（提示：保底状态保存失败，本次抽卡进度可能未记录）')

    if output_mode == config.output_mode_text:
        text = build_text_result(pool, results, state)
        utils.reply_message(plugin_event, '\n'.join([text] + notice_lines))
        return

    try:
        avatar_enable = bool(global_config.get('avatar_enable', True))
        image_bytes = image.render_result(
            pool,
            results,
            state,
            avatar_enable=avatar_enable,
            avatar_dir=storage.get_avatar_dir(),
            art_dir=storage.get_art_dir(),
        )
        image_b64 = base64.b64encode(image_bytes).decode('ascii')
        summary = (
            f'{pool.name} · 连续未出6★：{state["pity_6"]} 抽（下次6★概率 {gacha.six_star_rate(state["pity_6"]):.0%}）'
        )
        reply_text = f'[OP:image,file=base64://{image_b64}]\n{summary}'
        if notice_lines:
            reply_text += '\n' + '\n'.join(notice_lines)
        # 图片 base64 很长，关闭回复日志记录，避免整段图片数据写入日志拖慢回复
        utils.reply_message(plugin_event, reply_text, flag_log=False)
    except Exception as exception_object:
        utils.error_log(Proc, f'抽卡结果图片生成失败：{exception_object!r}')
        text = build_text_result(pool, results, state)
        lines = [text, '（图片生成失败，已回退文字模式）'] + notice_lines
        utils.reply_message(plugin_event, '\n'.join(lines))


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
    if subcommand in ('帮助', 'help'):
        handle_help(plugin_event)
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
