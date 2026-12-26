"""理智与合成玉计算（纯函数，便于测试与复用）。"""

from datetime import datetime, timedelta

SANITY_RECOVERY_MINUTES = 6
DEFAULT_SANITY_CAP = 135
DAILY_MISSION_ORUNDUM = 100
WEEKLY_MISSION_ORUNDUM = 500
WEEKLY_ANNIHILATION_ORUNDUM = 1800
ORUNDUM_PER_PULL = 600


def format_duration(minutes: int) -> str:
    """把分钟数格式化为「X 小时 Y 分钟」。"""
    hours, rest = divmod(int(minutes), 60)
    if hours:
        return f'{hours} 小时 {rest} 分钟'
    return f'{rest} 分钟'


def sanity_plan(current: int, cap: int = DEFAULT_SANITY_CAP, now: datetime | None = None) -> dict:
    """计算理智恢复满所需时间；参数越界时抛出 ValueError。"""
    current = int(current)
    cap = int(cap)
    if cap <= 0:
        raise ValueError('理智上限必须大于 0')
    if current < 0:
        raise ValueError('当前理智不能为负数')
    if current > cap:
        raise ValueError('当前理智不能大于上限')
    now = datetime.now() if now is None else now
    missing = cap - current
    minutes = missing * SANITY_RECOVERY_MINUTES
    return {
        'current': current,
        'cap': cap,
        'missing': missing,
        'minutes': minutes,
        'full': missing == 0,
        'due': now + timedelta(minutes=minutes),
    }


def format_sanity_plan(plan: dict) -> str:
    """把理智计算结果格式化成可读文本。"""
    lines = ['【理智计算】']
    if plan['full']:
        lines.append(f'当前理智：{plan["current"]} / {plan["cap"]}，已满')
        return '\n'.join(lines)
    lines.append(f'当前理智：{plan["current"]} / {plan["cap"]}（还差 {plan["missing"]} 点）')
    lines.append(
        f'每 {SANITY_RECOVERY_MINUTES} 分钟恢复 1 点，还需 {format_duration(plan["minutes"])}（{plan["minutes"]} 分钟）'
    )
    lines.append(f'预计回满：{plan["due"].strftime("%m-%d %H:%M")}')
    return '\n'.join(lines)


def orundum_plan(days: int) -> dict:
    """按日常、周常与剿灭计算指定天数可获得的基础合成玉（周常/剿灭按整周计）。"""
    days = int(days)
    if days < 0:
        raise ValueError('天数不能为负数')
    weeks, remaining_days = divmod(days, 7)
    daily = DAILY_MISSION_ORUNDUM * days
    weekly = WEEKLY_MISSION_ORUNDUM * weeks
    annihilation = WEEKLY_ANNIHILATION_ORUNDUM * weeks
    total = daily + weekly + annihilation
    return {
        'days': days,
        'weeks': weeks,
        'remaining_days': remaining_days,
        'daily': daily,
        'weekly': weekly,
        'annihilation': annihilation,
        'total': total,
        'pulls': total // ORUNDUM_PER_PULL,
        'remainder': total % ORUNDUM_PER_PULL,
    }


def format_orundum_plan(plan: dict) -> str:
    """把合成玉计算结果格式化成可读文本。"""
    lines = [f'【合成玉计算】{plan["days"]} 天']
    lines.append(f'日常任务：{DAILY_MISSION_ORUNDUM} × {plan["days"]} 天 = {plan["daily"]}')
    lines.append(f'周常任务：{WEEKLY_MISSION_ORUNDUM} × {plan["weeks"]} 周 = {plan["weekly"]}')
    lines.append(f'剿灭作战：{WEEKLY_ANNIHILATION_ORUNDUM} × {plan["weeks"]} 周 = {plan["annihilation"]}')
    total_line = f'合计：{plan["total"]} 合成玉（{plan["pulls"]} 抽'
    if plan['remainder']:
        total_line += f'，余 {plan["remainder"]}'
    total_line += '）'
    lines.append(total_line)
    lines.append(f'说明：每抽 {ORUNDUM_PER_PULL} 合成玉；不足一周按日常计算，周常与剿灭按整周计算')
    return '\n'.join(lines)
