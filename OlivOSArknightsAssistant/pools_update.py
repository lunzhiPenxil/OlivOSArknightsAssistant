"""
从公开数据源抓取并构建卡池数据（支持多卡池）。

数据源（无需直连 GitHub，优先使用可访问的镜像/PRTS API）：
- 卡池元数据（名称 / 开放时间 / 规则类型）：
  Kengxxiao/ArknightsGameData 的 gacha_table.json（jsDelivr CDN，失败时回退 gh-proxy 镜像）
- 卡池详情（UP 干员与可用干员列表）：
  https://weedy.prts.wiki/gacha_table.json
- 干员信息（中文名 / 英文名 / 职业 / 阵营）：
  https://prts.wiki/api.php 的 cargoquery 接口（chara 表）

本模块只依赖标准库与 requests，不依赖插件内其它模块，可独立运行与单元测试。
"""

import time
from typing import Any

import requests

GACHA_INDEX_URLS = (
    'https://cdn.jsdelivr.net/gh/Kengxxiao/ArknightsGameData@master/zh_CN/gamedata/excel/gacha_table.json',
    'https://gh-proxy.com/https://raw.githubusercontent.com/'
    'Kengxxiao/ArknightsGameData/master/zh_CN/gamedata/excel/gacha_table.json',
)
GACHA_DETAILS_URL = 'https://weedy.prts.wiki/gacha_table.json'
PRTS_API = 'https://prts.wiki/api.php'
REQUEST_TIMEOUT = (5, 60)

STANDARD_RULE_TYPES = {'NORMAL', 'SINGLE'}

# 阵营中文名（PRTS chara.logo 字段）→ 阵营 Logo 文件名（与 data/ui/camp/ 对应）
CAMP_LOGO_MAP = {
    '罗德岛': 'logo_rhodes.png',
    '炎-龙门': 'logo_lungmen.png',
    '炎': 'logo_yan.png',
    '炎-岁': 'logo_sui.png',
    '龙门近卫局': 'logo_lgd.png',
    '乌萨斯': 'logo_ursus.png',
    '乌萨斯学生自治团': 'logo_student.png',
    '维多利亚': 'logo_victoria.png',
    '卡西米尔': 'logo_kazimierz.png',
    '谢拉格': 'logo_kjerag.png',
    '喀兰贸易': 'logo_karlan.png',
    '莱塔尼亚': 'logo_Leithanien.png',
    '拉特兰': 'logo_Laterano.png',
    '伊比利亚': 'logo_iberia.png',
    '叙拉古': 'logo_siracusa.png',
    '哥伦比亚': 'logo_columbia.png',
    '玻利瓦尔': 'logo_bolivar.png',
    '米诺斯': 'logo_minos.png',
    '萨尔贡': 'logo_sargon.png',
    '萨米': 'logo_sami.png',
    '东': 'logo_higashi.png',
    '雷姆必拓': 'logo_rim.png',
    '汐斯塔': 'logo_siesta.png',
    '塔拉': 'logo_tara.png',
    '阿戈尔': 'logo_egir.png',
    '企鹅物流': 'logo_penguin.png',
    '黑钢国际': 'logo_blacksteel.png',
    '莱茵生命': 'logo_rhine.png',
    '巴别塔': 'logo_babel.png',
    '使徒': 'logo_followers.png',
    '格拉斯哥帮': 'logo_glasgow.png',
    '深海猎人': 'logo_abyssal.png',
    '彩虹小队': 'logo_rainbow.png',
    '红松骑士团': 'logo_pinus.png',
    '莱欧斯小队': 'logo_laios.png',
    '鲤氏侦探事务所': 'logo_lee.png',
    '贾维团伙': 'logo_chiave.png',
    'Ave Mujica': 'logo_mujica.png',
    'S.W.E.E.P.': 'logo_sweep.png',
    '深池': 'logo_dublinn.png',
    '行动组A4': 'logo_action4.png',
    '行动预备组A1': 'logo_reserve1.png',
    '行动预备组A4': 'logo_reserve4.png',
    '行动预备组A6': 'logo_reserve6.png',
    # 无团队 / 精英干员 / 特殊联动阵营：按原版降级为罗德岛
    '无团队': 'logo_rhodes.png',
    '罗德岛-精英干员': 'logo_rhodes.png',
    'S.E.E.S.': 'logo_rhodes.png',
}
DEFAULT_CAMP_LOGO = 'logo_rhodes.png'


def _get_json(url: str, timeout=REQUEST_TIMEOUT, params: dict | None = None) -> Any:
    """GET 一个 JSON 文档；HTTP 或 JSON 错误向上抛出。"""
    response = requests.get(url, params=params, timeout=timeout)
    response.raise_for_status()
    return response.json()


def fetch_gacha_index(timeout=REQUEST_TIMEOUT) -> dict:
    """下载卡池元数据表（镜像按顺序回退）。"""
    last_error: Exception | None = None
    for url in GACHA_INDEX_URLS:
        try:
            data = _get_json(url, timeout=timeout)
            if isinstance(data, dict) and data.get('gachaPoolClient'):
                return data
            last_error = ValueError('卡池元数据格式异常')
        except (requests.RequestException, ValueError) as exception_object:
            last_error = exception_object
    raise RuntimeError(f'卡池元数据下载失败：{last_error}') from last_error


def fetch_gacha_details(timeout=REQUEST_TIMEOUT) -> dict:
    """下载 PRTS 卡池详情表（含 UP 干员与可用干员列表）。"""
    try:
        data = _get_json(GACHA_DETAILS_URL, timeout=timeout)
    except (requests.RequestException, ValueError) as exception_object:
        raise RuntimeError(f'卡池详情下载失败：{exception_object}') from exception_object
    if not isinstance(data, dict) or not data.get('gachaPoolClient'):
        raise RuntimeError('卡池详情格式异常')
    return data


def fetch_operator_meta(char_ids: list[str], timeout=REQUEST_TIMEOUT) -> dict[str, dict]:
    """通过 PRTS cargoquery 批量查询干员中文名 / 英文名 / 职业 / 阵营。"""
    meta: dict[str, dict] = {}
    chunk_size = 50
    for start in range(0, len(char_ids), chunk_size):
        chunk = char_ids[start : start + chunk_size]
        where = 'chara.charId IN (' + ', '.join("'" + char_id + "'" for char_id in chunk) + ')'
        params = {
            'action': 'cargoquery',
            'format': 'json',
            'tables': 'chara',
            'fields': ('chara.charId=charId, chara.cn=cn, chara.en=en, chara.profession=profession, chara.logo=logo'),
            'where': where,
            'limit': '500',
        }
        try:
            payload = _get_json(PRTS_API, timeout=timeout, params=params)
        except (requests.RequestException, ValueError) as exception_object:
            raise RuntimeError(f'干员信息下载失败：{exception_object}') from exception_object
        for row in payload.get('cargoquery') or []:
            title = row.get('title') or {}
            char_id = title.get('charId')
            if char_id and title.get('cn'):
                meta[char_id] = {
                    'name': str(title.get('cn')).strip(),
                    'en_name': str(title.get('en') or '').strip(),
                    'profession': str(title.get('profession') or '').strip(),
                    'camp': str(title.get('logo') or '').strip(),
                }
    return meta


def _operator_dict(char_id: str, operator_meta: dict) -> dict | None:
    info = operator_meta.get(char_id)
    if not info or not info.get('name'):
        return None
    camp = info.get('camp') or ''
    return {
        'char_id': char_id,
        'name': info['name'],
        'en_name': info.get('en_name', ''),
        'profession': info.get('profession', ''),
        'camp': camp,
        'camp_logo': CAMP_LOGO_MAP.get(camp, DEFAULT_CAMP_LOGO),
    }


def _pool_char_ids(metas: list[dict], details_by_id: dict) -> list[str]:
    """收集给定卡池涉及的全部 charId（UP / 常驻 / 加权干员）。"""
    char_ids: list[str] = []
    seen: set[str] = set()

    def add(char_id: Any) -> None:
        char_id = str(char_id or '')
        if char_id and char_id not in seen:
            seen.add(char_id)
            char_ids.append(char_id)

    for meta in metas:
        detail = details_by_id.get(meta.get('gachaPoolId')) or {}
        info = detail.get('detailInfo') or {}
        for item in (info.get('upCharInfo') or {}).get('perCharList') or []:
            for char_id in item.get('charIdList') or []:
                add(char_id)
        for item in (info.get('availCharInfo') or {}).get('perAvailList') or []:
            for char_id in item.get('charIdList') or []:
                add(char_id)
        for item in info.get('weightUpCharInfoList') or []:
            add(item.get('charId'))
    return char_ids


def _build_pool(meta: dict, detail: dict, operator_meta: dict) -> dict | None:
    """按卡池元数据与详情构建单个卡池字典；数据不完整时返回 None。"""
    info = detail.get('detailInfo') or {}
    up: dict[str, dict] = {}
    up_ids: set[str] = set()
    for item in (info.get('upCharInfo') or {}).get('perCharList') or []:
        rarity = str(int(item.get('rarityRank', 0)) + 1)
        char_ids = list(item.get('charIdList') or [])
        operators = [op for op in (_operator_dict(cid, operator_meta) for cid in char_ids) if op is not None]
        if not operators:
            continue
        up_ids.update(char_ids)
        rate = min(1.0, round(float(item.get('percent', 0)) * len(char_ids), 6))
        bucket = up.setdefault(rarity, {'rate': 0.0, 'operators': []})
        bucket['rate'] = min(1.0, round(bucket['rate'] + rate, 6))
        bucket['operators'].extend(operators)

    operators_by_rarity: dict[str, list[dict]] = {}
    for item in (info.get('availCharInfo') or {}).get('perAvailList') or []:
        rarity = str(int(item.get('rarityRank', 0)) + 1)
        bucket = operators_by_rarity.setdefault(rarity, [])
        for char_id in item.get('charIdList') or []:
            if char_id in up_ids:
                continue
            operator = _operator_dict(char_id, operator_meta)
            if operator is not None:
                bucket.append(operator)

    if not operators_by_rarity.get('3'):
        return None

    weight_up: dict[str, int] = {}
    for item in info.get('weightUpCharInfoList') or []:
        char_id = item.get('charId')
        try:
            weight = int(item.get('weight', 0))
        except (TypeError, ValueError):
            continue
        if char_id and weight > 0:
            weight_up[str(char_id)] = weight

    return {
        'pool_id': str(meta['gachaPoolId']),
        'name': str(meta.get('gachaPoolName') or meta['gachaPoolId']),
        'rule_type': str(meta.get('gachaRuleType') or ''),
        'open_time': int(meta.get('openTime') or 0),
        'end_time': int(meta.get('endTime') or 0),
        'up': {rarity: up[rarity] for rarity in sorted(up, key=int, reverse=True)},
        'operators': {
            rarity: operators_by_rarity[rarity] for rarity in sorted(operators_by_rarity, key=int, reverse=True)
        },
        'weight_up': weight_up,
    }


def _pool_sort_key(pool: dict) -> tuple:
    """标准寻访类排在最前（作为默认池），其余按开池时间倒序。"""
    is_standard = pool.get('rule_type') in STANDARD_RULE_TYPES
    return (0 if is_standard else 1, -int(pool.get('open_time', 0)), str(pool.get('name', '')))


def build_pool_dicts(
    gacha_index: dict,
    details_data: dict,
    operator_meta: dict,
    now: float | None = None,
) -> list[dict]:
    """从三份数据构建当前开放的所有卡池字典（纯函数，便于测试）。"""
    now = time.time() if now is None else now
    details_by_id = {
        item.get('gachaPoolId'): (item.get('gachaPoolDetail') or {})
        for item in details_data.get('gachaPoolClient') or []
    }
    pools: list[dict] = []
    for meta in gacha_index.get('gachaPoolClient') or []:
        if not (meta.get('openTime', 0) <= now <= meta.get('endTime', 0)):
            continue
        detail = details_by_id.get(meta.get('gachaPoolId'))
        if not detail:
            continue
        pool = _build_pool(meta, detail, operator_meta)
        if pool is not None:
            pools.append(pool)
    pools.sort(key=_pool_sort_key)
    return pools


def fetch_active_pools(timeout=REQUEST_TIMEOUT) -> list[dict]:
    """联网抓取并构建当前开放的全部卡池（供在线更新与构建脚本使用）。"""
    gacha_index = fetch_gacha_index(timeout=timeout)
    details = fetch_gacha_details(timeout=timeout)
    details_by_id = {
        item.get('gachaPoolId'): (item.get('gachaPoolDetail') or {}) for item in details.get('gachaPoolClient') or []
    }
    now = time.time()
    active_metas = [
        meta
        for meta in gacha_index.get('gachaPoolClient') or []
        if meta.get('openTime', 0) <= now <= meta.get('endTime', 0)
    ]
    if not active_metas:
        raise RuntimeError('当前没有开放的卡池')
    char_ids = _pool_char_ids(active_metas, details_by_id)
    operator_meta = fetch_operator_meta(char_ids, timeout=timeout)
    pools = build_pool_dicts(gacha_index, details, operator_meta, now)
    if not pools:
        raise RuntimeError('卡池数据构建结果为空')
    return pools
