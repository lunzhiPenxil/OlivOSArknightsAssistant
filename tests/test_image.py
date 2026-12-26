"""图片模式测试：原版风格渲染输出、素材加载、头像缓存与字体回退。"""

import io
from pathlib import Path

import pytest
from PIL import Image

import OlivOSArknightsAssistant.config as config
import OlivOSArknightsAssistant.gacha as gacha
import OlivOSArknightsAssistant.image as image

PLUGIN_ROOT = Path(__file__).resolve().parents[1] / 'OlivOSArknightsAssistant'
UI_DIR = PLUGIN_ROOT / 'data' / 'ui'

UI_MATERIAL_FILES = [
    'background.png',
    'card_back_3.png',
    'card_back_4.png',
    'card_back_5.png',
    'card_back_6.png',
    'star_1.png',
    'star_2.png',
    'star_3.png',
    'star_4.png',
    'star_5.png',
    'star_6.png',
    'beam_4.png',
    'beam_5.png',
    'six_beam.png',
    'six_tail.png',
    'star_light.png',
]
PROFESSIONS = ['先锋', '近卫', '狙击', '术师', '医疗', '辅助', '特种', '重装']
SINGLE_UI_FILES = [
    'single_background.png',
    'single_radial.png',
    'single_star.png',
    'deco_star_04.png',
    'deco_star_24.png',
    'deco_star_25.png',
    'deco_star_26.png',
]


def _mixed_results():
    """构造覆盖 6★ / 5★ / 4★ / 3★ 的十连结果。"""
    pool = gacha.BUILTIN_POOL
    results = [pool.up_operators(6)[0], pool.up_operators(5)[0], pool.up_operators(5)[1]]
    results.extend(pool.operators[4][:4])
    results.extend(pool.operators[3][:3])
    return results


def test_ui_materials_are_shipped():
    for file_name in UI_MATERIAL_FILES:
        assert (UI_DIR / file_name).is_file(), file_name
    for file_name in SINGLE_UI_FILES:
        assert (UI_DIR / file_name).is_file(), file_name
    for profession in PROFESSIONS:
        assert (UI_DIR / 'profession' / f'{profession}.png').is_file(), profession
        assert (UI_DIR / 'profession_labeled' / f'{profession}.png').is_file(), profession
    pool = gacha.BUILTIN_POOL
    camp_logos = {
        operator.camp_logo for rarity in pool.operators for operator in pool.operators[rarity] if operator.camp_logo
    }
    for operator in (*pool.up_operators(6), *pool.up_operators(5)):
        if operator.camp_logo:
            camp_logos.add(operator.camp_logo)
    assert camp_logos
    for logo_file in camp_logos:
        assert (UI_DIR / 'camp' / logo_file).is_file(), logo_file


def test_get_ui_dir_prefers_released_data():
    released = Path(config.plugin_data_dir, 'data', 'ui')
    released.mkdir(parents=True)
    assert image.get_ui_dir() == str(released)


def test_get_ui_dir_falls_back_to_plugin_data():
    assert image.get_ui_dir() == str(UI_DIR)


def test_render_result_returns_jpeg_for_ten_draw(monkeypatch):
    monkeypatch.setattr(image, 'load_avatar', lambda *args, **kwargs: None)
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    data = image.render_result(pool, _mixed_results(), state)
    assert data[:2] == b'\xff\xd8'
    with Image.open(io.BytesIO(data)) as rendered:
        assert rendered.size == (image.CANVAS_WIDTH, image.CANVAS_HEIGHT)
        assert rendered.size == (1024, 576)


def test_render_result_with_six_star_last(monkeypatch):
    """6★ 位于最后一张时卡片无右侧遮挡，光带按完整卡片宽度绘制。"""
    monkeypatch.setattr(image, 'load_avatar', lambda *args, **kwargs: None)
    pool = gacha.BUILTIN_POOL
    six = pool.up_operators(6)[0]
    results = list(pool.operators[3][:9]) + [six]
    state = gacha.initial_state(pool)
    data = image.render_result(pool, results, state)
    assert data[:2] == b'\xff\xd8'
    with Image.open(io.BytesIO(data)) as rendered:
        assert rendered.size == (image.CANVAS_WIDTH, image.CANVAS_HEIGHT)


def test_render_result_returns_jpeg_for_single_draw(monkeypatch):
    monkeypatch.setattr(image, '_load_elite_art', lambda operator, art_dir: None)
    monkeypatch.setattr(image, 'load_avatar', lambda *args, **kwargs: None)
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    results = [pool.up_operators(6)[0]]
    data = image.render_result(pool, results, state)
    with Image.open(io.BytesIO(data)) as rendered:
        assert rendered.size == (image.CANVAS_WIDTH, image.CANVAS_HEIGHT)


def test_single_draw_scene_with_fake_elite_art(monkeypatch, tmp_path):
    if image.find_font_path() is None:
        pytest.skip('当前环境没有中文字体，单抽画面会回退为卡片放大')
    operator = gacha.BUILTIN_POOL.up_operators(6)[0]
    fake_art = Image.new('RGBA', (400, 400), (120, 80, 40, 200))
    monkeypatch.setattr(image, '_load_elite_art', lambda op, art_dir: fake_art)
    state = gacha.initial_state(gacha.BUILTIN_POOL)
    data = image.render_result(
        gacha.BUILTIN_POOL,
        [operator],
        state,
        art_dir=str(tmp_path / 'art'),
    )
    assert data[:2] == b'\xff\xd8'
    with Image.open(io.BytesIO(data)) as rendered:
        assert rendered.size == (image.CANVAS_WIDTH, image.CANVAS_HEIGHT)


def test_single_draw_scene_falls_back_without_font(monkeypatch):
    monkeypatch.setattr(image, 'find_font_path', lambda: None)
    monkeypatch.setattr(image, 'load_avatar', lambda *args, **kwargs: None)
    operator = gacha.BUILTIN_POOL.up_operators(6)[0]
    state = gacha.initial_state(gacha.BUILTIN_POOL)
    data = image.render_result(gacha.BUILTIN_POOL, [operator], state)
    assert data[:2] == b'\xff\xd8'


def test_single_draw_scene_fails_over_when_art_missing(monkeypatch):
    monkeypatch.setattr(image, '_load_elite_art', lambda operator, art_dir: None)
    monkeypatch.setattr(image, 'load_avatar', lambda *args, **kwargs: None)
    operator = gacha.BUILTIN_POOL.up_operators(6)[0]
    state = gacha.initial_state(gacha.BUILTIN_POOL)
    data = image.render_result(gacha.BUILTIN_POOL, [operator], state)
    assert data[:2] == b'\xff\xd8'
    with Image.open(io.BytesIO(data)) as rendered:
        assert rendered.size == (image.CANVAS_WIDTH, image.CANVAS_HEIGHT)


def test_render_result_uses_avatar_image(monkeypatch):
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    avatar = Image.new('RGBA', (124, 360), (180, 120, 60, 255))
    calls = []

    def fake_load_avatar(char_id, avatar_dir, allow_download):
        calls.append((char_id, allow_download))
        return avatar

    monkeypatch.setattr(image, 'load_avatar', fake_load_avatar)
    results = [pool.up_operators(6)[0], pool.operators[4][0]]
    data = image.render_result(pool, results, state, avatar_dir='unused')
    assert data[:2] == b'\xff\xd8'
    assert len(calls) == 2
    assert all(enable for _, enable in calls)


def test_render_result_without_font_still_renders_placeholder(monkeypatch):
    monkeypatch.setattr(image, 'find_font_path', lambda: None)
    monkeypatch.setattr(image, 'load_avatar', lambda *args, **kwargs: None)
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    data = image.render_result(pool, _mixed_results(), state)
    assert data[:2] == b'\xff\xd8'


def test_operator_from_profile_and_render_single_profile(monkeypatch):
    captured = {}

    def fake_render(pool, results, state=None, **kwargs):
        captured['pool'] = pool
        captured['results'] = results
        captured['state'] = state
        captured['kwargs'] = kwargs
        return b'fake-jpeg'

    monkeypatch.setattr(image, 'render_result', fake_render)
    data = image.render_single_profile(
        {
            'char_id': 'char_002_amiya',
            'name': '阿米娅',
            'rarity': 5,
            'profession': '术师',
            'en_name': 'Amiya',
            'camp': '罗德岛',
            'camp_logo': 'logo_rhodes.png',
        },
        avatar_dir='avatar-dir',
        art_dir='art-dir',
    )
    assert data == b'fake-jpeg'
    assert captured['pool'] is None
    assert captured['state'] is None
    operator = captured['results'][0]
    assert isinstance(operator, gacha.Operator)
    assert operator.char_id == 'char_002_amiya'
    assert operator.name == '阿米娅'
    assert operator.rarity == 5
    assert operator.profession == '术师'
    assert operator.en_name == 'Amiya'
    assert operator.camp == '罗德岛'
    assert operator.camp_logo == 'logo_rhodes.png'
    assert captured['kwargs'] == {'avatar_dir': 'avatar-dir', 'art_dir': 'art-dir'}

    fallback = image.operator_from_profile({'char_id': 'char_x', 'rarity': 'bad'})
    assert fallback.name == 'char_x'
    assert fallback.rarity == 0
    assert fallback.profession == ''
    with pytest.raises(ValueError):
        image.operator_from_profile({})


def test_render_result_rejects_empty_results():
    pool = gacha.BUILTIN_POOL
    state = gacha.initial_state(pool)
    with pytest.raises(ValueError):
        image.render_result(pool, [], state)


def test_load_avatar_disabled_returns_none(tmp_path):
    avatar_dir = tmp_path / 'avatar'
    avatar_dir.mkdir()
    Image.new('RGBA', (124, 360)).save(avatar_dir / 'char_test.png', format='PNG')
    assert image.load_avatar('char_test', str(avatar_dir), allow_download=False) is None


def test_load_avatar_uses_cached_file(tmp_path, monkeypatch):
    avatar_dir = tmp_path / 'avatar'
    avatar_dir.mkdir()
    Image.new('RGBA', (124, 360), (100, 100, 100, 255)).save(avatar_dir / 'char_test.png', format='PNG')

    def fail_download(char_id):
        raise AssertionError('缓存存在时不应触发下载')

    monkeypatch.setattr(image, 'download_avatar_image', fail_download)
    loaded = image.load_avatar('char_test', str(avatar_dir), allow_download=True)
    assert loaded is not None
    assert loaded.size == (124, 360)


def test_load_avatar_downloads_and_caches(tmp_path, monkeypatch):
    calls = []

    def fake_download(char_id):
        calls.append(char_id)
        return Image.new('RGBA', (124, 360), (200, 100, 50, 255))

    monkeypatch.setattr(image, 'download_avatar_image', fake_download)
    avatar_dir = tmp_path / 'avatar'
    first = image.load_avatar('char_fake', str(avatar_dir), allow_download=True)
    second = image.load_avatar('char_fake', str(avatar_dir), allow_download=True)
    assert first is not None and second is not None
    assert calls == ['char_fake']
    assert (avatar_dir / 'char_fake.png').is_file()


def test_load_avatar_returns_none_when_download_fails(tmp_path, monkeypatch):
    def failing_download(char_id):
        raise RuntimeError('network down')

    monkeypatch.setattr(image, 'download_avatar_image', failing_download)
    assert image.load_avatar('char_fail', str(tmp_path / 'avatar'), allow_download=True) is None


def test_load_avatar_handles_none_from_download(tmp_path, monkeypatch):
    monkeypatch.setattr(image, 'download_avatar_image', lambda char_id: None)
    assert image.load_avatar('char_none', str(tmp_path / 'avatar'), allow_download=True) is None


def test_load_avatar_redownloads_corrupt_cache(tmp_path, monkeypatch):
    avatar_dir = tmp_path / 'avatar'
    avatar_dir.mkdir()
    (avatar_dir / 'char_bad.png').write_bytes(b'not an image')
    monkeypatch.setattr(image, 'download_avatar_image', lambda char_id: Image.new('RGBA', (124, 360)))
    loaded = image.load_avatar('char_bad', str(avatar_dir), allow_download=True)
    assert loaded is not None
    assert loaded.size == (124, 360)


def test_download_avatar_image_crops_and_converts(monkeypatch):
    raw = Image.new('RGBA', (180, 360), (10, 20, 30, 255))
    buffer = io.BytesIO()
    raw.save(buffer, format='PNG')

    class FakeResponse:
        status_code = 200
        content = buffer.getvalue()

    monkeypatch.setattr(image, '_http_get', lambda url, timeout=None: FakeResponse())
    result = image.download_avatar_image('char_demo')
    assert result.size == (124, 360)


def test_download_avatar_image_returns_none_on_non_200(monkeypatch):
    class FakeResponse:
        status_code = 404
        content = b''

    monkeypatch.setattr(image, '_http_get', lambda url, timeout=None: FakeResponse())
    assert image.download_avatar_image('char_missing') is None


def test_load_avatar_icon_disabled_returns_none(tmp_path):
    icon_dir = tmp_path / 'avatar_icon'
    icon_dir.mkdir()
    Image.new('RGBA', (180, 180)).save(icon_dir / 'char_test.png', format='PNG')
    assert image.load_avatar_icon('char_test', str(icon_dir), allow_download=False) is None


def test_load_avatar_icon_uses_cached_file(tmp_path, monkeypatch):
    icon_dir = tmp_path / 'avatar_icon'
    icon_dir.mkdir()
    Image.new('RGBA', (180, 180), (100, 100, 100, 255)).save(icon_dir / 'char_test.png', format='PNG')

    def fail_download(char_id):
        raise AssertionError('缓存存在时不应触发下载')

    monkeypatch.setattr(image, 'download_avatar_icon_image', fail_download)
    loaded = image.load_avatar_icon('char_test', str(icon_dir), allow_download=True)
    assert loaded is not None
    assert loaded.size == (180, 180)


def test_load_avatar_icon_downloads_caches_and_handles_errors(tmp_path, monkeypatch):
    calls = []

    def fake_download(char_id):
        calls.append(char_id)
        return Image.new('RGBA', (180, 180), (200, 100, 50, 255))

    monkeypatch.setattr(image, 'download_avatar_icon_image', fake_download)
    icon_dir = tmp_path / 'avatar_icon'
    first = image.load_avatar_icon('char_fake', str(icon_dir), allow_download=True)
    second = image.load_avatar_icon('char_fake', str(icon_dir), allow_download=True)
    assert first is not None and second is not None
    assert calls == ['char_fake']
    assert (icon_dir / 'char_fake.png').is_file()

    (icon_dir / 'char_bad.png').write_bytes(b'not an image')
    loaded = image.load_avatar_icon('char_bad', str(icon_dir), allow_download=True)
    assert loaded is not None

    monkeypatch.setattr(image, 'download_avatar_icon_image', lambda char_id: None)
    assert image.load_avatar_icon('char_none', str(icon_dir), allow_download=True) is None

    def failing_download(char_id):
        raise RuntimeError('network down')

    monkeypatch.setattr(image, 'download_avatar_icon_image', failing_download)
    assert image.load_avatar_icon('char_fail', str(icon_dir), allow_download=True) is None


def test_download_avatar_icon_image_returns_square_and_handles_non_200(monkeypatch):
    raw = Image.new('RGBA', (180, 180), (10, 20, 30, 255))
    buffer = io.BytesIO()
    raw.save(buffer, format='PNG')

    class OkResponse:
        status_code = 200
        content = buffer.getvalue()

    monkeypatch.setattr(image, '_http_get', lambda url, timeout=None: OkResponse())
    result = image.download_avatar_icon_image('char_demo')
    assert result.size == (180, 180)

    class MissingResponse:
        status_code = 404
        content = b''

    monkeypatch.setattr(image, '_http_get', lambda url, timeout=None: MissingResponse())
    assert image.download_avatar_icon_image('char_missing') is None


def test_download_material_icon_image_and_errors(tmp_path, monkeypatch):
    raw = Image.new('RGBA', (183, 183), (10, 20, 30, 255))
    buffer = io.BytesIO()
    raw.save(buffer, format='PNG')

    class OkResponse:
        status_code = 200
        content = buffer.getvalue()

    monkeypatch.setattr(image, '_http_get', lambda url, timeout=None: OkResponse())
    result = image.download_material_icon_image('MTL_SKILL3')
    assert result.size == (183, 183)

    class MissingResponse:
        status_code = 404
        content = b''

    monkeypatch.setattr(image, '_http_get', lambda url, timeout=None: MissingResponse())
    assert image.download_material_icon_image('MTL_NONE') is None

    assert image.load_material_icon('MTL_DISABLED', str(tmp_path), allow_download=False) is None


def test_load_material_icon_cache_download_and_fallback(tmp_path, monkeypatch):
    icon_dir = tmp_path / 'material_icon'
    icon_dir.mkdir()
    Image.new('RGBA', (183, 183), (100, 100, 100, 255)).save(icon_dir / 'MTL_CACHED.png', format='PNG')

    def fail_download(icon_id):
        raise AssertionError('缓存存在时不应触发下载')

    monkeypatch.setattr(image, 'download_material_icon_image', fail_download)
    loaded = image.load_material_icon('MTL_CACHED', str(icon_dir), allow_download=True)
    assert loaded is not None
    assert loaded.size == (183, 183)

    calls = []

    def fake_download(icon_id):
        calls.append(icon_id)
        return Image.new('RGBA', (183, 183), (200, 100, 50, 255))

    monkeypatch.setattr(image, 'download_material_icon_image', fake_download)
    first = image.load_material_icon('MTL_NEW', str(icon_dir), allow_download=True)
    second = image.load_material_icon('MTL_NEW', str(icon_dir), allow_download=True)
    assert first is not None and second is not None
    assert calls == ['MTL_NEW']
    assert (icon_dir / 'MTL_NEW.png').is_file()

    (icon_dir / 'MTL_BAD.png').write_bytes(b'not an image')
    assert image.load_material_icon('MTL_BAD', str(icon_dir), allow_download=True) is not None

    monkeypatch.setattr(image, 'download_material_icon_image', lambda icon_id: None)
    assert image.load_material_icon('MTL_NONE', str(icon_dir), allow_download=True) is None

    def failing_download(icon_id):
        raise RuntimeError('network down')

    monkeypatch.setattr(image, 'download_material_icon_image', failing_download)
    assert image.load_material_icon('MTL_FAIL', str(icon_dir), allow_download=True) is None


def test_load_elite_art_downloads_and_caches(tmp_path, monkeypatch):
    calls = []

    def fake_download(name):
        calls.append(name)
        return Image.new('RGBA', (400, 400), (200, 100, 50, 255))

    monkeypatch.setattr(image, 'download_elite_art_image', fake_download)
    operator = gacha.BUILTIN_POOL.up_operators(6)[0]
    art_dir = tmp_path / 'art'
    first = image._load_elite_art(operator, str(art_dir))
    second = image._load_elite_art(operator, str(art_dir))
    assert first is not None and second is not None
    assert calls == [operator.name]
    assert (art_dir / f'{operator.char_id}.png').is_file()


def test_load_elite_art_handles_failures(tmp_path, monkeypatch):
    operator = gacha.BUILTIN_POOL.up_operators(6)[0]
    art_dir = tmp_path / 'art'

    def failing_download(name):
        raise RuntimeError('network down')

    monkeypatch.setattr(image, 'download_elite_art_image', failing_download)
    assert image._load_elite_art(operator, str(art_dir)) is None

    monkeypatch.setattr(image, 'download_elite_art_image', lambda name: None)
    assert image._load_elite_art(operator, str(art_dir)) is None


def test_load_elite_art_redownloads_corrupt_cache(tmp_path, monkeypatch):
    operator = gacha.BUILTIN_POOL.up_operators(6)[0]
    art_dir = tmp_path / 'art'
    art_dir.mkdir()
    (art_dir / f'{operator.char_id}.png').write_bytes(b'not an image')
    monkeypatch.setattr(
        image,
        'download_elite_art_image',
        lambda name: Image.new('RGBA', (400, 400), (10, 20, 30, 255)),
    )
    loaded = image._load_elite_art(operator, str(art_dir))
    assert loaded is not None
    assert loaded.size == (400, 400)


def test_download_elite_art_image(monkeypatch):
    raw = Image.new('RGBA', (1024, 1024), (10, 20, 30, 255))
    buffer = io.BytesIO()
    raw.save(buffer, format='PNG')

    class FakeResponse:
        status_code = 200
        content = buffer.getvalue()

    monkeypatch.setattr(image, '_http_get', lambda url, timeout=None: FakeResponse())
    result = image.download_elite_art_image('娜斯提')
    assert result.size == (1024, 1024)


def test_download_elite_art_image_returns_none_on_non_200(monkeypatch):
    class FakeResponse:
        status_code = 404
        content = b''

    monkeypatch.setattr(image, '_http_get', lambda url, timeout=None: FakeResponse())
    assert image.download_elite_art_image('不存在的干员') is None


def test_font_fallback_when_no_font_path(monkeypatch):
    monkeypatch.setattr(image, 'find_font_path', lambda: None)
    image.load_font.cache_clear()
    try:
        font = image.load_font(20)
        assert font is not None
    finally:
        image.load_font.cache_clear()


def test_font_fallback_when_font_load_fails(tmp_path, monkeypatch):
    broken_font = tmp_path / 'broken.ttf'
    broken_font.write_bytes(b'not a font')
    monkeypatch.setattr(image, 'find_font_path', lambda: str(broken_font))
    image.load_font.cache_clear()
    try:
        font = image.load_font(20)
        assert font is not None
    finally:
        image.load_font.cache_clear()


def test_prefetch_avatars_dedupes(monkeypatch):
    calls = []

    def fake_load_avatar(char_id, avatar_dir, allow_download):
        calls.append(char_id)
        return None

    monkeypatch.setattr(image, 'load_avatar', fake_load_avatar)
    pool = gacha.BUILTIN_POOL
    first = pool.operators[3][0]
    second = pool.operators[3][1]
    results = [first, first, second]
    avatars = image._prefetch_avatars(results, 'unused')
    assert set(avatars) == {first.char_id, second.char_id}
    assert sorted(calls) == sorted(avatars)

    single = image._prefetch_avatars([first], 'unused')
    assert set(single) == {first.char_id}


def test_scaled_light_is_cached():
    overlay = image._load_ui_image('beam_4.png')
    first = image._scaled_light(overlay, 100, 100, None)
    second = image._scaled_light(overlay, 100, 100, None)
    assert first is second
    rotated = image._scaled_light(overlay, 100, 100, 180)
    assert rotated is not first
