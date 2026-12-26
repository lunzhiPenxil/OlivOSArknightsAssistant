"""干员相关指令的卡片式图片合成：档案、材料、公招、Box、记录与统计。

所有结果都以单张 PNG 返回；缺少中文字体时返回 None，由调用方回退纯文本。
头像使用 PRTS 官方方形头像（缓存到 plugin/data/<namespace>/avatar_icon/），
缺失或加载失败时绘制人形占位。
"""

import io
import time
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageChops, ImageDraw

from . import image

WIDTH = 900
MARGIN = 28
INNER_WIDTH = WIDTH - MARGIN * 2
MAX_HEIGHT = 9000

BG = (246, 247, 249)
CARD_BG = (255, 255, 255)
CARD_BORDER = (226, 230, 236)
HEADER_BG = (47, 52, 61)
HEADER_TEXT = (255, 255, 255)
HEADER_MUTED = (188, 195, 207)
TEXT = (36, 41, 47)
MUTED = (102, 110, 122)
ACCENT = (62, 108, 188)
ACCENT_TINT = (236, 243, 255)
CHIP_BG = (237, 241, 247)
CHIP_TEXT = (52, 60, 72)

RARITY_COLORS = {
    6: (232, 148, 36),
    5: (213, 170, 52),
    4: (150, 98, 206),
    3: (88, 139, 196),
}
RARITY_TINTS = {
    6: (255, 243, 222),
    5: (255, 249, 224),
    4: (246, 237, 255),
    3: (234, 244, 255),
}


def _fonts_available() -> bool:
    return image.find_font_path() is not None


def _new_canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    canvas = Image.new('RGB', (WIDTH, MAX_HEIGHT), BG)
    return canvas, ImageDraw.Draw(canvas)


def _finish(canvas: Image.Image, y: int) -> bytes:
    height = max(120, min(canvas.height, int(y) + MARGIN))
    output = io.BytesIO()
    canvas.crop((0, 0, WIDTH, height)).save(output, format='PNG')
    return output.getvalue()


def _text_size(draw: ImageDraw.ImageDraw, text: str, font) -> tuple[int, int]:
    if not text:
        return 0, 0
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    return max(0, int(right - left)), max(0, int(bottom - top))


def _draw_text(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, font, fill) -> tuple[int, int]:
    if not text:
        return 0, 0
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    draw.text((x - left, y - top), text, font=font, fill=fill)
    return max(0, int(right - left)), max(0, int(bottom - top))


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, max_lines: int | None = None) -> list[str]:
    value = str(text or '')
    if not value:
        return ['']
    lines: list[str] = []
    for paragraph in value.split('\n'):
        if paragraph == '':
            lines.append('')
            continue
        current = ''
        for char in paragraph:
            candidate = current + char
            if current and _text_size(draw, candidate, font)[0] > max_width:
                lines.append(current)
                current = char
            else:
                current = candidate
        if current:
            lines.append(current)
    if max_lines is not None and len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and _text_size(draw, last + '…', font)[0] > max_width:
            last = last[:-1]
        lines[-1] = last + '…'
    return lines or ['']


def _fit_text(draw: ImageDraw.ImageDraw, text, font, max_width: int) -> str:
    value = str(text or '')
    if _text_size(draw, value, font)[0] <= max_width:
        return value
    while value and _text_size(draw, value + '…', font)[0] > max_width:
        value = value[:-1]
    return value + '…' if value else '…'


def _draw_wrapped(
    draw: ImageDraw.ImageDraw,
    text: str,
    x: int,
    y: int,
    font,
    fill,
    max_width: int,
    line_height: int,
    max_lines: int | None = None,
) -> int:
    for line in _wrap_text(draw, text, font, max_width, max_lines=max_lines):
        _draw_text(draw, x, y, line, font, fill)
        y += line_height
    return y


def _draw_panel(draw: ImageDraw.ImageDraw, x: int, y: int, width: int, height: int, fill=CARD_BG):
    draw.rounded_rectangle((x, y, x + width, y + height), radius=14, fill=fill, outline=CARD_BORDER, width=1)


def _draw_chips(
    draw: ImageDraw.ImageDraw,
    items: list,
    x: int,
    y: int,
    max_width: int,
    font,
    fill=CHIP_BG,
    text_fill=CHIP_TEXT,
    padding_x: int = 10,
    padding_y: int = 5,
    gap: int = 6,
    row_gap: int = 6,
) -> int:
    values = [str(item) for item in (items or []) if str(item)]
    if not values:
        return y
    text_height = max(_text_size(draw, value, font)[1] for value in values)
    chip_height = text_height + padding_y * 2
    row_x = x
    row_y = y
    for value in values:
        text_width, _height = _text_size(draw, value, font)
        chip_width = text_width + padding_x * 2
        if row_x > x and row_x + chip_width > x + max_width:
            row_x = x
            row_y += chip_height + row_gap
        draw.rounded_rectangle(
            (row_x, row_y, row_x + chip_width, row_y + chip_height),
            radius=chip_height // 2,
            fill=fill,
        )
        _draw_text(draw, row_x + padding_x, row_y + padding_y, value, font, text_fill)
        row_x += chip_width + gap
    return row_y + chip_height


def _chips_height(
    draw: ImageDraw.ImageDraw,
    items: list,
    max_width: int,
    font,
    padding_x: int = 10,
    padding_y: int = 5,
    gap: int = 6,
    row_gap: int = 6,
) -> int:
    values = [str(item) for item in (items or []) if str(item)]
    if not values:
        return 0
    text_height = max(_text_size(draw, value, font)[1] for value in values)
    chip_height = text_height + padding_y * 2
    row_x = 0
    rows = 1
    for value in values:
        chip_width = _text_size(draw, value, font)[0] + padding_x * 2
        if row_x > 0 and row_x + chip_width > max_width:
            rows += 1
            row_x = 0
        row_x += chip_width + gap
    return rows * chip_height + (rows - 1) * row_gap


def _rounded_avatar(avatar: Image.Image, size: int, radius: int = 8) -> Image.Image:
    width, height = avatar.size
    side = min(width, height)
    left = (width - side) // 2
    top = (height - side) // 2
    crop = avatar.crop((left, top, left + side, top + side))
    thumb = crop.resize((size, size), Image.Resampling.LANCZOS).convert('RGBA')
    mask = Image.new('L', (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    thumb.putalpha(ImageChops.multiply(thumb.getchannel('A'), mask))
    return thumb


def _paste_avatar(canvas: Image.Image, draw: ImageDraw.ImageDraw, avatar, x: int, y: int, size: int, radius: int = 8):
    if avatar is not None:
        thumb = _rounded_avatar(avatar, size, radius=radius)
        canvas.paste(thumb, (x, y), thumb)
        return
    draw.rounded_rectangle((x, y, x + size, y + size), radius=radius, fill=(214, 220, 228))
    head = max(5, int(size * 0.28))
    center_x = x + size // 2
    head_top = y + int(size * 0.18)
    draw.ellipse((center_x - head // 2, head_top, center_x + head // 2, head_top + head), fill=(150, 159, 172))
    draw.rounded_rectangle(
        (x + int(size * 0.22), y + int(size * 0.58), x + int(size * 0.78), y + int(size * 0.9)),
        radius=max(3, size // 5),
        fill=(150, 159, 172),
    )


def _load_avatar_icon(char_id: str, avatar_icon_dir: str):
    """加载单个官方方形头像；单独成函数便于测试替换，避免测试触发网络下载。"""
    return image.load_avatar_icon(char_id, avatar_icon_dir, True)


def _load_avatar_icons(items: list, avatar_icon_dir: str | None) -> dict:
    if not avatar_icon_dir:
        return {}
    char_ids: list[str] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        char_id = str(item.get('char_id') or '').strip()
        if char_id and char_id not in char_ids:
            char_ids.append(char_id)
    if not char_ids:
        return {}

    def load(char_id: str):
        try:
            return char_id, _load_avatar_icon(char_id, avatar_icon_dir)
        except Exception:
            return char_id, None

    result = {}
    if len(char_ids) == 1:
        char_id, icon = load(char_ids[0])
        if icon is not None:
            result[char_id] = icon
        return result
    with ThreadPoolExecutor(max_workers=min(8, len(char_ids))) as executor:
        for char_id, icon in executor.map(load, char_ids):
            if icon is not None:
                result[char_id] = icon
    return result


def _draw_dark_header(draw: ImageDraw.ImageDraw, title: str, subtitle: str = '', height: int = 76) -> int:
    draw.rounded_rectangle((MARGIN, MARGIN, WIDTH - MARGIN, MARGIN + height), radius=16, fill=HEADER_BG)
    title_font = image.load_single_font(25, True)
    _draw_text(draw, MARGIN + 24, MARGIN + 16, title, title_font, HEADER_TEXT)
    if subtitle:
        subtitle_font = image.load_single_font(14, False)
        _draw_text(draw, MARGIN + 24, MARGIN + 50, subtitle, subtitle_font, HEADER_MUTED)
    return MARGIN + height + 16


def _stats_tile(draw: ImageDraw.ImageDraw, x: int, y: int, width: int, height: int, label: str, value: str):
    draw.rounded_rectangle((x, y, x + width, y + height), radius=12, fill=CHIP_BG)
    label_font = image.load_font(13)
    value_font = image.load_single_font(21, True)
    _draw_text(draw, x + 14, y + 8, label, label_font, MUTED)
    _draw_text(draw, x + 14, y + 28, value, value_font, TEXT)


def _format_stat_value(value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number.is_integer():
        return str(int(number))
    return f'{number:g}'


def _operator_branch(operator: dict) -> str:
    return str(operator.get('sub_profession') or '').strip()


def render_operator_profile(
    operator: dict,
    avatar_icon_dir: str | None = None,
) -> bytes | None:
    """渲染干员档案卡（基础信息、满级属性、特性、天赋与技能摘要）。"""
    if not _fonts_available() or not isinstance(operator, dict):
        return None
    canvas, draw = _new_canvas()
    avatar_map = _load_avatar_icons([operator], avatar_icon_dir)
    avatar = avatar_map.get(str(operator.get('char_id') or ''))

    header_height = 152
    draw.rounded_rectangle((MARGIN, MARGIN, WIDTH - MARGIN, MARGIN + header_height), radius=16, fill=HEADER_BG)
    _paste_avatar(canvas, draw, avatar, MARGIN + 24, MARGIN + 21, 110, radius=14)

    x = MARGIN + 152
    max_text_width = WIDTH - MARGIN - 24 - x
    rarity = int(operator.get('rarity') or 0)
    name = str(operator.get('name') or operator.get('char_id') or '未知')
    name_font = image.load_single_font(30, True)
    _draw_text(draw, x, MARGIN + 22, _fit_text(draw, name, name_font, max_text_width), name_font, HEADER_TEXT)
    stars = '★' * rarity
    if stars:
        stars_font = image.load_single_font(20, True)
        _draw_text(draw, x, MARGIN + 62, stars, stars_font, (246, 196, 86))
    meta_bits = []
    if operator.get('profession'):
        meta_bits.append(f'职业：{operator["profession"]}')
    branch = _operator_branch(operator)
    if branch:
        meta_bits.append(f'分支：{branch}')
    if operator.get('position'):
        meta_bits.append(str(operator['position']))
    if operator.get('camp'):
        meta_bits.append(f'阵营：{operator["camp"]}')
    meta_font = image.load_font(14)
    meta_text = ' · '.join(meta_bits)
    lines = _wrap_text(draw, meta_text, meta_font, max_text_width, max_lines=2)
    meta_y = MARGIN + 94
    for line in lines:
        _draw_text(draw, x, meta_y, line, meta_font, HEADER_MUTED)
        meta_y += 20

    y = MARGIN + header_height + 16
    stats = operator.get('stats') if isinstance(operator.get('stats'), dict) else {}
    if stats:
        panel_height = 122
        _draw_panel(draw, MARGIN, y, INNER_WIDTH, panel_height)
        heading_font = image.load_single_font(16, True)
        max_level = stats.get('max_level')
        heading = '满级属性'
        if max_level:
            heading += f'（Lv.{max_level}）'
        _draw_text(draw, MARGIN + 20, y + 14, heading, heading_font, TEXT)
        stat_items = [
            ('生命', _format_stat_value(stats.get('hp', 0))),
            ('攻击', _format_stat_value(stats.get('atk', 0))),
            ('防御', _format_stat_value(stats.get('def', 0))),
            ('法抗', _format_stat_value(stats.get('res', 0))),
            ('部署费用', _format_stat_value(stats.get('cost', 0))),
            ('阻挡', _format_stat_value(stats.get('block', 0))),
        ]
        tile_gap = 8
        tile_width = (INNER_WIDTH - 40 - tile_gap * 5) // 6
        tile_y = y + 46
        tile_x = MARGIN + 20
        for label, value in stat_items:
            _stats_tile(draw, tile_x, tile_y, tile_width, 60, label, value)
            tile_x += tile_width + tile_gap
        y += panel_height + 12

    trait = str(operator.get('trait') or '').strip()
    if trait:
        body_font = image.load_font(15)
        lines = _wrap_text(draw, trait, body_font, INNER_WIDTH - 40)
        panel_height = 50 + len(lines) * 22 + 14
        _draw_panel(draw, MARGIN, y, INNER_WIDTH, panel_height)
        _draw_text(draw, MARGIN + 20, y + 14, '特性', image.load_single_font(16, True), TEXT)
        _draw_wrapped(draw, trait, MARGIN + 20, y + 44, body_font, MUTED, INNER_WIDTH - 40, 22)
        y += panel_height + 12

    talents = [item for item in (operator.get('talents') or []) if isinstance(item, dict)]
    if talents:
        title_font = image.load_single_font(16, True)
        name_font = image.load_single_font(15, True)
        desc_font = image.load_font(14)
        block_layouts = []
        total_height = 46
        for index, talent in enumerate(talents, start=1):
            title = f'{index}. {talent.get("name") or "天赋"}'
            desc_lines = _wrap_text(
                draw,
                talent.get('description') or '无描述',
                desc_font,
                INNER_WIDTH - 40,
                max_lines=2,
            )
            block_height = 24 + len(desc_lines) * 20 + 6
            block_layouts.append((title, desc_lines))
            total_height += block_height
        panel_height = total_height + 10
        _draw_panel(draw, MARGIN, y, INNER_WIDTH, panel_height)
        _draw_text(draw, MARGIN + 20, y + 14, '天赋', title_font, TEXT)
        cursor = y + 46
        for title, desc_lines in block_layouts:
            _draw_text(draw, MARGIN + 20, cursor, title, name_font, TEXT)
            cursor += 24
            for line in desc_lines:
                _draw_text(draw, MARGIN + 34, cursor, line, desc_font, MUTED)
                cursor += 20
            cursor += 6
        y += panel_height + 12

    skills = [item for item in (operator.get('skills') or []) if isinstance(item, dict)]
    if skills:
        title_font = image.load_single_font(16, True)
        name_font = image.load_single_font(15, True)
        desc_font = image.load_font(14)
        skill_layouts = []
        total_height = 46
        for index, skill in enumerate(skills, start=1):
            bits = []
            if skill.get('sp_cost'):
                bits.append(f'消耗 {_format_stat_value(skill["sp_cost"])}')
            if skill.get('init_sp'):
                bits.append(f'初始 {_format_stat_value(skill["init_sp"])}')
            duration = skill.get('duration') or 0
            if duration:
                bits.append(f'持续 {_format_stat_value(duration)} 秒')
            name_text = f'{index}. {skill.get("name") or "技能"}'
            if bits:
                name_text += f'（{" · ".join(bits)}）'
            name_lines = _wrap_text(draw, name_text, name_font, INNER_WIDTH - 40, max_lines=2)
            desc_lines = _wrap_text(
                draw,
                skill.get('description') or '无描述',
                desc_font,
                INNER_WIDTH - 40,
                max_lines=3,
            )
            block_height = len(name_lines) * 22 + 4 + len(desc_lines) * 20 + 8
            skill_layouts.append((name_lines, desc_lines))
            total_height += block_height
        panel_height = total_height + 10
        _draw_panel(draw, MARGIN, y, INNER_WIDTH, panel_height)
        _draw_text(draw, MARGIN + 20, y + 14, '技能', title_font, TEXT)
        cursor = y + 46
        for name_lines, desc_lines in skill_layouts:
            for line in name_lines:
                _draw_text(draw, MARGIN + 20, cursor, line, name_font, TEXT)
                cursor += 22
            cursor += 4
            for line in desc_lines:
                _draw_text(draw, MARGIN + 34, cursor, line, desc_font, MUTED)
                cursor += 20
            cursor += 8
        y += panel_height + 12

    if operator.get('obtain') or operator.get('recruit') is not None:
        meta_font = image.load_font(14)
        bits = []
        if operator.get('obtain'):
            bits.append(f'获取：{operator["obtain"]}')
        bits.append('公开招募可出' if operator.get('recruit') else '公开招募不可出')
        footer = ' · '.join(bits)
        lines = _wrap_text(draw, footer, meta_font, INNER_WIDTH - 40, max_lines=2)
        panel_height = 28 + len(lines) * 20
        _draw_panel(draw, MARGIN, y, INNER_WIDTH, panel_height, fill=(250, 251, 252))
        cursor = y + 14
        for line in lines:
            _draw_text(draw, MARGIN + 20, cursor, line, meta_font, MUTED)
            cursor += 20
        y += panel_height + 12

    return _finish(canvas, y)


def _material_cost_list(costs) -> list[dict]:
    result = []
    for cost in costs or []:
        if not isinstance(cost, dict):
            continue
        name = str(cost.get('name') or '').strip()
        if not name:
            continue
        try:
            count = int(cost.get('count') or 0)
        except (TypeError, ValueError):
            count = 0
        result.append({
            'name': name,
            'count': count,
            'icon_id': str(cost.get('icon_id') or '').strip(),
        })
    return result


def _material_groups(operator: dict) -> list[tuple[str, list[dict]]]:
    groups: list[tuple[str, list[dict]]] = []
    materials = operator.get('materials') if isinstance(operator.get('materials'), dict) else {}
    elites = [entry for entry in (materials.get('elite') or []) if isinstance(entry, dict)]
    if elites:
        for entry in elites:
            groups.append((entry.get('label') or '精英化', _material_cost_list(entry.get('costs'))))
    else:
        groups.append(('精英化', []))
    groups.append(('技能 1→7 级', _material_cost_list(materials.get('skill_levels'))))
    return groups


def _material_mastery_blocks(operator: dict) -> list[tuple[str, list[tuple[str, list[dict]]]]]:
    labels = ('专精一', '专精二', '专精三')
    blocks = []
    for index, skill in enumerate(operator.get('skills') or [], start=1):
        if not isinstance(skill, dict):
            continue
        stages = []
        for stage_index, costs in enumerate((skill.get('mastery') or [])[:3]):
            items = _material_cost_list(costs)
            if items:
                stages.append((labels[stage_index], items))
        if stages:
            blocks.append((f'技能{index} {skill.get("name", "")}', stages))
    return blocks


def _load_material_icon(icon_id: str, material_icon_dir: str):
    """加载单个材料图标；单独成函数便于测试替换，避免测试触发网络下载。"""
    return image.load_material_icon(icon_id, material_icon_dir, True)


def _load_material_icons(costs: list[dict], material_icon_dir: str | None) -> dict:
    if not material_icon_dir:
        return {}
    icon_ids: list[str] = []
    for cost in costs or []:
        icon_id = str(cost.get('icon_id') or '').strip()
        if icon_id and icon_id not in icon_ids:
            icon_ids.append(icon_id)
    if not icon_ids:
        return {}

    def load(icon_id: str):
        try:
            return icon_id, _load_material_icon(icon_id, material_icon_dir)
        except Exception:
            return icon_id, None

    if len(icon_ids) == 1:
        icon_id, icon = load(icon_ids[0])
        return {icon_id: icon} if icon is not None else {}
    result = {}
    with ThreadPoolExecutor(max_workers=min(6, len(icon_ids))) as executor:
        for icon_id, icon in executor.map(load, icon_ids):
            if icon is not None:
                result[icon_id] = icon
    return result


_MATERIAL_CHIP_HEIGHT = 40
_MATERIAL_ICON_SIZE = 28
_MATERIAL_CHIP_PAD = 6
_MATERIAL_CHIP_GAP = 8


def _material_chip_width(draw: ImageDraw.ImageDraw, cost: dict, font) -> int:
    text = f'{cost.get("name", "")}×{cost.get("count", 0)}'
    text_width, _height = _text_size(draw, text, font)
    return _MATERIAL_CHIP_PAD + _MATERIAL_ICON_SIZE + 6 + text_width + 10


def _material_chips_height(draw: ImageDraw.ImageDraw, costs: list[dict], max_width: int, font) -> int:
    if not costs:
        return 0
    row_x = 0
    rows = 1
    for cost in costs:
        chip_width = _material_chip_width(draw, cost, font)
        if row_x > 0 and row_x + chip_width > max_width:
            rows += 1
            row_x = 0
        row_x += chip_width + _MATERIAL_CHIP_GAP
    return rows * _MATERIAL_CHIP_HEIGHT + (rows - 1) * _MATERIAL_CHIP_GAP


def _draw_material_chips(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    costs: list[dict],
    icons: dict,
    x: int,
    y: int,
    max_width: int,
    font,
) -> int:
    row_x = x
    row_y = y
    icon_y_offset = (_MATERIAL_CHIP_HEIGHT - _MATERIAL_ICON_SIZE) // 2
    for cost in costs:
        chip_width = _material_chip_width(draw, cost, font)
        if row_x > x and row_x + chip_width > x + max_width:
            row_x = x
            row_y += _MATERIAL_CHIP_HEIGHT + _MATERIAL_CHIP_GAP
        draw.rounded_rectangle(
            (row_x, row_y, row_x + chip_width, row_y + _MATERIAL_CHIP_HEIGHT),
            radius=_MATERIAL_CHIP_HEIGHT // 2,
            fill=CHIP_BG,
        )
        icon_x = row_x + _MATERIAL_CHIP_PAD
        icon_y = row_y + icon_y_offset
        icon = icons.get(str(cost.get('icon_id') or ''))
        if icon is not None:
            thumb = _rounded_avatar(icon, _MATERIAL_ICON_SIZE, radius=6)
            canvas.paste(thumb, (icon_x, icon_y), thumb)
        else:
            draw.rounded_rectangle(
                (icon_x, icon_y, icon_x + _MATERIAL_ICON_SIZE, icon_y + _MATERIAL_ICON_SIZE),
                radius=6,
                fill=(214, 220, 228),
            )
            char = str(cost.get('name') or '?')[:1] or '?'
            char_font = image.load_single_font(13, True)
            char_width, char_height = _text_size(draw, char, char_font)
            _draw_text(
                draw,
                icon_x + (_MATERIAL_ICON_SIZE - char_width) // 2,
                icon_y + (_MATERIAL_ICON_SIZE - char_height) // 2,
                char,
                char_font,
                (90, 98, 110),
            )
        text = f'{cost.get("name", "")}×{cost.get("count", 0)}'
        _text_width, text_height = _text_size(draw, text, font)
        _draw_text(
            draw,
            icon_x + _MATERIAL_ICON_SIZE + 6,
            row_y + (_MATERIAL_CHIP_HEIGHT - text_height) // 2,
            text,
            font,
            CHIP_TEXT,
        )
        row_x += chip_width + _MATERIAL_CHIP_GAP
    return row_y + _MATERIAL_CHIP_HEIGHT


def render_operator_materials(
    operator: dict,
    avatar_icon_dir: str | None = None,
    material_icon_dir: str | None = None,
) -> bytes | None:
    """渲染干员培养材料清单卡（含干员头像与材料图标）。"""
    if not _fonts_available() or not isinstance(operator, dict):
        return None
    canvas, draw = _new_canvas()
    avatar_map = _load_avatar_icons([operator], avatar_icon_dir)
    avatar = avatar_map.get(str(operator.get('char_id') or ''))

    header_height = 118
    draw.rounded_rectangle((MARGIN, MARGIN, WIDTH - MARGIN, MARGIN + header_height), radius=16, fill=HEADER_BG)
    _paste_avatar(canvas, draw, avatar, MARGIN + 24, MARGIN + 19, 80, radius=12)
    header_x = MARGIN + 124
    max_header_width = WIDTH - MARGIN - 24 - header_x
    title_font = image.load_single_font(25, True)
    title = f'{operator.get("name", "")} · 培养材料'
    title_text = _fit_text(draw, title, title_font, max_header_width)
    _draw_text(draw, header_x, MARGIN + 22, title_text, title_font, HEADER_TEXT)
    rarity = int(operator.get('rarity') or 0)
    stars = '★' * rarity
    branch = _operator_branch(operator)
    subtitle_bits = [stars]
    if branch:
        subtitle_bits.append(f'分支：{branch}')
    subtitle = ' · '.join(bit for bit in subtitle_bits if bit)
    subtitle_font = image.load_font(15)
    _draw_wrapped(
        draw,
        subtitle,
        header_x,
        MARGIN + 62,
        subtitle_font,
        HEADER_MUTED,
        max_header_width,
        21,
        max_lines=2,
    )
    y = MARGIN + header_height + 16

    groups = _material_groups(operator)
    mastery_blocks = _material_mastery_blocks(operator)
    all_costs: list[dict] = []
    for _label, costs in groups:
        all_costs.extend(costs)
    for _title, stages in mastery_blocks:
        for _stage_label, costs in stages:
            all_costs.extend(costs)
    material_icons = _load_material_icons(all_costs, material_icon_dir)

    group_title_font = image.load_single_font(16, True)
    chip_font = image.load_font(14)
    group_heights = []
    for _label, costs in groups:
        if costs:
            group_heights.append(_material_chips_height(draw, costs, INNER_WIDTH - 40, chip_font))
        else:
            group_heights.append(22)
    panel_height = 16 + sum(28 + height + 12 for height in group_heights) + 2
    _draw_panel(draw, MARGIN, y, INNER_WIDTH, panel_height)
    cursor = y + 14
    for index, (label, costs) in enumerate(groups):
        block_height = group_heights[index]
        _draw_text(draw, MARGIN + 20, cursor, label, group_title_font, TEXT)
        cursor += 28
        if costs:
            _draw_material_chips(
                canvas,
                draw,
                costs,
                material_icons,
                MARGIN + 20,
                cursor,
                INNER_WIDTH - 40,
                chip_font,
            )
        else:
            _draw_text(draw, MARGIN + 20, cursor + 2, '无', chip_font, MUTED)
        cursor += block_height + 12
    y += panel_height + 12

    if mastery_blocks:
        _draw_panel(draw, MARGIN, y, INNER_WIDTH, 60)
        _draw_text(draw, MARGIN + 20, y + 16, '技能专精', group_title_font, TEXT)
        y += 60
        for title, stages in mastery_blocks:
            stage_heights = []
            for _stage_label, costs in stages:
                chips_h = _material_chips_height(draw, costs, INNER_WIDTH - 24 - 64 - 20, chip_font)
                stage_heights.append(max(_MATERIAL_CHIP_HEIGHT, chips_h) + 8)
            block_height = 54 + sum(stage_heights)
            _draw_panel(draw, MARGIN, y, INNER_WIDTH, block_height, fill=(250, 251, 252))
            title_font_local = image.load_single_font(15, True)
            _draw_text(draw, MARGIN + 20, y + 14, title, title_font_local, TEXT)
            cursor = y + 44
            label_font = image.load_font(14)
            for stage_index, (stage_label, costs) in enumerate(stages):
                stage_height = stage_heights[stage_index]
                _draw_text(draw, MARGIN + 24, cursor + 11, stage_label, label_font, MUTED)
                _draw_material_chips(
                    canvas,
                    draw,
                    costs,
                    material_icons,
                    MARGIN + 24 + 64,
                    cursor,
                    INNER_WIDTH - 24 - 64 - 20,
                    chip_font,
                )
                cursor += stage_height
            y += block_height + 8
        y += 4
    else:
        panel_height = 60
        _draw_panel(draw, MARGIN, y, INNER_WIDTH, panel_height)
        _draw_text(draw, MARGIN + 20, y + 16, '技能专精：无', group_title_font, TEXT)
        y += panel_height + 12

    return _finish(canvas, y)


def render_recruit_result(result: dict) -> bytes | None:
    """渲染公招标签计算结果图（标签、必出星级、按星级分组的可能干员）。"""
    if not _fonts_available() or not isinstance(result, dict):
        return None
    canvas, draw = _new_canvas()
    tags = [str(tag) for tag in (result.get('tags') or []) if str(tag)]
    matched = result.get('matched') or []
    by_rarity = result.get('by_rarity') or {}

    tag_font = image.load_single_font(18, True)
    tags_text = '、'.join(tags)
    tag_lines = _wrap_text(draw, f'标签：{tags_text}', tag_font, INNER_WIDTH - 48, max_lines=2)
    header_height = 34 + len(tag_lines) * 26 + 20
    draw.rounded_rectangle((MARGIN, MARGIN, WIDTH - MARGIN, MARGIN + header_height), radius=16, fill=HEADER_BG)
    title_font = image.load_single_font(25, True)
    _draw_text(draw, MARGIN + 24, MARGIN + 16, '公招计算', title_font, HEADER_TEXT)
    cursor = MARGIN + 56
    for line in tag_lines:
        _draw_text(draw, MARGIN + 24, cursor, line, tag_font, HEADER_TEXT)
        cursor += 26
    y = MARGIN + header_height + 16

    if not matched:
        panel_height = 72
        _draw_panel(draw, MARGIN, y, INNER_WIDTH, panel_height)
        message = '没有同时满足这些标签的公招干员（标签可能互相排斥）'
        _draw_wrapped(draw, message, MARGIN + 20, y + 22, image.load_font(16), TEXT, INNER_WIDTH - 40, 24)
        return _finish(canvas, y + panel_height + 12)

    rarities = sorted(by_rarity)
    lowest = rarities[0]
    summary_bits = []
    if lowest >= 6:
        summary_bits.append('必出 6★ 干员')
    elif lowest >= 5:
        summary_bits.append('必出 5★ 或以上干员')
    elif lowest >= 4:
        summary_bits.append('必出 4★ 或以上干员')
    if rarities[0] == rarities[-1]:
        summary_bits.append(f'可能星级：{rarities[0]}★（共 {len(matched)} 名）')
    else:
        summary_bits.append(f'可能星级：{rarities[0]}★ ~ {rarities[-1]}★（共 {len(matched)} 名）')

    summary_text = ' · '.join(summary_bits)
    summary_font = image.load_single_font(17, True)
    summary_lines = _wrap_text(draw, summary_text, summary_font, INNER_WIDTH - 40, max_lines=2)
    panel_height = 30 + len(summary_lines) * 24
    _draw_panel(draw, MARGIN, y, INNER_WIDTH, panel_height, fill=ACCENT_TINT)
    cursor = y + 15
    for line in summary_lines:
        _draw_text(draw, MARGIN + 20, cursor, line, summary_font, ACCENT)
        cursor += 24
    y += panel_height + 14

    name_font = image.load_font(15)
    for rarity in sorted(by_rarity, reverse=True):
        items = [operator.get('name') or operator.get('char_id') or '' for operator in by_rarity[rarity]]
        badge_font = image.load_single_font(16, True)
        badge_text = f'{rarity}★'
        badge_width, badge_height = _text_size(draw, badge_text, badge_font)
        badge_w = badge_width + 24
        x = MARGIN
        color = RARITY_COLORS.get(rarity, (120, 128, 140))
        draw.rounded_rectangle((x, y, x + badge_w, y + 30), radius=15, fill=color)
        _draw_text(draw, x + 12, y + (30 - badge_height) // 2, badge_text, badge_font, (255, 255, 255))
        _draw_text(draw, x + badge_w + 10, y + 5, f'共 {len(items)} 名', image.load_font(14), MUTED)
        y += 40
        start_y = y
        # 先按全部条目计算所需高度，再绘制面板背景
        placeholder_draw = ImageDraw.Draw(Image.new('RGB', (1, 1)))
        temp_y = start_y
        row_x = MARGIN + 16
        max_width = INNER_WIDTH - 32
        text_height = max([_text_size(placeholder_draw, str(item), name_font)[1] for item in items] or [0])
        chip_height = text_height + 12
        chip_lines = []
        for item in items:
            text_width = _text_size(placeholder_draw, str(item), name_font)[0]
            chip_width = text_width + 20
            if row_x > MARGIN + 16 and row_x + chip_width > MARGIN + 16 + max_width:
                row_x = MARGIN + 16
                temp_y += chip_height + 8
            chip_lines.append((item, row_x, temp_y, chip_width))
            row_x += chip_width + 8
        panel_height = (temp_y + chip_height) - start_y + 28
        _draw_panel(draw, MARGIN, start_y, INNER_WIDTH, panel_height)
        for item, chip_x, chip_y, chip_width in chip_lines:
            draw.rounded_rectangle(
                (chip_x, chip_y + 10, chip_x + chip_width, chip_y + 10 + chip_height),
                radius=chip_height // 2,
                fill=RARITY_TINTS.get(rarity, CHIP_BG),
            )
            _draw_text(draw, chip_x + 10, chip_y + 16, str(item), name_font, TEXT)
        y = start_y + panel_height + 14

    return _finish(canvas, y)


def render_box(box: list[dict], avatar_icon_dir: str | None = None) -> bytes | None:
    """渲染干员 Box 收集图：单个图片内按星级排布所有已获得干员头像。"""
    if not _fonts_available() or not box:
        return None
    rows = [row for row in box if isinstance(row, dict)]
    if not rows:
        return None
    canvas, draw = _new_canvas()
    avatar_map = _load_avatar_icons(rows, avatar_icon_dir)
    rarity_counts = {}
    for row in rows:
        rarity = int(row.get('rarity') or 0)
        rarity_counts[rarity] = rarity_counts.get(rarity, 0) + 1
    summary = ' · '.join(f'{rarity}★ {rarity_counts[rarity]}' for rarity in sorted(rarity_counts, reverse=True))
    subtitle = f'已获得 {len(rows)} 名干员' + (f' · {summary}' if summary else '')
    y = _draw_dark_header(draw, '干员 Box', subtitle)

    name_font = image.load_single_font(14, False)
    count_font = image.load_single_font(13, True)
    gap = 8
    columns = 8
    card_width = (INNER_WIDTH - gap * (columns - 1)) // columns
    card_height = 108
    avatar_size = 64
    for rarity in (6, 5, 4, 3):
        items = [row for row in rows if int(row.get('rarity') or 0) == rarity]
        if not items:
            continue
        color = RARITY_COLORS.get(rarity, (120, 128, 140))
        badge_font = image.load_single_font(16, True)
        badge_text = f'{rarity}★'
        badge_width, badge_height = _text_size(draw, badge_text, badge_font)
        badge_w = badge_width + 24
        draw.rounded_rectangle((MARGIN, y, MARGIN + badge_w, y + 30), radius=15, fill=color)
        _draw_text(draw, MARGIN + 12, y + (30 - badge_height) // 2, badge_text, badge_font, (255, 255, 255))
        _draw_text(draw, MARGIN + badge_w + 10, y + 5, f'共 {len(items)} 名', image.load_font(14), MUTED)
        y += 40
        for index, row in enumerate(items):
            column = index % columns
            row_index = index // columns
            card_x = MARGIN + column * (card_width + gap)
            card_y = y + row_index * (card_height + gap)
            draw.rounded_rectangle(
                (card_x, card_y, card_x + card_width, card_y + card_height),
                radius=12,
                fill=RARITY_TINTS.get(rarity, CARD_BG),
                outline=CARD_BORDER,
                width=1,
            )
            avatar = avatar_map.get(str(row.get('char_id') or ''))
            avatar_x = card_x + (card_width - avatar_size) // 2
            _paste_avatar(canvas, draw, avatar, avatar_x, card_y + 10, avatar_size, radius=10)
            count = int(row.get('count') or 0)
            if count > 1:
                count_text = f'×{count}'
                count_width, count_height = _text_size(draw, count_text, count_font)
                badge_w = count_width + 12
                badge_x = card_x + card_width - badge_w - 4
                badge_y = card_y + 4
                draw.rounded_rectangle(
                    (badge_x, badge_y, badge_x + badge_w, badge_y + count_height + 8),
                    radius=(count_height + 8) // 2,
                    fill=(255, 255, 255),
                    outline=color,
                    width=1,
                )
                _draw_text(draw, badge_x + 6, badge_y + 4, count_text, count_font, color)
            name = _fit_text(draw, row.get('name') or row.get('char_id') or '未知', name_font, card_width - 12)
            name_width, name_height = _text_size(draw, name, name_font)
            _draw_text(
                draw,
                card_x + (card_width - name_width) // 2,
                card_y + card_height - name_height - 9,
                name,
                name_font,
                TEXT,
            )
        grid_rows = (len(items) + columns - 1) // columns
        y += grid_rows * (card_height + gap) + 14

    return _finish(canvas, y)


def render_history(
    records: list[dict],
    total_draws: int,
    avatar_icon_dir: str | None = None,
) -> bytes | None:
    """渲染最近抽卡记录表格图（单图排版多条记录与干员头像）。"""
    if not _fonts_available() or not records:
        return None
    rows = [record for record in records if isinstance(record, dict)]
    if not rows:
        return None
    canvas, draw = _new_canvas()
    avatar_map = _load_avatar_icons(rows, avatar_icon_dir)
    subtitle = f'累计 {total_draws} 抽 · 显示最近 {len(rows)} 条'
    y = _draw_dark_header(draw, '最近抽卡记录', subtitle)

    row_height = 44
    panel_top = y
    panel_height = 16 + row_height * len(rows) + 8
    _draw_panel(draw, MARGIN, panel_top, INNER_WIDTH, panel_height)
    time_font = image.load_font(13)
    index_font = image.load_font(13)
    rarity_font = image.load_single_font(14, True)
    name_font = image.load_single_font(15, True)
    pool_font = image.load_font(13)
    up_font = image.load_single_font(12, True)
    cursor = panel_top + 12
    for index, record in enumerate(rows, start=1):
        if index > 1:
            draw.line(
                (MARGIN + 16, cursor, WIDTH - MARGIN - 16, cursor),
                fill=(238, 241, 246),
                width=1,
            )
        center_y = cursor + row_height // 2
        _draw_text(draw, MARGIN + 16, center_y - 7, str(index), index_font, MUTED)
        time_text = time.strftime('%m-%d %H:%M', time.localtime(int(record.get('ts') or 0)))
        _time_width, time_height = _text_size(draw, time_text, time_font)
        _draw_text(draw, MARGIN + 44, center_y - time_height // 2, time_text, time_font, MUTED)

        rarity = int(record.get('rarity') or 0)
        rarity_text = f'{rarity}★'
        rarity_color = RARITY_COLORS.get(rarity, (120, 128, 140))
        _rarity_width, rarity_height = _text_size(draw, rarity_text, rarity_font)
        _draw_text(draw, MARGIN + 156, center_y - rarity_height // 2, rarity_text, rarity_font, rarity_color)

        avatar = avatar_map.get(str(record.get('char_id') or ''))
        _paste_avatar(canvas, draw, avatar, MARGIN + 196, center_y - 14, 28, radius=7)

        name = _fit_text(draw, record.get('name') or '未知', name_font, 150)
        name_width, name_height = _text_size(draw, name, name_font)
        name_x = MARGIN + 234
        _draw_text(draw, name_x, center_y - name_height // 2, name, name_font, TEXT)
        if record.get('is_up'):
            up_text = 'UP'
            up_width, up_height = _text_size(draw, up_text, up_font)
            badge_x = name_x + name_width + 8
            badge_y = center_y - (up_height + 8) // 2
            draw.rounded_rectangle(
                (badge_x, badge_y, badge_x + up_width + 12, badge_y + up_height + 8),
                radius=(up_height + 8) // 2,
                fill=(255, 236, 228),
            )
            _draw_text(draw, badge_x + 6, badge_y + 4, up_text, up_font, (190, 76, 34))

        pool_text = _fit_text(draw, record.get('pool_name') or '', pool_font, 190)
        pool_width, pool_height = _text_size(draw, pool_text, pool_font)
        _draw_text(
            draw,
            WIDTH - MARGIN - 18 - pool_width,
            center_y - pool_height // 2,
            pool_text,
            pool_font,
            MUTED,
        )
        cursor += row_height
    return _finish(canvas, panel_top + panel_height + 6)


def render_stats(
    stats: dict,
    pity_6: int,
    next_six_rate: float,
    pool_name: str = '',
) -> bytes | None:
    """渲染寻访统计图（星级分布、UP 数量、平均 6★ 间隔与当前保底）。"""
    if not _fonts_available() or not isinstance(stats, dict):
        return None
    canvas, draw = _new_canvas()
    total = int(stats.get('total') or 0)
    subtitle = f'累计寻访 {total} 抽' + (f' · 当前卡池：{pool_name}' if pool_name else '')
    y = _draw_dark_header(draw, '寻访统计', subtitle)
    by_rarity = stats.get('by_rarity') or {}
    counts = {rarity: int(by_rarity.get(rarity) or 0) for rarity in (6, 5, 4, 3)}

    card_gap = 12
    card_width = (INNER_WIDTH - card_gap * 3) // 4
    card_height = 86
    for index, rarity in enumerate((6, 5, 4, 3)):
        count = counts.get(rarity, 0)
        percent = (count / total * 100) if total else 0.0
        card_x = MARGIN + index * (card_width + card_gap)
        _draw_panel(draw, card_x, y, card_width, card_height, fill=RARITY_TINTS.get(rarity, CARD_BG))
        badge_font = image.load_single_font(16, True)
        color = RARITY_COLORS.get(rarity, (120, 128, 140))
        badge_text = f'{rarity}★'
        _draw_text(draw, card_x + 14, y + 12, badge_text, badge_font, color)
        value_font = image.load_single_font(24, True)
        value_text = f'{count}'
        _draw_text(draw, card_x + 14, y + 38, value_text, value_font, TEXT)
        percent_text = f'占比 {percent:.1f}%'
        percent_font = image.load_font(13)
        percent_width, _percent_height = _text_size(draw, percent_text, percent_font)
        _draw_text(
            draw,
            card_x + card_width - 14 - percent_width,
            y + 48,
            percent_text,
            percent_font,
            MUTED,
        )
    y += card_height + 14

    panel_height = 112
    _draw_panel(draw, MARGIN, y, INNER_WIDTH, panel_height)
    _draw_text(draw, MARGIN + 20, y + 14, '星级分布', image.load_single_font(16, True), TEXT)
    bar_x = MARGIN + 20
    bar_y = y + 48
    bar_width = INNER_WIDTH - 40
    bar_height = 20
    draw.rounded_rectangle((bar_x, bar_y, bar_x + bar_width, bar_y + bar_height), radius=10, fill=(234, 238, 244))
    if total > 0:
        cursor_x = bar_x
        for rarity in (6, 5, 4, 3):
            count = counts.get(rarity, 0)
            if count <= 0:
                continue
            segment_width = int(round(bar_width * count / total))
            if segment_width <= 0:
                continue
            draw.rounded_rectangle(
                (cursor_x, bar_y, cursor_x + segment_width, bar_y + bar_height),
                radius=min(10, segment_width // 2),
                fill=RARITY_COLORS.get(rarity, (120, 128, 140)),
            )
            cursor_x += segment_width
    legend_x = MARGIN + 20
    legend_font = image.load_font(13)
    for rarity in (6, 5, 4, 3):
        color = RARITY_COLORS.get(rarity, (120, 128, 140))
        draw.rounded_rectangle((legend_x, y + 82, legend_x + 12, y + 94), radius=3, fill=color)
        legend_text = f'{rarity}★ {counts.get(rarity, 0)}'
        _draw_text(draw, legend_x + 18, y + 80, legend_text, legend_font, MUTED)
        legend_x += 94
    y += panel_height + 14

    six_count = counts.get(6, 0)
    avg_interval = f'{total / six_count:.1f} 抽' if six_count > 0 else '-'
    up_count = int(stats.get('up_count') or 0)
    tiles = [
        ('平均 6★ 间隔', avg_interval),
        ('UP 干员', f'{up_count} 名'),
        ('当前保底', f'{int(pity_6)} 抽 · 下次 {next_six_rate:.0%}'),
    ]
    tile_gap = 12
    tile_width = (INNER_WIDTH - tile_gap * 2) // 3
    tile_height = 86
    for index, (label, value) in enumerate(tiles):
        tile_x = MARGIN + index * (tile_width + tile_gap)
        _draw_panel(draw, tile_x, y, tile_width, tile_height)
        label_font = image.load_font(14)
        value_font = image.load_single_font(20, True)
        _draw_text(draw, tile_x + 16, y + 14, label, label_font, MUTED)
        _draw_text(draw, tile_x + 16, y + 44, _fit_text(draw, value, value_font, tile_width - 32), value_font, TEXT)
    y += tile_height + 14
    return _finish(canvas, y)
