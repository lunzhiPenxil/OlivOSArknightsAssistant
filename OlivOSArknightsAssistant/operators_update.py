"""
从公开数据源抓取并构建干员档案数据（供干员查询 / 材料 / 公招 / 猜干员使用）。

数据源：
- 干员表、技能表、卡池表（公开招募名单）、物品表（材料名称与图标 ID）：
  Kengxxiao/ArknightsGameData 的 character_table.json / skill_table.json /
  gacha_table.json / item_table.json（jsDelivr 镜像，失败回退 gh-proxy）
- 干员英文名 / 子职业 / 阵营：PRTS Wiki cargoquery 接口

本模块在插件运行期（在线更新）与离线构建脚本（scripts/build_operators.py）中共用。
"""

import json
import re
import time
from pathlib import Path

import requests

from . import config, pools_update

CACHE_FILES = {
    'character_table.json': (
        'https://cdn.jsdelivr.net/gh/Kengxxiao/ArknightsGameData@master/zh_CN/gamedata/excel/character_table.json',
        'https://gh-proxy.com/https://raw.githubusercontent.com/'
        'Kengxxiao/ArknightsGameData/master/zh_CN/gamedata/excel/character_table.json',
    ),
    'skill_table.json': (
        'https://cdn.jsdelivr.net/gh/Kengxxiao/ArknightsGameData@master/zh_CN/gamedata/excel/skill_table.json',
        'https://gh-proxy.com/https://raw.githubusercontent.com/'
        'Kengxxiao/ArknightsGameData/master/zh_CN/gamedata/excel/skill_table.json',
    ),
    'gacha_table.json': (
        'https://cdn.jsdelivr.net/gh/Kengxxiao/ArknightsGameData@master/zh_CN/gamedata/excel/gacha_table.json',
        'https://gh-proxy.com/https://raw.githubusercontent.com/'
        'Kengxxiao/ArknightsGameData/master/zh_CN/gamedata/excel/gacha_table.json',
    ),
    'item_table.json': (
        'https://cdn.jsdelivr.net/gh/Kengxxiao/ArknightsGameData@master/zh_CN/gamedata/excel/item_table.json',
        'https://gh-proxy.com/https://raw.githubusercontent.com/'
        'Kengxxiao/ArknightsGameData/master/zh_CN/gamedata/excel/item_table.json',
    ),
}
PRTS_API = 'https://prts.wiki/api.php'
REQUEST_TIMEOUT = (10, 120)

PROFESSION_NAMES = {
    'PIONEER': '先锋',
    'WARRIOR': '近卫',
    'SNIPER': '狙击',
    'CASTER': '术师',
    'MEDIC': '医疗',
    'SUPPORT': '辅助',
    'SPECIAL': '特种',
    'TANK': '重装',
}
POSITION_NAMES = {'MELEE': '近战位', 'RANGED': '远程位'}
RARITY_MAP = {f'TIER_{index}': index for index in range(1, 7)}

_TAG_RE = re.compile(r'<[^>]+>')
_PLACEHOLDER_RE = re.compile(r'\{([^{}:]+)(?::([^{}]+))?\}')


def _emit(progress, message: str) -> None:
    if progress is not None:
        try:
            progress(message)
        except Exception:
            pass


def _timeout_pair(timeout) -> tuple:
    if isinstance(timeout, (tuple, list)) and len(timeout) == 2:
        return (float(timeout[0]), float(timeout[1]))
    return (5.0, float(timeout))


def load_json_cached(
    cache_dir: Path | None,
    name: str,
    urls: tuple,
    timeout=REQUEST_TIMEOUT,
    retries: int = 2,
    progress=None,
) -> dict:
    """读取缓存或从镜像下载 JSON（每个 URL 重试 retries 次）。"""
    cache_path = cache_dir / name if cache_dir else None
    if cache_path is not None and cache_path.is_file():
        _emit(progress, f'读取缓存 {cache_path}')
        with cache_path.open(encoding='utf-8') as handle:
            return json.load(handle)
    timeout_pair = _timeout_pair(timeout)
    last_error: Exception | None = None
    for url in urls:
        for attempt in range(retries):
            try:
                response = requests.get(url, timeout=timeout_pair)
                response.raise_for_status()
                data = response.json()
                if isinstance(data, dict):
                    if cache_path is not None:
                        cache_path.parent.mkdir(parents=True, exist_ok=True)
                        with cache_path.open('w', encoding='utf-8') as handle:
                            json.dump(data, handle, ensure_ascii=False)
                    return data
                last_error = ValueError('数据格式异常')
            except (requests.RequestException, ValueError) as exception_object:
                last_error = exception_object
            if attempt + 1 < retries:
                wait_seconds = 2 * (attempt + 1)
                _emit(progress, f'{name} 下载失败（{last_error!r}），{wait_seconds} 秒后重试')
                time.sleep(wait_seconds)
    raise RuntimeError(f'{name} 下载失败：{last_error}')


def fetch_prts_meta(char_ids: list[str], timeout=REQUEST_TIMEOUT, attempts: int = 3, progress=None) -> dict[str, dict]:
    """通过 PRTS cargoquery 批量查询干员英文名 / 子职业 / 阵营。"""
    meta: dict[str, dict] = {}
    timeout_pair = _timeout_pair(timeout)
    chunk_size = 50
    for start in range(0, len(char_ids), chunk_size):
        chunk = char_ids[start : start + chunk_size]
        where = 'chara.charId IN (' + ', '.join("'" + char_id + "'" for char_id in chunk) + ')'
        params = {
            'action': 'cargoquery',
            'format': 'json',
            'tables': 'chara',
            'fields': ('chara.charId=charId, chara.en=en, chara.subProfession=subProfession, chara.logo=logo'),
            'where': where,
            'limit': '500',
        }
        payload = None
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                response = requests.get(PRTS_API, params=params, timeout=timeout_pair)
                response.raise_for_status()
                data = response.json()
                if isinstance(data, dict) and 'cargoquery' in data:
                    payload = data
                    break
                last_error = ValueError('PRTS 返回格式异常')
            except (requests.RequestException, ValueError) as exception_object:
                last_error = exception_object
            if attempt + 1 < attempts:
                wait_seconds = 2 * (attempt + 1)
                _emit(progress, f'PRTS 干员元数据请求失败（{last_error!r}），{wait_seconds} 秒后重试')
                time.sleep(wait_seconds)
        if payload is None:
            raise RuntimeError(f'PRTS 干员元数据请求失败：{last_error!r}')
        for row in payload.get('cargoquery') or []:
            title = row.get('title') or {}
            char_id = title.get('charId')
            if char_id:
                meta[char_id] = {
                    'en': str(title.get('en') or '').strip(),
                    'sub_profession': str(title.get('subProfession') or '').strip(),
                    'camp': str(title.get('logo') or '').strip(),
                }
    return meta


def format_value(value, fmt: str) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if fmt and fmt.endswith('%'):
            return f'{value * 100:.0f}%'
        if fmt:
            decimals = 0
            if '.' in fmt:
                decimals = len(fmt.split('.')[1].replace('%', ''))
            try:
                return f'{value:.{decimals}f}'
            except (TypeError, ValueError):
                pass
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
    return str(value)


def clean_text(text, blackboard: dict | None = None) -> str:
    """去掉游戏文本标记并解析 {placeholder} 占位符。"""
    if not text:
        return ''
    result = _TAG_RE.sub('', str(text).replace(chr(92) + 'n', ' '))
    if blackboard:

        def replace_placeholder(match):
            key = match.group(1)
            fmt = match.group(2) or ''
            if key in blackboard:
                return format_value(blackboard[key], fmt)
            return match.group(0)

        result = _PLACEHOLDER_RE.sub(replace_placeholder, result)
    result = _PLACEHOLDER_RE.sub('', result)
    return re.sub(r'\s+', ' ', result).strip()


def parse_recruit_pool(recruit_detail: str) -> dict[str, set[str]]:
    """解析 gacha_table.recruitDetail 中的公招干员名单，返回 {'1': {name...}, ...}。"""
    text = (recruit_detail or '').replace(chr(92) + 'n', '\n').replace('\r', '\n')
    pools: dict[str, set[str]] = {}
    star = 0
    for line in text.split('\n'):
        line = line.strip()
        if not line:
            continue
        if set(line) == {'★'}:
            star = len(line)
            pools.setdefault(str(star), set())
            continue
        if star and '----' not in line:
            for name in line.split(' / '):
                name = _TAG_RE.sub('', name).strip()
                if name:
                    pools[str(star)].add(name)
    return pools


def extract_talents(raw: dict) -> list[dict]:
    talents: list[dict] = []
    for talent in raw.get('talents') or []:
        candidates = talent.get('candidates') or []
        best = None
        best_key = (-1, -1)
        for candidate in candidates:
            if int(candidate.get('requiredPotentialRank') or 0) > 0:
                continue
            condition = candidate.get('unlockCondition') or {}
            phase_text = str(condition.get('phase') or 'PHASE_0')
            try:
                phase = int(phase_text.split('_')[-1])
            except ValueError:
                phase = 0
            key = (phase, int(condition.get('level') or 0))
            if key > best_key:
                best_key = key
                best = candidate
        if best is None and candidates:
            best = candidates[-1]
        if best is None:
            continue
        name = clean_text(best.get('name'))
        description = clean_text(best.get('description'))
        if name or description:
            talents.append({'name': name, 'description': description})
    return talents


def extract_skills(raw: dict, skill_table: dict, item_table: dict) -> list[dict]:
    skills: list[dict] = []
    for item in raw.get('skills') or []:
        skill_data = skill_table.get(item.get('skillId') or '') or {}
        levels = skill_data.get('levels') or []
        if not levels:
            continue
        level = levels[min(6, len(levels) - 1)]
        blackboard = {
            entry.get('key'): entry.get('value') for entry in (level.get('blackboard') or []) if entry.get('key')
        }
        sp_data = level.get('spData') or {}
        mastery = [
            extract_costs(condition.get('levelUpCost'), item_table) for condition in (item.get('levelUpCostCond') or [])
        ]
        skills.append({
            'name': clean_text(level.get('name')),
            'description': clean_text(level.get('description'), blackboard),
            'sp_cost': int(sp_data.get('spCost') or 0),
            'init_sp': int(sp_data.get('initSp') or 0),
            'duration': float(level.get('duration') or 0),
            'sp_type': str(sp_data.get('spType') or ''),
            'skill_type': str(level.get('skillType') or ''),
            'mastery': mastery,
        })
    return skills


def item_name(item_table: dict, item_id: str) -> str:
    item = (item_table.get('items') or {}).get(str(item_id)) or {}
    return str(item.get('name') or item_id)


def item_icon_id(item_table: dict, item_id: str) -> str:
    item = (item_table.get('items') or {}).get(str(item_id)) or {}
    return str(item.get('iconId') or '')


def extract_costs(costs, item_table: dict) -> list[dict]:
    """把 [{id, count, type}] 格式的消耗转成 [{name, count, icon_id}]（按名称合并）。"""
    merged: dict[str, dict] = {}
    for cost in costs or []:
        count = int(cost.get('count') or 0)
        if count <= 0:
            continue
        item_id = str(cost.get('id') or '')
        name = item_name(item_table, item_id)
        icon_id = item_icon_id(item_table, item_id)
        entry = merged.get(name)
        if entry is None:
            merged[name] = {'name': name, 'count': count, 'icon_id': icon_id}
        else:
            entry['count'] += count
            if not entry['icon_id'] and icon_id:
                entry['icon_id'] = icon_id
    return list(merged.values())


def extract_materials(raw: dict, item_table: dict) -> dict:
    """提取精英化与技能 1→7 级的材料消耗（技能专精材料放在每个技能的 mastery 字段）。"""
    elite: list[dict] = []
    phases = raw.get('phases') or []
    labels = {1: '精英一', 2: '精英二'}
    for stage in (1, 2):
        if stage >= len(phases):
            continue
        costs = extract_costs(phases[stage].get('evolveCost'), item_table)
        if costs:
            elite.append({'stage': stage, 'label': labels[stage], 'costs': costs})

    totals: dict[str, dict] = {}
    for entry in raw.get('allSkillLvlup') or []:
        for cost in extract_costs(entry.get('lvlUpCost'), item_table):
            existing = totals.get(cost['name'])
            if existing is None:
                totals[cost['name']] = {
                    'name': cost['name'],
                    'count': cost['count'],
                    'icon_id': cost.get('icon_id', ''),
                }
            else:
                existing['count'] += cost['count']
                if not existing['icon_id'] and cost.get('icon_id'):
                    existing['icon_id'] = cost['icon_id']
    skill_levels = list(totals.values())
    return {'elite': elite, 'skill_levels': skill_levels}


def extract_stats(raw: dict) -> dict:
    phases = raw.get('phases') or []
    if not phases:
        return {}
    last_phase = phases[-1]
    frames = last_phase.get('attributesKeyFrames') or []
    data = (frames[-1].get('data') if frames else {}) or {}
    return {
        'max_level': int(last_phase.get('maxLevel') or 0),
        'hp': int(data.get('maxHp') or 0),
        'atk': int(data.get('atk') or 0),
        'def': int(data.get('def') or 0),
        'res': data.get('magicResistance') or 0,
        'cost': int(data.get('cost') or 0),
        'block': int(data.get('blockCnt') or 0),
        'interval': data.get('baseAttackTime') or 0,
        'respawn': data.get('respawnTime') or 0,
    }


def build_operators(
    character_table: dict,
    skill_table: dict,
    gacha_table: dict,
    item_table: dict,
    prts_meta: dict,
    camp_logo_map: dict,
    default_camp_logo: str,
) -> dict:
    recruit_names = parse_recruit_pool(gacha_table.get('recruitDetail') or '')

    entries: dict[str, dict] = {}
    for char_id, raw in character_table.items():
        profession_code = raw.get('profession') or ''
        if profession_code not in PROFESSION_NAMES:
            continue
        name = (raw.get('name') or '').strip()
        if not name:
            continue
        rarity = RARITY_MAP.get(str(raw.get('rarity') or ''), 0)
        if rarity <= 0:
            continue
        meta = prts_meta.get(char_id) or {}
        camp = meta.get('camp') or ''
        entries[char_id] = {
            'char_id': char_id,
            'name': name,
            'en_name': (meta.get('en') or raw.get('appellation') or '').strip(),
            'rarity': rarity,
            'profession': PROFESSION_NAMES[profession_code],
            'sub_profession': meta.get('sub_profession') or '',
            'position': POSITION_NAMES.get(str(raw.get('position') or ''), ''),
            'camp': camp,
            'camp_logo': camp_logo_map.get(camp, default_camp_logo),
            'tags': [tag for tag in (raw.get('tagList') or []) if tag],
            'recruit': name in recruit_names.get(str(rarity), set()),
            'trait': clean_text(raw.get('description')),
            'obtain': clean_text(raw.get('itemObtainApproach')),
            'usage': clean_text(raw.get('itemUsage')),
            'is_not_obtainable': bool(raw.get('isNotObtainable')),
            'stats': extract_stats(raw),
            'talents': extract_talents(raw),
            'skills': extract_skills(raw, skill_table, item_table),
            'materials': extract_materials(raw, item_table),
        }

    ordered = dict(sorted(entries.items(), key=lambda item: (-item[1]['rarity'], item[1]['name'])))
    return {
        'version': config.operators_payload_version,
        'generated_at': int(time.time()),
        'source': (
            'ArknightsGameData character_table/skill_table/gacha_table/item_table (jsDelivr mirror) + PRTS cargoquery'
        ),
        'operators': ordered,
    }


def fetch_operator_payload(timeout=REQUEST_TIMEOUT, cache_dir: Path | None = None, progress=None) -> dict:
    """联网下载全部数据表并构建干员数据 payload（失败抛出异常）。"""
    cache_path = Path(cache_dir) if cache_dir else None
    _emit(progress, '加载干员表 / 技能表 / 卡池表 / 物品表')
    character_table = load_json_cached(
        cache_path, 'character_table.json', CACHE_FILES['character_table.json'], timeout, progress=progress
    )
    skill_table = load_json_cached(
        cache_path, 'skill_table.json', CACHE_FILES['skill_table.json'], timeout, progress=progress
    )
    gacha_table = load_json_cached(
        cache_path, 'gacha_table.json', CACHE_FILES['gacha_table.json'], timeout, progress=progress
    )
    item_table = load_json_cached(
        cache_path, 'item_table.json', CACHE_FILES['item_table.json'], timeout, progress=progress
    )

    char_ids = [
        char_id
        for char_id, raw in character_table.items()
        if raw.get('profession') in PROFESSION_NAMES
        and (raw.get('name') or '').strip()
        and str(raw.get('rarity') or '') in RARITY_MAP
    ]
    _emit(progress, f'查询 PRTS 干员元数据（{len(char_ids)} 名干员）')
    prts_meta = fetch_prts_meta(char_ids, timeout, progress=progress)
    _emit(progress, f'  命中 {len(prts_meta)} 名')

    return build_operators(
        character_table,
        skill_table,
        gacha_table,
        item_table,
        prts_meta,
        pools_update.CAMP_LOGO_MAP,
        pools_update.DEFAULT_CAMP_LOGO,
    )


def save_operator_payload(payload: dict, output_path) -> Path:
    """把干员数据 payload 以紧凑 JSON 写入指定路径。"""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='\n') as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(',', ':'))
        handle.write('\n')
    return path
