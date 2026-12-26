"""干员相关卡片图片（card_image）测试：档案、材料、公招、Box、记录与统计。"""

import io
import time

import pytest
from PIL import Image

import OlivOSArknightsAssistant.card_image as card_image
import OlivOSArknightsAssistant.image as image
import OlivOSArknightsAssistant.operators as operators


def _require_font():
    if image.find_font_path() is None:
        pytest.skip('当前环境没有中文字体，无法绘制卡片图片')


def _assert_png(data, min_height=200):
    assert isinstance(data, bytes)
    assert data.startswith(b'\x89PNG')
    with Image.open(io.BytesIO(data)) as rendered:
        width, height = rendered.size
    assert width == card_image.WIDTH
    assert height >= min_height


def test_render_operator_profile_and_materials():
    _require_font()
    amiya = operators.find_operators('阿米娅')[0]
    calls = []

    def fake_load_avatar(char_id, avatar_icon_dir):
        calls.append((char_id, avatar_icon_dir))
        return Image.new('RGBA', (180, 180), (200, 40, 40, 255))

    original = card_image._load_avatar_icon
    card_image._load_avatar_icon = fake_load_avatar
    try:
        _assert_png(card_image.render_operator_profile(amiya, avatar_icon_dir='icons'))
    finally:
        card_image._load_avatar_icon = original
    assert calls == [(amiya['char_id'], 'icons')]

    _assert_png(card_image.render_operator_profile(amiya))
    _assert_png(card_image.render_operator_materials(amiya))

    sparse = {'char_id': 'char_sparse', 'name': '测试干员', 'rarity': 3}
    _assert_png(card_image.render_operator_profile(sparse))
    _assert_png(card_image.render_operator_materials(sparse))


def test_render_operator_materials_with_avatar_and_material_icons(monkeypatch):
    _require_font()
    amiya = operators.find_operators('阿米娅')[0]
    avatar_calls = []
    icon_calls = []

    def fake_load_avatar(char_id, avatar_icon_dir):
        avatar_calls.append((char_id, avatar_icon_dir))
        return Image.new('RGBA', (180, 180), (200, 40, 40, 255))

    def fake_load_material_icon(icon_id, material_icon_dir):
        icon_calls.append((icon_id, material_icon_dir))
        if icon_id == 'ICON_BROKEN':
            raise RuntimeError('material icon broken')
        return Image.new('RGBA', (183, 183), (40, 120, 200, 255))

    monkeypatch.setattr(card_image, '_load_avatar_icon', fake_load_avatar)
    monkeypatch.setattr(card_image, '_load_material_icon', fake_load_material_icon)
    data = card_image.render_operator_materials(
        amiya,
        avatar_icon_dir='avatars',
        material_icon_dir='materials',
    )
    _assert_png(data)
    assert avatar_calls == [(amiya['char_id'], 'avatars')]
    assert icon_calls
    assert all(directory == 'materials' for _icon_id, directory in icon_calls)

    broken = {
        'char_id': 'char_broken',
        'name': '测试',
        'rarity': 4,
        'materials': {
            'elite': [{'label': '精英一', 'costs': [{'name': '坏材料', 'count': 1, 'icon_id': 'ICON_BROKEN'}]}],
            'skill_levels': [],
        },
        'skills': [],
    }
    _assert_png(
        card_image.render_operator_materials(
            broken,
            material_icon_dir='materials',
        )
    )


def test_render_recruit_result_with_and_without_matches():
    _require_font()
    result = operators.calculate_recruit(['高级资深干员', '术师干员'])
    _assert_png(card_image.render_recruit_result(result))

    many = operators.calculate_recruit(['近战位', '输出'])
    _assert_png(card_image.render_recruit_result(many))

    empty = {'tags': ['近战位', '远程位'], 'matched': [], 'by_rarity': {}}
    _assert_png(card_image.render_recruit_result(empty), min_height=150)


def test_render_box_composes_avatars_and_placeholders(monkeypatch):
    _require_font()
    calls = []

    def fake_load_avatar(char_id, avatar_icon_dir):
        calls.append(char_id)
        if char_id == 'char_bad':
            raise RuntimeError('avatar broken')
        return Image.new('RGBA', (180, 180), (40, 120, 200, 255))

    monkeypatch.setattr(card_image, '_load_avatar_icon', fake_load_avatar)
    box = [
        {'rarity': 6, 'name': '银灰', 'char_id': 'char_a', 'count': 2},
        {'rarity': 5, 'name': '阿米娅', 'char_id': 'char_b', 'count': 1},
        {'rarity': 4, 'name': '异常', 'char_id': 'char_bad', 'count': 1},
        {'rarity': 3, 'name': '缺失', 'char_id': 'char_missing', 'count': 1},
        {'rarity': 3, 'name': '重复', 'char_id': 'char_a', 'count': 1},
    ]
    data = card_image.render_box(box, avatar_icon_dir='icons')
    _assert_png(data)
    assert calls == ['char_a', 'char_b', 'char_bad', 'char_missing']
    assert card_image.render_box([], avatar_icon_dir='icons') is None
    _assert_png(card_image.render_box(box))


def test_render_history_and_stats(monkeypatch):
    _require_font()
    calls = []

    def fake_load_avatar(char_id, avatar_icon_dir):
        calls.append(char_id)
        return Image.new('RGBA', (180, 180), (90, 170, 90, 255))

    monkeypatch.setattr(card_image, '_load_avatar_icon', fake_load_avatar)
    now = int(time.time())
    records = [
        {
            'ts': now,
            'pool_name': '标准寻访',
            'char_id': 'char_002_amiya',
            'name': '阿米娅',
            'rarity': 5,
            'is_up': True,
        },
        {'ts': now - 60, 'pool_name': '有限寻访', 'char_id': 'char_a', 'name': '银灰', 'rarity': 6, 'is_up': False},
        {
            'ts': now - 120,
            'pool_name': '标准寻访',
            'char_id': 'char_002_amiya',
            'name': '阿米娅',
            'rarity': 5,
            'is_up': False,
        },
    ]
    _assert_png(card_image.render_history(records, 30, avatar_icon_dir='icons'))
    assert calls == ['char_002_amiya', 'char_a']
    _assert_png(card_image.render_history(records, 30))
    assert card_image.render_history([], 0, avatar_icon_dir='icons') is None

    stats = {'total': 120, 'by_rarity': {6: 4, 5: 14, 4: 58, 3: 44}, 'up_count': 2}
    _assert_png(card_image.render_stats(stats, 23, 0.06, pool_name='标准寻访'))
    _assert_png(card_image.render_stats({'total': 0, 'by_rarity': {}, 'up_count': 0}, 0, 0.02))


def test_card_renderers_fail_soft_without_font(monkeypatch):
    monkeypatch.setattr(image, 'find_font_path', lambda: None)
    amiya = operators.find_operators('阿米娅')[0]
    assert card_image.render_operator_profile(amiya) is None
    assert card_image.render_operator_materials(amiya) is None
    assert card_image.render_recruit_result({'tags': ['输出'], 'matched': [], 'by_rarity': {}}) is None
    assert card_image.render_box([{'rarity': 5, 'name': '阿米娅', 'char_id': 'char_002_amiya', 'count': 1}]) is None
    record = {
        'ts': 1,
        'pool_name': '标准寻访',
        'char_id': 'char_002_amiya',
        'name': '阿米娅',
        'rarity': 5,
        'is_up': False,
    }
    assert card_image.render_history([record], 1) is None
    assert card_image.render_stats({'total': 1, 'by_rarity': {5: 1}, 'up_count': 0}, 0, 0.02) is None
    assert card_image.render_operator_profile([]) is None


def test_card_renderers_reject_empty_inputs():
    _require_font()
    assert card_image.render_operator_profile(None) is None
    assert card_image.render_operator_materials(None) is None
    assert card_image.render_recruit_result(None) is None
    assert card_image.render_box(None) is None
    assert card_image.render_history(None, 0) is None
    assert card_image.render_stats(None, 0, 0.02) is None
    assert card_image.render_box([]) is None
    assert card_image.render_history([], 0) is None


def test_load_avatar_icons_single_and_disabled(monkeypatch):
    calls = []

    def fake_load_avatar(char_id, avatar_icon_dir):
        calls.append(char_id)
        return Image.new('RGBA', (180, 180), (10, 10, 10, 255))

    monkeypatch.setattr(card_image, '_load_avatar_icon', fake_load_avatar)
    assert card_image._load_avatar_icons([], 'icons') == {}
    assert card_image._load_avatar_icons([{'char_id': 'x'}], None) == {}
    assert card_image._load_avatar_icons([{'char_id': ''}, 'bad'], 'icons') == {}
    result = card_image._load_avatar_icons([{'char_id': 'char_a'}], 'icons')
    assert set(result) == {'char_a'}
    assert calls == ['char_a']


@pytest.mark.parametrize('value, expected', [(10, '10'), (1.5, '1.5'), (None, 'None')])
def test_format_stat_value(value, expected):
    assert card_image._format_stat_value(value) == expected
