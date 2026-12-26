"""
抽卡结果图片绘制：贴近游戏原版「寻访结果」界面。

布局（素材与参数参考原版寻访结果界面，来源见 data/ui/SOURCES.md）：
- 十连：1024x576 暗色舞台背景 + 10 张 112x305 干员半身像卡片水平排列（相邻卡片重叠 16px）；
  光效 3★ 无 / 4★ 紫色光柱 + 星点 / 5★ 金色光柱 + 顶部亮光 + 亮条 /
  6★ 橙金光柱 + 光晕/光环/金色网点 + 顶部亮光 + 亮条（卡背另叠橙黄渐变）；
  星级条贴在卡片上沿上方，职业图标贴在卡片底端并略微向下溢出。
- 单抽：原版「获得干员」结算画面——专用背景 + 干员精英 1 立绘 + 阵营 Logo +
  带文字职业图标 + 星级五角星 + 中英文姓名 + 随机装饰星/光柱 + 暗角 + 底部渐变。
  缺少中文字体或精一立绘下载失败时，回退为「十连卡片放大居中」的单抽图。

半身像与精一立绘按需从 PRTS 下载并缓存到 plugin/data/<namespace>/avatar/ 与 art/，
下载失败时用卡背 + 干员名占位 / 回退卡片单抽。界面素材由宿主释放到
plugin/data/<namespace>/data/ui/，运行期优先从那里读取；源码模式下回退到插件自带的 data/ui/。
"""

import hashlib
import io
import math
import os
import random
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import requests
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import config, utils
from .gacha import Operator

CANVAS_WIDTH = 1024
CANVAS_HEIGHT = 576

# 十连中每张卡片的显示尺寸与间距
CARD_WIDTH = 112
CARD_HEIGHT = 305
CARD_GAP = -16

# 卡片内部合成基准尺寸（不同尺寸的卡背素材统一到这一尺寸，再缩放到卡片大小）
CARD_BASE_WIDTH = 144
CARD_BASE_HEIGHT = 392

# 单抽卡片占画布高度的比例
SINGLE_CARD_FILL = 0.92

# 星级条与职业图标
STAR_STAR_SIZE = 15
STAR_GAP = 2
STAR_STRIP_TOP = -10
PROFESSION_ICON_SIZE = 82
PROFESSION_ICON_OVERFLOW = 32

BACKGROUND_FILE = 'background.png'
CARD_BACK_FILES = {
    3: 'card_back_3.png',
    4: 'card_back_4.png',
    5: 'card_back_5.png',
    6: 'card_back_6.png',
}
STAR_FILES = {star: f'star_{star}.png' for star in range(1, 7)}

# 光效布局（按列表顺序由底到顶绘制）：
#   file         素材文件名；__sparkles__ / __top_glow__ 为程序生成的亮条与顶部亮光
#   pos          光效中心相对卡片中心的偏移（像素，基于 112x305 卡片）
#   size         直接指定像素宽高；省略时按 scale × 卡片宽度等比缩放
#   angle        旋转角度（度）
#   clip_box     (w, h, ox, oy)：把光效裁剪到以 (ox, oy) 为中心的矩形内
#   tint         把黑白纹理染成指定颜色
#   opacity      不透明度
#   blend        混合模式：NORMAL / SCREEN
# 6★ 光带需要按卡片实际可见宽度绘制（见 _draw_six_light_band），不放在此表内。
LIGHT_LAYOUT = {
    4: [
        {'file': 'beam_4.png', 'pos': (-1, 0), 'size': (400, 600), 'opacity': 0.7, 'blend': 'NORMAL'},
        {
            'file': 'star_light.png',
            'pos': (0, -130),
            'scale': 2.0,
            'opacity': 1.0,
            'blend': 'SCREEN',
        },
    ],
    5: [
        {'file': 'beam_5.png', 'pos': (-1, 0), 'size': (600, 600), 'opacity': 1.0, 'blend': 'NORMAL'},
        {
            'file': '__sparkles__',
            'pos': (0, 0),
            'size': (400, 565),
            'opacity': 1.0,
            'blend': 'SCREEN',
            'clip_box': (400, 565, 0, 0),
        },
        {
            'file': '__top_glow__',
            'pos': (0, -220),
            'size': (400, 180),
            'opacity': 1.0,
            'blend': 'SCREEN',
            'clip_box': (400, 565, 0, 0),
        },
    ],
}

# 6★ 光带素材基准宽度（原素材按 124px 卡片宽度设计，用于等比缩放）
SIX_BAND_BASE_WIDTH = 124

# 星点光效染色：中心白、向边缘扩散为紫色
STAR_LIGHT_COLOR = (140, 60, 230)

# ---------------------------------------------------------------------------
# 单抽（原版「获得干员」结算画面）素材与布局参数
# ---------------------------------------------------------------------------
SINGLE_BACKGROUND_FILE = 'single_background.png'
SINGLE_RADIAL_FILE = 'single_radial.png'
SINGLE_STAR_FILE = 'single_star.png'
DECO_STAR_FILES = {
    'star04': 'deco_star_04.png',
    'star24': 'deco_star_24.png',
    'star25': 'deco_star_25.png',
    'star26': 'deco_star_26.png',
}
# 装饰星：数量 / 随机尺寸范围（百分比）/ 翻转概率 / 翻转后的层级 / 拖尾光柱宽度比例
DECO_STAR_CONFIG = (
    {'key': 'star04', 'layer': 51, 'count': 3, 'rotate_chance': 0.0, 'beam_ratio': 0.3},
    {'key': 'star24', 'layer': 72, 'count': 3, 'rotate_chance': 0.0, 'beam_ratio': 0.2},
    {'key': 'star25', 'layer': 53, 'count': 3, 'rotate_chance': 0.0, 'beam_ratio': 0.2},
    {
        'key': 'star26',
        'layer': 54,
        'count': 8,
        'rotate_chance': 0.7,
        'rotated_layer': 61,
        'beam_ratio': 0.3,
    },
)
DECO_RANDOM_X = (-512, 512)
DECO_RANDOM_Y = (-100, 280)
DECO_SIZE_RANGE = (60, 80)
DECO_ROTATED_OFFSET = (0, -20)
DECO_ROTATED_TINT = (235, 150, 105)
DECO_TRAIL_CHANCE = 0.3
DECO_TRAIL_OPACITY = 0.8
DECO_TRAIL_FLAT_RATIO = 0.7
DECO_TRAIL_SOFTNESS_X = 1.2
DECO_TRAIL_SOFTNESS_Y = 1.0
DECO_TRAIL_HEIGHT_RATIO = 1.8

# 单抽画面层级（layer 越大越先绘制 = 越靠底层）与位置参数（pos 相对画布中心）
SINGLE_LAYER_BACKGROUND = 100
SINGLE_LAYER_RADIAL = 90
SINGLE_LAYER_CAMP_LOGO = 41
SINGLE_LAYER_PORTRAIT = 40
SINGLE_LAYER_PROFESSION = 24
SINGLE_LAYER_NAME_EN = 22
SINGLE_LAYER_NAME_CN = 21
SINGLE_LAYER_STARS = 19
SINGLE_LAYER_BOTTOM_FADE = 12

SINGLE_RADIAL_POS = (66, -20)
SINGLE_RADIAL_SIZE_PERCENT = 155
SINGLE_PORTRAIT_POS = (130, 85)
SINGLE_PORTRAIT_HEIGHT_RATIO = 1.2
SINGLE_CAMP_LOGO_POS = (-112, -50)
SINGLE_CAMP_LOGO_SIZE = (337, 337)
SINGLE_PROFESSION_POS = (-70, 143)
SINGLE_PROFESSION_SIZE_PERCENT = 83
SINGLE_STARS_POS = (-147, 72)
SINGLE_STARS_SIZE_PERCENT = 47
SINGLE_STARS_GAP = -51
SINGLE_NAME_X = 520
SINGLE_NAME_CN_Y = 431
SINGLE_NAME_CN_SIZE = 59
SINGLE_NAME_EN_Y = 474
SINGLE_NAME_EN_SIZE = 25
SINGLE_NAME_MAX_WIDTH = 460
SINGLE_BOTTOM_FADE_SOLID = 40
SINGLE_BOTTOM_FADE_HEIGHT = 60
SINGLE_VIGNETTE_SIZE = (1100, 600)
SINGLE_VIGNETTE_FEATHER = 0.35
SINGLE_VIGNETTE_DARKNESS = 0.7
SINGLE_VIGNETTE_POWER = 1.1

# 中文字体候选（仅用于半身像缺失时的占位文字）
FONT_CANDIDATE_LIST = [
    os.path.join(config.plugin_data_dir, 'font.ttf'),
    os.path.join(config.plugin_data_dir, 'font.ttc'),
    r'C:\Windows\Fonts\msyh.ttc',
    r'C:\Windows\Fonts\simhei.ttf',
    r'C:\Windows\Fonts\Deng.ttf',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',
    '/usr/share/fonts/truetype/arphic/uming.ttc',
    '/System/Library/Fonts/PingFang.ttc',
    '/System/Library/Fonts/STHeiti Medium.ttc',
]

# 粗体中文字体候选（单抽画面中的干员名 / 英文名使用）
BOLD_FONT_CANDIDATE_LIST = [
    os.path.join(config.plugin_data_dir, 'font-bold.ttf'),
    r'C:\Windows\Fonts\msyhbd.ttc',
    r'C:\Windows\Fonts\simhei.ttf',
    r'C:\Windows\Fonts\Dengb.ttf',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
    '/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',
    '/System/Library/Fonts/PingFang.ttc',
]

_avatar_lock = threading.Lock()
_avatar_icon_lock = threading.Lock()
_material_icon_lock = threading.Lock()
_thread_local = threading.local()
_elite_art_memory: dict[tuple[str, str], Image.Image] = {}
_light_scale_cache: dict = {}


def _get_http_session() -> requests.Session:
    """按线程复用 requests.Session（keep-alive），避免每次下载重新建立连接与握手。"""
    session = getattr(_thread_local, 'http_session', None)
    if session is None:
        session = requests.Session()
        _thread_local.http_session = session
    return session


def _http_get(url: str, timeout) -> requests.Response:
    """GET 请求（复用连接；单独成函数便于测试替换）。"""
    return _get_http_session().get(url, timeout=timeout)


def _save_png_atomic(file_path: str, image: Image.Image, kind: str) -> None:
    """把图片以 PNG 原子写入缓存路径；失败只记日志，不向上抛出。"""
    temp_path = ''
    try:
        utils.ensure_folder(os.path.dirname(file_path))
        temp_path = f'{file_path}.tmp-{os.getpid()}-{threading.get_ident()}'
        image.save(temp_path, format='PNG')
        os.replace(temp_path, file_path)
    except Exception as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'写入{kind}缓存失败（{file_path}）：{exception_object!r}')
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception as remove_exception:
                utils.error_log(
                    utils.get_runtime_proc(),
                    f'清理{kind}临时文件失败（{temp_path}）：{remove_exception!r}',
                )


# ---------------------------------------------------------------------------
# 字体（占位文字使用）
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def find_font_path() -> str | None:
    """返回第一个存在的中文字体路径，找不到返回 None。"""
    for candidate in FONT_CANDIDATE_LIST:
        if os.path.isfile(candidate):
            return candidate
    return None


@lru_cache(maxsize=32)
def load_font(size: int):
    """按字号加载中文字体；字体文件缺失或损坏时退回 PIL 默认字体。"""
    font_path = find_font_path()
    if font_path:
        try:
            return ImageFont.truetype(font_path, size)
        except Exception as exception_object:
            utils.error_log(utils.get_runtime_proc(), f'加载字体失败（{font_path}）：{exception_object!r}')
    return ImageFont.load_default()


@lru_cache(maxsize=1)
def find_bold_font_path() -> str | None:
    """返回第一个存在的粗体中文字体路径；找不到时退回常规字体。"""
    for candidate in BOLD_FONT_CANDIDATE_LIST:
        if os.path.isfile(candidate):
            return candidate
    return find_font_path()


@lru_cache(maxsize=32)
def load_single_font(size: int, bold: bool):
    """单抽文字字体：优先粗体；字体加载失败时退回 PIL 默认字体。"""
    font_path = find_bold_font_path() if bold else find_font_path()
    if font_path:
        try:
            return ImageFont.truetype(font_path, size)
        except Exception as exception_object:
            utils.error_log(utils.get_runtime_proc(), f'加载字体失败（{font_path}）：{exception_object!r}')
    return ImageFont.load_default()


# ---------------------------------------------------------------------------
# 干员半身像缓存（PRTS 下载）
# ---------------------------------------------------------------------------
def download_avatar_image(char_id: str) -> Image.Image | None:
    """从 PRTS 下载干员半身像并裁剪为 124x360 的 RGBA 图；失败返回 None。"""
    url = config.avatar_url_template.format(char_id=char_id)
    response = _http_get(url, config.avatar_request_timeout)
    if response.status_code != 200:
        return None
    with Image.open(io.BytesIO(response.content)) as raw_image:
        image = raw_image.convert('RGBA')
        return image.crop(config.avatar_crop_box)


def load_avatar(char_id: str, avatar_dir: str, allow_download: bool) -> Image.Image | None:
    """读取缓存的干员半身像，缺失且允许时下载并写缓存；失败返回 None。

    allow_download=False 表示完全关闭头像（包括本地缓存），使用卡背占位。
    只在读写缓存时加锁，网络下载在锁外进行，使十连可以并发预取多个头像。
    """
    if not allow_download:
        return None

    file_path = os.path.join(avatar_dir, char_id + '.png')
    with _avatar_lock:
        if os.path.isfile(file_path):
            try:
                with Image.open(file_path) as cached_image:
                    return cached_image.convert('RGBA').copy()
            except Exception as exception_object:
                utils.error_log(utils.get_runtime_proc(), f'读取头像缓存失败（{file_path}）：{exception_object!r}')

    try:
        image = download_avatar_image(char_id)
    except Exception as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'下载干员头像失败（{char_id}）：{exception_object!r}')
        return None
    if image is None:
        return None

    _save_png_atomic(file_path, image, '头像')
    return image


def download_avatar_icon_image(char_id: str) -> Image.Image | None:
    """从 PRTS 下载 180x180 干员方形头像（已按头部居中裁切）；失败返回 None。"""
    url = config.avatar_icon_url_template.format(char_id=char_id)
    response = _http_get(url, config.avatar_icon_request_timeout)
    if response.status_code != 200:
        return None
    with Image.open(io.BytesIO(response.content)) as raw_image:
        return raw_image.convert('RGBA').copy()


def load_avatar_icon(char_id: str, icon_dir: str, allow_download: bool) -> Image.Image | None:
    """读取缓存的干员方形头像图标，缺失且允许时下载并写缓存；失败返回 None。"""
    if not allow_download:
        return None

    file_path = os.path.join(icon_dir, char_id + '.png')
    with _avatar_icon_lock:
        if os.path.isfile(file_path):
            try:
                with Image.open(file_path) as cached_image:
                    return cached_image.convert('RGBA').copy()
            except Exception as exception_object:
                utils.error_log(utils.get_runtime_proc(), f'读取头像图标缓存失败（{file_path}）：{exception_object!r}')

    try:
        icon = download_avatar_icon_image(char_id)
    except Exception as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'下载干员头像图标失败（{char_id}）：{exception_object!r}')
        return None
    if icon is None:
        return None

    _save_png_atomic(file_path, icon, '头像图标')
    return icon


def download_material_icon_image(icon_id: str) -> Image.Image | None:
    """从 PRTS 下载材料/物品图标（183x183 PNG）；失败返回 None。"""
    url = config.material_icon_url_template.format(icon_id=icon_id)
    response = _http_get(url, config.material_icon_request_timeout)
    if response.status_code != 200:
        return None
    with Image.open(io.BytesIO(response.content)) as raw_image:
        return raw_image.convert('RGBA').copy()


def load_material_icon(icon_id: str, icon_dir: str, allow_download: bool) -> Image.Image | None:
    """读取缓存的材料图标，缺失且允许时下载并写缓存；失败返回 None。"""
    if not allow_download:
        return None
    file_path = os.path.join(icon_dir, icon_id + '.png')
    with _material_icon_lock:
        if os.path.isfile(file_path):
            try:
                with Image.open(file_path) as cached_image:
                    return cached_image.convert('RGBA').copy()
            except Exception as exception_object:
                utils.error_log(utils.get_runtime_proc(), f'读取材料图标缓存失败（{file_path}）：{exception_object!r}')
    try:
        icon = download_material_icon_image(icon_id)
    except Exception as exception_object:
        utils.error_log(utils.get_runtime_proc(), f'下载材料图标失败（{icon_id}）：{exception_object!r}')
        return None
    if icon is None:
        return None
    _save_png_atomic(file_path, icon, '材料图标')
    return icon


def _prefetch_avatars(results: list, avatar_dir: str) -> dict:
    """并发预取十连所需干员半身像（按 char_id 去重），返回 {char_id: Image | None}。"""
    char_ids = list(dict.fromkeys(operator.char_id for operator in results))
    if len(char_ids) <= 1:
        return {char_id: load_avatar(char_id, avatar_dir, True) for char_id in char_ids}
    with ThreadPoolExecutor(max_workers=min(5, len(char_ids)), thread_name_prefix='ark-avatar') as executor:
        futures = {char_id: executor.submit(load_avatar, char_id, avatar_dir, True) for char_id in char_ids}
        return {char_id: future.result() for char_id, future in futures.items()}


# ---------------------------------------------------------------------------
# 单抽精一立绘缓存（PRTS 媒体库下载）
# ---------------------------------------------------------------------------
def download_elite_art_image(name: str) -> Image.Image | None:
    """从 PRTS 媒体库下载干员精英 1 立绘（立绘_<名>_1.png）；失败返回 None。"""
    file_name = f'立绘_{name}_1.png'
    md5_hex = hashlib.md5(file_name.encode('utf-8')).hexdigest()
    url = config.elite_art_url_template.format(
        md5_first=md5_hex[0],
        md5_prefix=md5_hex[:2],
        file_name=quote(file_name, safe=''),
    )
    response = _http_get(url, config.elite_art_request_timeout)
    if response.status_code != 200:
        return None
    with Image.open(io.BytesIO(response.content)) as raw_image:
        return raw_image.convert('RGBA')


def _load_elite_art(operator: Operator, art_dir: str) -> Image.Image | None:
    """读取缓存的精一立绘，缺失时下载并写缓存；失败返回 None（上层回退卡片单抽）。

    成功加载的立绘在进程内保留少量缓存，避免每次单抽都重新读盘并解码 1MB+ 的大 PNG。
    """
    memory_key = (operator.char_id, art_dir)
    with _avatar_lock:
        cached = _elite_art_memory.get(memory_key)
        if cached is not None:
            return cached

    file_path = os.path.join(art_dir, operator.char_id + '.png')
    image: Image.Image | None = None
    with _avatar_lock:
        if os.path.isfile(file_path):
            try:
                with Image.open(file_path) as cached_image:
                    image = cached_image.convert('RGBA')
            except Exception as exception_object:
                utils.error_log(utils.get_runtime_proc(), f'读取立绘缓存失败（{file_path}）：{exception_object!r}')

    if image is None:
        try:
            image = download_elite_art_image(operator.name)
        except Exception as exception_object:
            utils.error_log(utils.get_runtime_proc(), f'下载干员立绘失败（{operator.name}）：{exception_object!r}')
            return None
        if image is None:
            return None
        _save_png_atomic(file_path, image, '立绘')

    with _avatar_lock:
        if len(_elite_art_memory) >= 4:
            _elite_art_memory.clear()
        _elite_art_memory[memory_key] = image
    return image


# ---------------------------------------------------------------------------
# 界面素材加载
# ---------------------------------------------------------------------------
def get_ui_dir() -> str:
    """界面素材目录：优先宿主释放的 plugin/data/<ns>/data/ui，其次插件自带目录。"""
    released_dir = os.path.join(config.plugin_data_dir, 'data', 'ui')
    if os.path.isdir(released_dir):
        return released_dir
    return str(Path(__file__).resolve().parent / 'data' / 'ui')


@lru_cache(maxsize=32)
def _load_ui_image(file_name: str) -> Image.Image:
    """读取界面素材为 RGBA 图像；返回的缓存对象只读使用。"""
    path = os.path.join(get_ui_dir(), file_name)
    with Image.open(path) as opened:
        return opened.convert('RGBA')


@lru_cache(maxsize=1)
def _colored_star_light() -> Image.Image:
    """把白色星点光效染成中心白、边缘紫的径向渐变（4★ 光柱上方）。"""
    image = _load_ui_image('star_light.png').copy()
    width, height = image.size
    center_x = (width - 1) / 2.0
    center_y = (height - 1) / 2.0
    max_distance = math.hypot(center_x, center_y)
    if max_distance <= 0:
        return image
    pixels = image.load()
    for y in range(height):
        for x in range(width):
            alpha = pixels[x, y][3]
            if alpha == 0:
                continue
            distance = math.hypot(x - center_x, y - center_y) / max_distance
            white_factor = max(0.0, 1.0 - min(1.0, distance / 0.95))
            pixels[x, y] = (
                int(STAR_LIGHT_COLOR[0] + (255 - STAR_LIGHT_COLOR[0]) * white_factor),
                int(STAR_LIGHT_COLOR[1] + (255 - STAR_LIGHT_COLOR[1]) * white_factor),
                int(STAR_LIGHT_COLOR[2] + (255 - STAR_LIGHT_COLOR[2]) * white_factor),
                alpha,
            )
    return image


@lru_cache(maxsize=4)
def _make_top_glow(star_level: int, width: int, height: int) -> Image.Image:
    """程序生成光柱顶部的亮渐变光晕（5★ / 6★）。"""
    if star_level == 6:
        color_bright = (255, 251, 102)
        color_dark = (83, 51, 11)
        opacity = 1.0
    else:
        color_bright = (255, 200, 90)
        color_dark = (100, 40, 10)
        opacity = 0.7

    image = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    pixels = image.load()
    max_y = max(1, height - 1)
    max_x = max(1, width - 1)
    for y in range(height):
        t_y = 1.0 - y / max_y
        color = tuple(int(color_dark[i] + (color_bright[i] - color_dark[i]) * t_y) for i in range(3))
        alpha_y = opacity * (y / max_y)
        for x in range(width):
            t_x = abs(2.0 * x / max_x - 1.0)
            alpha_x = math.cos(t_x * math.pi / 2.0)
            alpha = int(max(0.0, min(1.0, alpha_y * alpha_x)) * 255)
            if alpha:
                pixels[x, y] = (color[0], color[1], color[2], alpha)
    return image


@lru_cache(maxsize=16)
def _make_sparkles(width: int, height: int, seed: int) -> Image.Image:
    """程序生成光柱内的随机小亮条（5★ / 6★，按干员名作种子保证同一张卡稳定）。"""
    rng = random.Random(seed)
    layer = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    for _ in range(12):
        bar_w = rng.randint(3, 6)
        bar_h = rng.randint(8, 20)
        center_x = rng.randint(bar_w // 2, max(bar_w // 2 + 1, width - bar_w // 2 - 1))
        center_y = rng.randint(bar_h // 2, max(bar_h // 2 + 1, height - bar_h // 2 - 1))
        alpha = rng.randint(150, 230)
        draw.ellipse(
            (
                center_x - bar_w / 2,
                center_y - bar_h / 2,
                center_x + bar_w / 2,
                center_y + bar_h / 2,
            ),
            fill=(255, 255, 255, alpha),
        )
    return layer.filter(ImageFilter.GaussianBlur(1.2))


def _tint_image(image: Image.Image, color) -> Image.Image:
    """把黑白纹理整体染成指定颜色，保留原有的明暗与 alpha 形状。"""
    source = image.convert('RGBA')
    _, _, _, alpha = source.split()
    colored = Image.new('RGBA', source.size, tuple(color[:3]) + (0,))
    colored.putalpha(alpha)
    return colored


def _resolve_light(entry: dict, star_level: int, seed: int) -> Image.Image:
    """按布局条目解析光效图层（素材贴图或程序生成图）。"""
    file_name = entry['file']
    if file_name == '__sparkles__':
        size = entry.get('size', (400, 565))
        return _make_sparkles(int(size[0]), int(size[1]), seed)
    if file_name == '__top_glow__':
        size = entry.get('size', (400, 180))
        return _make_top_glow(star_level, int(size[0]), int(size[1]))
    if file_name == 'star_light.png':
        return _colored_star_light()
    image = _load_ui_image(file_name)
    if entry.get('tint') is not None:
        return _tint_image(image, entry['tint'])
    return image


def _blend_onto(
    canvas: Image.Image,
    overlay: Image.Image,
    opacity: float = 1.0,
    blend_mode: str = 'NORMAL',
) -> None:
    """把 overlay 按透明度与混合模式合成到 canvas（同尺寸，就地修改）。

    只对 overlay 非透明区域（bbox）做混合，避免整张 1024x576 画布反复 convert/screen。
    """
    if opacity >= 1.0 and blend_mode == 'NORMAL':
        canvas.alpha_composite(overlay)
        return

    box = overlay.getbbox()
    if box is None:
        return
    region = canvas.crop(box)
    overlay_region = overlay.crop(box).convert('RGBA')
    base_rgb = region.convert('RGB')
    overlay_rgb = overlay_region.convert('RGB')
    if blend_mode == 'SCREEN':
        mixed = ImageChops.screen(base_rgb, overlay_rgb)
    else:
        mixed = overlay_rgb.copy()

    blended = mixed.convert('RGBA')
    alpha = overlay_region.getchannel('A')
    if opacity < 1.0:
        alpha = alpha.point(lambda value: int(value * opacity))
    blended.putalpha(alpha)
    region.alpha_composite(blended)
    canvas.paste(region, (box[0], box[1]))


def _scaled_light(overlay: Image.Image, target_w: int, target_h: int, angle: float | None) -> Image.Image:
    """按目标尺寸缩放/旋转光效贴图，并按 (素材对象, 尺寸, 角度) 缓存结果。"""
    key = (id(overlay), target_w, target_h, angle or 0)
    scaled = _light_scale_cache.get(key)
    if scaled is None:
        scaled = overlay.resize((target_w, target_h), Image.Resampling.LANCZOS)
        if angle:
            scaled = scaled.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
        if len(_light_scale_cache) >= 128:
            _light_scale_cache.clear()
        _light_scale_cache[key] = scaled
    return scaled


def _clip_to_box(image: Image.Image, paste_x: int, paste_y: int, box) -> Image.Image:
    """把画布坐标系 box 之外的像素 alpha 清零。"""
    image_w, image_h = image.size
    left = max(paste_x, box[0])
    top = max(paste_y, box[1])
    right = min(paste_x + image_w, box[2])
    bottom = min(paste_y + image_h, box[3])
    if right <= left or bottom <= top:
        return Image.new('RGBA', (image_w, image_h), (0, 0, 0, 0))
    mask = Image.new('L', (image_w, image_h), 0)
    mask.paste(
        255,
        (int(left - paste_x), int(top - paste_y), int(right - paste_x), int(bottom - paste_y)),
    )
    clipped = image.copy()
    clipped.putalpha(ImageChops.multiply(image.getchannel('A'), mask))
    return clipped


def _paste_light(
    canvas: Image.Image,
    overlay: Image.Image,
    ref_w: int,
    ref_h: int,
    params: dict,
    ref_center: tuple,
    zoom: float = 1.0,
) -> None:
    """按布局参数把一个光效贴到 canvas 上（以 ref_center 为卡片中心，可缩放并裁剪）。"""
    target_size = params.get('size')
    if target_size is not None:
        target_w = max(1, int(target_size[0] * zoom))
        target_h = max(1, int(target_size[1] * zoom))
    else:
        scale = params.get('scale', 1.0)
        target_w = max(1, int(ref_w * zoom * scale))
        target_h = max(1, int(overlay.height * target_w / overlay.width))
    scaled = _scaled_light(overlay, target_w, target_h, params.get('angle'))

    offset_x, offset_y = params.get('pos', (0, 0))
    center_x, center_y = ref_center
    paste_x = int(center_x - scaled.width / 2.0 + offset_x * zoom)
    paste_y = int(center_y - scaled.height / 2.0 + offset_y * zoom)

    clip_box = params.get('clip_box')
    if clip_box is not None:
        box_width = clip_box[0] * zoom
        box_height = clip_box[1] * zoom
        box_center_x = center_x + clip_box[2] * zoom
        box_center_y = center_y + clip_box[3] * zoom
        box = (
            box_center_x - box_width / 2.0,
            box_center_y - box_height / 2.0,
            box_center_x + box_width / 2.0,
            box_center_y + box_height / 2.0,
        )
        scaled = _clip_to_box(scaled, paste_x, paste_y, box)

    opacity = params.get('opacity', 1.0)
    blend_mode = params.get('blend', 'NORMAL')
    if opacity >= 1.0 and blend_mode == 'NORMAL':
        canvas.paste(scaled, (paste_x, paste_y), scaled)
        return
    tmp = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
    tmp.paste(scaled, (paste_x, paste_y), scaled)
    _blend_onto(canvas, tmp, opacity, blend_mode)


def _apply_light_effects(
    canvas: Image.Image,
    star_level: int,
    ref_w: int,
    ref_h: int,
    center: tuple,
    zoom: float,
    seed: int,
) -> None:
    """按星级在卡片下层叠加光效（4★ / 5★）。"""
    for entry in LIGHT_LAYOUT.get(star_level, ()):
        overlay = _resolve_light(entry, star_level, seed)
        _paste_light(canvas, overlay, ref_w, ref_h, entry, center, zoom)


def _draw_six_light_band(canvas: Image.Image, card_x: int, visible_width: int) -> None:
    """按卡片实际可见宽度绘制 6★ 光柱 + 网点光带（上下两段，与卡片左缘对齐）。

    十连卡片相邻重叠 CARD_GAP 像素：除最后一张外，卡片右缘会被下一张卡片盖住，
    可见宽度为 CARD_WIDTH + CARD_GAP；光带宽度跟随可见宽度，避免右侧多出一截造成错位。
    """
    scale = visible_width / SIX_BAND_BASE_WIDTH
    half_height = max(1, int(round(256 * scale)))
    beam = _load_ui_image('six_beam.png')
    tail = _load_ui_image('six_tail.png')

    beam_w = max(1, int(round(beam.width * scale)))
    up = beam.crop((0, 0, beam.width, 256)).resize((beam_w, half_height), Image.Resampling.LANCZOS)
    down = beam.crop((0, 256, beam.width, 512)).resize((beam_w, half_height), Image.Resampling.LANCZOS)
    canvas.paste(up, (card_x, 0), up)
    canvas.paste(down, (card_x, CANVAS_HEIGHT - half_height), down)

    tail_w = max(1, int(round(tail.width * scale)))
    tail_top = tail.resize((tail_w, half_height), Image.Resampling.LANCZOS)
    tail_bottom = tail_top.rotate(180)
    canvas.paste(tail_top, (card_x, 0), tail_top)
    canvas.paste(tail_bottom, (card_x, CANVAS_HEIGHT - half_height), tail_bottom)


# ---------------------------------------------------------------------------
# 卡片绘制
# ---------------------------------------------------------------------------
def _draw_placeholder_name(card: Image.Image, name: str, profession: str) -> None:
    """半身像缺失时在卡背上写干员名与职业；没有中文字体时不写，避免绘制报错。"""
    if find_font_path() is None:
        return
    draw = ImageDraw.Draw(card)
    font_size = max(18, int(CARD_BASE_WIDTH * 0.16))
    name_length = max(len(name), 3)
    if name_length > 3:
        font_size = max(14, int(font_size * 3 / name_length))
    font = load_font(font_size)
    bbox = draw.textbbox((0, 0), name, font=font, stroke_width=1)
    text_x = (CARD_BASE_WIDTH - (bbox[2] - bbox[0])) / 2 - bbox[0]
    text_y = (CARD_BASE_HEIGHT - (bbox[3] - bbox[1])) / 2 - bbox[1]
    draw.text(
        (text_x, text_y),
        name,
        font=font,
        fill=(255, 255, 255),
        stroke_width=1,
        stroke_fill=(0, 0, 0),
    )
    if profession:
        profession_font = load_font(14)
        prof_bbox = draw.textbbox((0, 0), profession, font=profession_font)
        draw.text(
            ((CARD_BASE_WIDTH - (prof_bbox[2] - prof_bbox[0])) / 2 - prof_bbox[0], CARD_BASE_HEIGHT - 46),
            profession,
            font=profession_font,
            fill=(236, 236, 236),
        )


def _composite_card(operator: Operator, avatar: Image.Image | None) -> Image.Image:
    """合成一张干员卡片（144x392 基准），再缩放到十连卡片尺寸 112x305。"""
    rarity = operator.rarity
    card = Image.new('RGBA', (CARD_BASE_WIDTH, CARD_BASE_HEIGHT), (0, 0, 0, 0))
    card_back = _load_ui_image(CARD_BACK_FILES.get(rarity, CARD_BACK_FILES[3]))
    card.alpha_composite(card_back.resize((CARD_BASE_WIDTH, CARD_BASE_HEIGHT), Image.Resampling.LANCZOS))

    if avatar is not None:
        scale = CARD_BASE_HEIGHT / avatar.height
        avatar_width = max(1, round(avatar.width * scale))
        resized_avatar = avatar.resize((avatar_width, CARD_BASE_HEIGHT), Image.Resampling.LANCZOS)
        layer = Image.new('RGBA', (CARD_BASE_WIDTH, CARD_BASE_HEIGHT), (0, 0, 0, 0))
        layer.paste(resized_avatar, ((CARD_BASE_WIDTH - avatar_width) // 2, 0), resized_avatar)
        card.alpha_composite(layer)
    else:
        _draw_placeholder_name(card, operator.name, operator.profession)

    return card.resize((CARD_WIDTH, CARD_HEIGHT), Image.Resampling.LANCZOS)


def _draw_star_strip(
    canvas: Image.Image,
    star_level: int,
    card_x: int,
    card_y: int,
    card_width: int,
    zoom: float = 1.0,
) -> None:
    """在卡片上沿上方绘制星级条（可溢出卡片框）。"""
    file_name = STAR_FILES.get(star_level)
    if file_name is None:
        return
    strip = _load_ui_image(file_name)
    strip_w, strip_h = strip.size
    star_count = max(1, star_level)
    target_w = int(round((star_count * STAR_STAR_SIZE + (star_count - 1) * STAR_GAP) * zoom))
    target_h = max(1, int(round(strip_h * target_w / strip_w)))
    resized = strip.resize((target_w, target_h), Image.Resampling.LANCZOS)
    x = card_x + (card_width - target_w) // 2
    y = int(card_y + STAR_STRIP_TOP * zoom)
    canvas.paste(resized, (x, y), resized)


def _draw_profession_icon(
    canvas: Image.Image,
    operator: Operator,
    card_x: int,
    card_y: int,
    card_w: int,
    card_h: int,
    zoom: float = 1.0,
) -> None:
    """在卡片底部绘制职业图标（底部略微溢出卡片）。"""
    if not operator.profession:
        return
    try:
        icon = _load_ui_image(os.path.join('profession', operator.profession + '.png'))
    except FileNotFoundError:
        utils.error_log(utils.get_runtime_proc(), f'缺少职业图标素材：{operator.profession}')
        return
    size = max(1, int(round(PROFESSION_ICON_SIZE * zoom)))
    resized = icon.resize((size, size), Image.Resampling.LANCZOS)
    x = card_x + (card_w - size) // 2
    y = int(card_y + card_h - size + PROFESSION_ICON_OVERFLOW * zoom)
    canvas.paste(resized, (x, y), resized)


# ---------------------------------------------------------------------------
# 单抽：原版「获得干员」结算画面
# ---------------------------------------------------------------------------
def _center_point(pos: tuple) -> tuple:
    """把相对画布中心的偏移换算成绝对坐标。"""
    return CANVAS_WIDTH / 2.0 + pos[0], CANVAS_HEIGHT / 2.0 + pos[1]


def _paste_single_image(
    canvas: Image.Image,
    file_name: str,
    pos: tuple,
    size: tuple | None = None,
    size_percent: float | None = None,
    rotated: bool = False,
    tint: tuple | None = None,
) -> None:
    """按「中心相对画布中心的偏移」把素材贴到画布上（可缩放 / 翻转 180° / 染色）。"""
    image = _load_ui_image(file_name)
    if size is not None:
        target_w = max(1, int(size[0]))
        target_h = max(1, int(size[1]))
    elif size_percent is not None:
        scale = float(size_percent) / 100.0
        target_w = max(1, int(round(image.width * scale)))
        target_h = max(1, int(round(image.height * scale)))
    else:
        target_w, target_h = image.size
    if (target_w, target_h) != image.size:
        image = image.resize((target_w, target_h), Image.Resampling.LANCZOS)
    if rotated:
        image = image.rotate(180)
    if tint is not None:
        image = _tint_image(image, tint)
    center_x, center_y = _center_point(pos)
    x = int(center_x - target_w / 2.0)
    y = int(center_y - target_h / 2.0)
    canvas.paste(image, (x, y), image)


_portrait_resize_cache: dict = {}


def _draw_single_portrait(canvas: Image.Image, art: Image.Image, pos: tuple, height_ratio: float) -> None:
    """把精英 1 立绘按画布高度比例缩放后，以 pos 为中心贴到画布。

    按 (立绘对象, 目标高度) 缓存缩放结果，避免同一立绘每次单抽都重新做 LANCZOS 缩放。
    """
    target_h = max(1, int(CANVAS_HEIGHT * height_ratio))
    cache_key = (id(art), target_h)
    cached = _portrait_resize_cache.get(cache_key)
    if cached is not None and cached[0] is art:
        resized = cached[1]
    else:
        target_w = max(1, int(round(art.width * target_h / art.height)))
        resized = art.resize((target_w, target_h), Image.Resampling.LANCZOS)
        if len(_portrait_resize_cache) >= 8:
            _portrait_resize_cache.clear()
        _portrait_resize_cache[cache_key] = (art, resized)
    center_x, center_y = _center_point(pos)
    canvas.paste(resized, (int(center_x - resized.width / 2.0), int(center_y - target_h / 2.0)), resized)


BEAM_TEMPLATE_SIZE = (32, 96)


@lru_cache(maxsize=16)
def _beam_template(
    color: tuple,
    flat_ratio: float,
    softness_x: float,
    softness_y: float,
    opacity: float,
) -> Image.Image:
    """生成小尺寸光柱模板（按归一化坐标算一次），供不同尺寸的拖尾光柱缩放复用。"""
    width, height = BEAM_TEMPLATE_SIZE
    image = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    pixels = image.load()
    half_w = max(1.0, (width - 1) / 2.0)
    half_h = max(1.0, (height - 1) / 2.0)
    for y in range(height):
        dy = abs(y - (height - 1) / 2.0) / half_h
        alpha_y = max(0.0, 1.0 - dy) ** softness_y
        for x in range(width):
            dx = abs(x - (width - 1) / 2.0) / half_w
            if dx <= flat_ratio:
                alpha_x = 1.0
            else:
                alpha_x = max(0.0, (1.0 - dx) / (1.0 - flat_ratio)) ** softness_x
            alpha = int(alpha_x * alpha_y * opacity * 255)
            if alpha:
                pixels[x, y] = (color[0], color[1], color[2], alpha)
    return image


def _make_single_beam(
    width: int,
    height: int,
    color: tuple,
    flat_ratio: float,
    softness_x: float,
    softness_y: float,
    opacity: float,
) -> Image.Image:
    """程序生成装饰星拖尾的柔和光柱（横向平顶 + 纵向渐隐）。"""
    template = _beam_template(tuple(color), flat_ratio, softness_x, softness_y, opacity)
    return template.resize((max(1, int(width)), max(1, int(height))), Image.Resampling.BILINEAR)


def _draw_single_beam(canvas: Image.Image, beam: Image.Image, pos: tuple) -> None:
    """把光柱以 SCREEN 混合叠加到画布（中心在 pos 对应的画布坐标）。"""
    center_x, center_y = _center_point(pos)
    x = int(center_x - beam.width / 2.0)
    y = int(center_y - beam.height / 2.0)
    layer = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
    layer.paste(beam, (x, y), beam)
    _blend_onto(canvas, layer, 1.0, 'SCREEN')


def _draw_single_text(
    canvas: Image.Image,
    text: str,
    x: int,
    center_y: int,
    font_size: int,
    bold: bool,
    uppercase: bool = False,
    max_width: int | None = None,
) -> None:
    """绘制白字黑描边文本（左对齐、垂直居中），画到透明图层再合成。"""
    if not text:
        return
    if uppercase:
        text = text.upper()
    font = load_single_font(font_size, bold)
    layer = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    bbox = draw.textbbox((0, 0), text, font=font, stroke_width=1)
    text_width = bbox[2] - bbox[0]
    if max_width is not None and text_width > max_width:
        font_size = max(12, int(font_size * max_width / text_width))
        font = load_single_font(font_size, bold)
        bbox = draw.textbbox((0, 0), text, font=font, stroke_width=1)
    text_x = x - bbox[0]
    text_y = center_y - (bbox[3] - bbox[1]) / 2.0 - bbox[1]
    draw.text(
        (text_x, text_y),
        text,
        font=font,
        fill=(255, 255, 255, 255),
        stroke_width=1,
        stroke_fill=(0, 0, 0, 80),
    )
    canvas.alpha_composite(layer)


def _draw_single_stars(canvas: Image.Image, rarity: int, pos: tuple, size_percent: float, gap: int) -> None:
    """绘制干员星级五角星（数量 = 星级，左对齐排布）。"""
    star_image = _load_ui_image(SINGLE_STAR_FILE)
    scale = float(size_percent) / 100.0
    target_w = max(1, int(round(star_image.width * scale)))
    target_h = max(1, int(round(star_image.height * scale)))
    star = star_image.resize((target_w, target_h), Image.Resampling.LANCZOS)
    count = max(1, int(rarity))
    start_x, center_y = _center_point(pos)
    top = int(center_y - target_h / 2.0)
    for index in range(count):
        x = int(start_x + index * (target_w + gap))
        canvas.paste(star, (x, top), star)


def _draw_single_bottom_fade(canvas: Image.Image) -> None:
    """底部黑色渐变遮罩：底部纯黑段 + 向上渐隐段。"""
    height = CANVAS_HEIGHT
    solid_top = height - SINGLE_BOTTOM_FADE_SOLID
    fade_top = solid_top - SINGLE_BOTTOM_FADE_HEIGHT
    layer = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    for y in range(max(0, fade_top), height):
        if y >= solid_top:
            alpha = 255
        else:
            ratio = (y - fade_top) / max(1, SINGLE_BOTTOM_FADE_HEIGHT)
            alpha = int(255 * ratio)
        draw.line((0, y, CANVAS_WIDTH, y), fill=(0, 0, 0, alpha))
    canvas.alpha_composite(layer)


def _apply_single_vignette(canvas: Image.Image) -> None:
    """椭圆暗角打光：中心区域保持亮度，向外围渐暗。"""
    ellipse_w, ellipse_h = SINGLE_VIGNETTE_SIZE
    gradient = Image.radial_gradient('L').resize((ellipse_w, ellipse_h), Image.Resampling.BILINEAR)
    left = (ellipse_w - CANVAS_WIDTH) // 2
    top = (ellipse_h - CANVAS_HEIGHT) // 2
    distance_mask = gradient.crop((left, top, left + CANVAS_WIDTH, top + CANVAS_HEIGHT))
    inner = 1.0 - SINGLE_VIGNETTE_FEATHER
    lut = []
    for value in range(256):
        distance = value / 255.0
        ratio = max(0.0, min(1.0, (distance - inner) / SINGLE_VIGNETTE_FEATHER))
        ratio = ratio**SINGLE_VIGNETTE_POWER
        lut.append(int(ratio * SINGLE_VIGNETTE_DARKNESS * 255))
    alpha_mask = distance_mask.point(lut)
    vignette = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
    vignette.putalpha(alpha_mask)
    canvas.alpha_composite(vignette)


def _draw_single_element(canvas: Image.Image, element: dict) -> None:
    """按元素类型分派单抽画面元素绘制。"""
    kind = element['kind']
    if kind == 'background':
        background = _load_ui_image(SINGLE_BACKGROUND_FILE)
        if background.size != (CANVAS_WIDTH, CANVAS_HEIGHT):
            background = background.resize((CANVAS_WIDTH, CANVAS_HEIGHT), Image.Resampling.LANCZOS)
        canvas.alpha_composite(background)
    elif kind == 'image':
        _paste_single_image(
            canvas,
            element['file'],
            element['pos'],
            size=element.get('size'),
            size_percent=element.get('size_percent'),
            rotated=element.get('rotated', False),
            tint=element.get('tint'),
        )
    elif kind == 'portrait':
        _draw_single_portrait(canvas, element['image'], element['pos'], SINGLE_PORTRAIT_HEIGHT_RATIO)
    elif kind == 'beam':
        _draw_single_beam(canvas, element['image'], element['pos'])
    elif kind == 'text':
        _draw_single_text(
            canvas,
            element['text'],
            element['x'],
            element['y'],
            element['font_size'],
            bold=True,
            uppercase=element.get('uppercase', False),
            max_width=element.get('max_width'),
        )
    elif kind == 'stars':
        _draw_single_stars(canvas, element['rarity'], element['pos'], element['size_percent'], element['gap'])
    elif kind == 'bottom_fade':
        _draw_single_bottom_fade(canvas)


def _compose_single_scene(canvas: Image.Image, operator: Operator, art_dir: str) -> bool:
    """绘制原版「获得干员」单抽结算画面；缺字体或精一立绘时返回 False 由调用方回退。"""
    if find_font_path() is None:
        return False
    art = _load_elite_art(operator, art_dir)
    if art is None:
        return False

    elements: list[dict] = [
        {'layer': SINGLE_LAYER_BACKGROUND, 'kind': 'background'},
        {
            'layer': SINGLE_LAYER_RADIAL,
            'kind': 'image',
            'file': SINGLE_RADIAL_FILE,
            'pos': SINGLE_RADIAL_POS,
            'size_percent': SINGLE_RADIAL_SIZE_PERCENT,
        },
    ]

    # 随机装饰星与拖尾光柱（按干员 char_id 固定随机种子，保证同一干员画面稳定）
    rng = random.Random(zlib.crc32(operator.char_id.encode('utf-8')))
    for star_config in DECO_STAR_CONFIG:
        star_file = DECO_STAR_FILES[star_config['key']]
        star_image = _load_ui_image(star_file)
        for _ in range(star_config['count']):
            pos_x = rng.uniform(*DECO_RANDOM_X)
            pos_y = rng.uniform(*DECO_RANDOM_Y)
            size_percent = rng.uniform(*DECO_SIZE_RANGE)
            rotated = rng.random() < star_config['rotate_chance']
            layer = star_config.get('rotated_layer', star_config['layer']) if rotated else star_config['layer']
            if rotated:
                pos_x += DECO_ROTATED_OFFSET[0]
                pos_y += DECO_ROTATED_OFFSET[1]
            elements.append({
                'layer': layer,
                'kind': 'image',
                'file': star_file,
                'pos': (pos_x, pos_y),
                'size_percent': size_percent,
                'rotated': rotated,
                'tint': DECO_ROTATED_TINT if rotated else None,
            })
            if rng.random() < DECO_TRAIL_CHANCE:
                scale = size_percent / 100.0
                beam_width = max(1, int(star_image.width * scale * star_config['beam_ratio']))
                beam_height = max(1, int(star_image.height * scale * DECO_TRAIL_HEIGHT_RATIO))
                beam = _make_single_beam(
                    beam_width,
                    beam_height,
                    DECO_ROTATED_TINT if rotated else (255, 255, 255),
                    DECO_TRAIL_FLAT_RATIO,
                    DECO_TRAIL_SOFTNESS_X,
                    DECO_TRAIL_SOFTNESS_Y,
                    DECO_TRAIL_OPACITY,
                )
                elements.append({'layer': layer + 0.5, 'kind': 'beam', 'image': beam, 'pos': (pos_x, pos_y)})

    if operator.camp_logo:
        elements.append({
            'layer': SINGLE_LAYER_CAMP_LOGO,
            'kind': 'image',
            'file': os.path.join('camp', operator.camp_logo),
            'pos': SINGLE_CAMP_LOGO_POS,
            'size': SINGLE_CAMP_LOGO_SIZE,
        })
    elements.append({
        'layer': SINGLE_LAYER_PORTRAIT,
        'kind': 'portrait',
        'image': art,
        'pos': SINGLE_PORTRAIT_POS,
    })
    if operator.profession:
        elements.append({
            'layer': SINGLE_LAYER_PROFESSION,
            'kind': 'image',
            'file': os.path.join('profession_labeled', operator.profession + '.png'),
            'pos': SINGLE_PROFESSION_POS,
            'size_percent': SINGLE_PROFESSION_SIZE_PERCENT,
        })
    elements.extend([
        {
            'layer': SINGLE_LAYER_NAME_EN,
            'kind': 'text',
            'text': operator.en_name,
            'x': SINGLE_NAME_X,
            'y': SINGLE_NAME_EN_Y,
            'font_size': SINGLE_NAME_EN_SIZE,
            'uppercase': True,
        },
        {
            'layer': SINGLE_LAYER_NAME_CN,
            'kind': 'text',
            'text': operator.name,
            'x': SINGLE_NAME_X,
            'y': SINGLE_NAME_CN_Y,
            'font_size': SINGLE_NAME_CN_SIZE,
            'max_width': SINGLE_NAME_MAX_WIDTH,
        },
        {
            'layer': SINGLE_LAYER_STARS,
            'kind': 'stars',
            'rarity': operator.rarity,
            'pos': SINGLE_STARS_POS,
            'size_percent': SINGLE_STARS_SIZE_PERCENT,
            'gap': SINGLE_STARS_GAP,
        },
        {'layer': SINGLE_LAYER_BOTTOM_FADE, 'kind': 'bottom_fade'},
    ])

    for element in sorted(elements, key=lambda item: item['layer'], reverse=True):
        _draw_single_element(canvas, element)
    _apply_single_vignette(canvas)
    return True


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------
def _compose_single_card(canvas: Image.Image, operator: Operator, avatar_dir: str) -> None:
    """单抽回退画面：把一张卡片按比例放大居中，光效/星级/职业图标同步放大。"""
    zoom = min(
        CANVAS_WIDTH * SINGLE_CARD_FILL / CARD_WIDTH,
        CANVAS_HEIGHT * SINGLE_CARD_FILL / CARD_HEIGHT,
    )
    card_w = max(1, int(round(CARD_WIDTH * zoom)))
    card_h = max(1, int(round(CARD_HEIGHT * zoom)))
    card_x = (CANVAS_WIDTH - card_w) // 2
    card_y = (CANVAS_HEIGHT - card_h) // 2
    card_center = (card_x + card_w / 2.0, card_y + card_h / 2.0)
    seed = zlib.crc32(operator.name.encode('utf-8'))

    if operator.rarity == 6:
        _draw_six_light_band(canvas, card_x, card_w)
    else:
        _apply_light_effects(canvas, operator.rarity, CARD_WIDTH, CARD_HEIGHT, card_center, zoom, seed)
    avatar = load_avatar(operator.char_id, avatar_dir, True)
    card = _composite_card(operator, avatar).resize((card_w, card_h), Image.Resampling.LANCZOS)
    canvas.paste(card, (card_x, card_y), card)
    _draw_star_strip(canvas, operator.rarity, card_x, card_y, card_w, zoom)
    _draw_profession_icon(canvas, operator, card_x, card_y, card_w, card_h, zoom)


def _compose_ten(canvas: Image.Image, results: list, avatar_dir: str) -> None:
    """十连：10 张卡片水平排列，逐张叠加光效、卡片、星级条与职业图标。"""
    count = len(results)
    total_width = count * CARD_WIDTH + (count - 1) * CARD_GAP
    start_x = (CANVAS_WIDTH - total_width) // 2
    card_y = (CANVAS_HEIGHT - CARD_HEIGHT) // 2
    avatars = _prefetch_avatars(results, avatar_dir)

    for index, operator in enumerate(results):
        card_x = start_x + index * (CARD_WIDTH + CARD_GAP)
        card_center = (card_x + CARD_WIDTH / 2.0, card_y + CARD_HEIGHT / 2.0)
        seed = zlib.crc32(operator.name.encode('utf-8'))
        if operator.rarity == 6:
            visible_width = CARD_WIDTH if index == count - 1 else CARD_WIDTH + CARD_GAP
            _draw_six_light_band(canvas, card_x, visible_width)
        else:
            _apply_light_effects(canvas, operator.rarity, CARD_WIDTH, CARD_HEIGHT, card_center, 1.0, seed)
        avatar = avatars.get(operator.char_id)
        card = _composite_card(operator, avatar)
        canvas.paste(card, (card_x, card_y), card)
        _draw_star_strip(canvas, operator.rarity, card_x, card_y, CARD_WIDTH, 1.0)
        _draw_profession_icon(canvas, operator, card_x, card_y, CARD_WIDTH, CARD_HEIGHT, 1.0)


def operator_from_profile(profile: dict) -> Operator:
    """把 operators.json 的干员档案字典转换为渲染用的 Operator。"""
    char_id = str(profile.get('char_id') or '').strip()
    if not char_id:
        raise ValueError('干员档案缺少 char_id')
    try:
        rarity = int(profile.get('rarity') or 0)
    except (TypeError, ValueError):
        rarity = 0
    return Operator(
        char_id=char_id,
        name=str(profile.get('name') or char_id),
        rarity=rarity,
        profession=str(profile.get('profession') or ''),
        en_name=str(profile.get('en_name') or ''),
        camp=str(profile.get('camp') or ''),
        camp_logo=str(profile.get('camp_logo') or ''),
    )


def render_single_profile(
    profile: dict,
    avatar_dir: str | None = None,
    art_dir: str | None = None,
) -> bytes:
    """按单抽「获得干员」结算画面渲染指定干员档案（用于猜干员答对展示）。"""
    return render_result(
        None,
        [operator_from_profile(profile)],
        None,
        avatar_dir=avatar_dir,
        art_dir=art_dir,
    )


def render_result(
    pool,
    results: list,
    state: dict | None = None,
    avatar_dir: str | None = None,
    art_dir: str | None = None,
) -> bytes:
    """把一次抽卡结果渲染成原版风格寻访结果图（JPEG 字节）。"""
    count = len(results)
    if count == 0:
        raise ValueError('抽卡结果为空')
    real_avatar_dir = avatar_dir or os.path.join(config.plugin_data_dir, config.avatar_folder_name)

    canvas = Image.new('RGBA', (CANVAS_WIDTH, CANVAS_HEIGHT), (0, 0, 0, 255))
    background = _load_ui_image(BACKGROUND_FILE)
    if background.size != (CANVAS_WIDTH, CANVAS_HEIGHT):
        background = background.resize((CANVAS_WIDTH, CANVAS_HEIGHT), Image.Resampling.LANCZOS)
    canvas.alpha_composite(background)

    if count == 1:
        real_art_dir = art_dir or os.path.join(config.plugin_data_dir, config.art_folder_name)
        if not _compose_single_scene(canvas, results[0], real_art_dir):
            _compose_single_card(canvas, results[0], real_avatar_dir)
    else:
        _compose_ten(canvas, results, real_avatar_dir)

    output = io.BytesIO()
    canvas.convert('RGB').save(output, format='JPEG', quality=92, subsampling=1)
    return output.getvalue()
