"""猜干员对比表格图片（KOOK / QQ 官方机器人交互消息使用）。"""

import io

from PIL import Image, ImageChops, ImageDraw

from . import image

_HEADERS = ('猜测', '星级', '伤害', '血量', '分支', '阵营', '位置')
_COLUMN_WIDTHS = (165, 90, 105, 105, 120, 125, 100)
_AVATAR_SIZE = 38
_AVATAR_RADIUS = 6
_AVATAR_GAP = 8
_GAP = 6
_PADDING_X = 10
_PADDING_Y = 8
_RADIUS = 8
_BG = (246, 247, 249)
_HEADER_BG = (47, 52, 61)
_HEADER_TEXT = (255, 255, 255)
_TEXT = (36, 41, 47)
_CELL_NEUTRAL = (217, 222, 229)
_CELL_GREEN = (188, 227, 194)
_CELL_RED = (246, 186, 189)
_MARK_GREEN = (32, 110, 52)
_MARK_RED = (160, 38, 46)


def _text_size(draw: ImageDraw.ImageDraw, text: str, font) -> tuple[int, int]:
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    return int(right - left), int(bottom - top)


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    value = str(text or '')
    if not value:
        return ['']
    lines: list[str] = []
    current = ''
    for char in value:
        candidate = current + char
        width, _height = _text_size(draw, candidate, font)
        if current and width > max_width:
            lines.append(current)
            current = char
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines or ['']


def _draw_mark(draw: ImageDraw.ImageDraw, x: int, y: int, matched: bool) -> None:
    color = _MARK_GREEN if matched else _MARK_RED
    if matched:
        draw.line(((x, y + 6), (x + 4, y + 10), (x + 12, y)), fill=color, width=2)
    else:
        draw.line(((x, y), (x + 10, y + 10)), fill=color, width=2)
        draw.line(((x + 10, y), (x, y + 10)), fill=color, width=2)


def _stat_int(operator: dict, key: str) -> int:
    stats = operator.get('stats') if isinstance(operator.get('stats'), dict) else {}
    try:
        return int(stats.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _numeric_cell(guessed_value: int, answer_value: int) -> dict:
    if guessed_value == answer_value:
        return {'text': str(guessed_value), 'matched': True}
    if guessed_value < answer_value:
        return {'text': f'{guessed_value} ↑', 'matched': False}
    return {'text': f'{guessed_value} ↓', 'matched': False}


def _cell_values(answer: dict, guessed: dict) -> list[dict]:
    exact_name = guessed.get('char_id') == answer.get('char_id')
    answer_rarity = int(answer.get('rarity') or 0)
    guessed_rarity = int(guessed.get('rarity') or 0)
    if guessed_rarity == answer_rarity:
        rarity_text = f'{guessed_rarity}★'
        rarity_match = True
    elif guessed_rarity > answer_rarity:
        rarity_text = f'{guessed_rarity}★ ↓'
        rarity_match = False
    else:
        rarity_text = f'{guessed_rarity}★ ↑'
        rarity_match = False

    def match_pair(guessed_value, answer_value) -> bool:
        guessed_text = str(guessed_value or '').strip()
        answer_text = str(answer_value or '').strip()
        return guessed_text == answer_text

    sub_profession = str(guessed.get('sub_profession') or '-')
    camp = str(guessed.get('camp') or '-')
    position = str(guessed.get('position') or '-')
    return [
        {
            'text': str(guessed.get('name') or guessed.get('char_id') or '未知'),
            'matched': exact_name,
            'neutral': not exact_name,
        },
        {'text': rarity_text, 'matched': rarity_match},
        _numeric_cell(_stat_int(guessed, 'atk'), _stat_int(answer, 'atk')),
        _numeric_cell(_stat_int(guessed, 'hp'), _stat_int(answer, 'hp')),
        {
            'text': sub_profession,
            'matched': match_pair(guessed.get('sub_profession'), answer.get('sub_profession')),
        },
        {'text': camp, 'matched': match_pair(guessed.get('camp'), answer.get('camp'))},
        {'text': position, 'matched': match_pair(guessed.get('position'), answer.get('position'))},
    ]


def _avatar_thumbnail(
    operator: dict,
    avatar_icon_dir: str | None,
    size: int,
) -> Image.Image | None:
    """加载干员方形头像并裁成圆角缩略图；缺少目录或加载失败时返回 None。"""
    if not avatar_icon_dir:
        return None
    char_id = str(operator.get('char_id') or '').strip()
    if not char_id:
        return None
    try:
        avatar = image.load_avatar_icon(char_id, avatar_icon_dir, True)
    except Exception:
        return None
    if avatar is None:
        return None
    width, height = avatar.size
    side = min(width, height)
    left = (width - side) // 2
    top = (height - side) // 2
    crop = avatar.crop((left, top, left + side, top + side))
    thumb = crop.resize((size, size), Image.Resampling.LANCZOS).convert('RGBA')
    mask = Image.new('L', (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=_AVATAR_RADIUS, fill=255)
    thumb.putalpha(ImageChops.multiply(thumb.getchannel('A'), mask))
    return thumb


def _draw_avatar_placeholder(draw: ImageDraw.ImageDraw, x: int, y: int, size: int) -> None:
    """没有可用头像时绘制简洁人形占位。"""
    draw.rounded_rectangle((x, y, x + size, y + size), radius=_AVATAR_RADIUS, fill=(214, 220, 228))
    head = max(6, int(size * 0.28))
    center_x = x + size // 2
    head_top = y + int(size * 0.18)
    draw.ellipse((center_x - head // 2, head_top, center_x + head // 2, head_top + head), fill=(150, 159, 172))
    body_top = y + int(size * 0.58)
    draw.rounded_rectangle(
        (x + int(size * 0.22), body_top, x + int(size * 0.78), y + int(size * 0.9)),
        radius=max(4, size // 5),
        fill=(150, 159, 172),
    )


def render_guess_table(
    answer: dict,
    guessed_operators: list[dict],
    avatar_icon_dir: str | None = None,
) -> bytes | None:
    """渲染猜干员历史猜测对比表 PNG；没有猜测记录或缺少中文字体时返回 None。"""
    rows = [item for item in (guessed_operators or []) if isinstance(item, dict)]
    if not rows:
        return None
    if image.find_font_path() is None:
        return None
    font_header = image.load_single_font(18, True)
    font_body = image.load_single_font(18, False)
    line_height = 23
    measure_canvas = Image.new('RGB', (1, 1), _BG)
    measure_draw = ImageDraw.Draw(measure_canvas)
    width = sum(_COLUMN_WIDTHS) + _GAP * (len(_COLUMN_WIDTHS) - 1) + 28
    header_height = 42

    row_layouts = []
    for operator in rows:
        cells = _cell_values(answer, operator)
        wrapped_cells = []
        max_lines = 1
        for index, cell in enumerate(cells):
            reserved = 14 if index > 0 else _AVATAR_SIZE + _AVATAR_GAP
            inner_width = _COLUMN_WIDTHS[index] - _PADDING_X * 2 - reserved
            lines = _wrap_text(measure_draw, cell['text'], font_body, max(20, inner_width))
            wrapped_cells.append(lines)
            max_lines = max(max_lines, len(lines))
        row_height = max(46, max_lines * line_height + _PADDING_Y * 2)
        row_layouts.append((cells, wrapped_cells, row_height, operator))

    height = 14 * 2 + header_height + _GAP + sum(layout[2] for layout in row_layouts) + _GAP * (len(rows) - 1)
    canvas = Image.new('RGB', (width, height), _BG)
    draw = ImageDraw.Draw(canvas)

    def draw_name_cell(x: int, y: int, cell_width: int, cell_height: int, lines: list[str], fill, avatar):
        draw.rounded_rectangle((x, y, x + cell_width, y + cell_height), radius=_RADIUS, fill=fill)
        avatar_x = x + _PADDING_X
        avatar_y = y + (cell_height - _AVATAR_SIZE) // 2
        if avatar is not None:
            canvas.paste(avatar, (avatar_x, avatar_y), avatar)
        else:
            _draw_avatar_placeholder(draw, avatar_x, avatar_y, _AVATAR_SIZE)
        text_x = avatar_x + _AVATAR_SIZE + _AVATAR_GAP
        total_height = len(lines) * line_height
        text_y = y + (cell_height - total_height) // 2 + 1
        for line in lines:
            draw.text((text_x, text_y), line, font=font_body, fill=_TEXT)
            text_y += line_height

    def draw_cell(x: int, y: int, cell_width: int, cell_height: int, lines: list[str], fill, matched=None):
        draw.rounded_rectangle((x, y, x + cell_width, y + cell_height), radius=_RADIUS, fill=fill)
        total_height = len(lines) * line_height
        text_y = y + (cell_height - total_height) // 2 + 1
        for line in lines:
            line_width, _line_height = _text_size(draw, line, font_body)
            text_x = x + max(_PADDING_X, (cell_width - line_width) // 2)
            if len(lines) == 1:
                text_x = x + (cell_width - line_width) // 2
            draw.text((text_x, text_y), line, font=font_body, fill=_TEXT)
            text_y += line_height
        if matched is not None:
            _draw_mark(draw, x + cell_width - 17, y + 5, matched)

    x_cursor = 14
    y_cursor = 14
    for index, header in enumerate(_HEADERS):
        cell_width = _COLUMN_WIDTHS[index]
        draw.rounded_rectangle(
            (x_cursor, y_cursor, x_cursor + cell_width, y_cursor + header_height),
            radius=_RADIUS,
            fill=_HEADER_BG,
        )
        text_width, text_height = _text_size(draw, header, font_header)
        draw.text(
            (x_cursor + (cell_width - text_width) // 2, y_cursor + (header_height - text_height) // 2 - 1),
            header,
            font=font_header,
            fill=_HEADER_TEXT,
        )
        x_cursor += cell_width + _GAP
    y_cursor += header_height + _GAP

    for cells, wrapped_cells, row_height, operator in row_layouts:
        avatar = _avatar_thumbnail(operator, avatar_icon_dir, _AVATAR_SIZE)
        x_cursor = 14
        for index, cell in enumerate(cells):
            cell_width = _COLUMN_WIDTHS[index]
            if cell.get('neutral'):
                fill = _CELL_NEUTRAL
            elif cell.get('matched'):
                fill = _CELL_GREEN
            else:
                fill = _CELL_RED
            if index == 0:
                draw_name_cell(
                    x_cursor,
                    y_cursor,
                    cell_width,
                    row_height,
                    wrapped_cells[index],
                    fill,
                    avatar,
                )
            else:
                draw_cell(
                    x_cursor,
                    y_cursor,
                    cell_width,
                    row_height,
                    wrapped_cells[index],
                    fill,
                    cell.get('matched'),
                )
            x_cursor += cell_width + _GAP
        y_cursor += row_height + _GAP

    output = io.BytesIO()
    canvas.save(output, format='PNG')
    return output.getvalue()
