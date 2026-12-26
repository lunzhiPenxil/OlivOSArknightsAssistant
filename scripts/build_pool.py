#!/usr/bin/env python3
"""从公开数据源生成插件内置卡池数据 data/pool.json。

数据源：
- 卡池元数据（gachaPoolId / 名称 / 开放时间 / 规则类型）：
  https://github.com/Kengxxiao/ArknightsGameData 的 gacha_table.json
- 卡池详情（UP 干员与可用干员列表）：
  https://weedy.prts.wiki/gacha_table.json
- 干员信息（名称 / 稀有度 / 职业）：
  https://github.com/Kengxxiao/ArknightsGameData 的 character_table.json
- 干员英文名与阵营（camp_logo 字段）：
  https://prts.wiki/api.php 的 cargoquery 接口（chara 表）

默认选择当前时间开放中的标准寻访类池子（NORMAL / SINGLE），
也可以使用 --pool-id 指定其它池子。

示例：
    python scripts/build_pool.py
    python scripts/build_pool.py --pool-id SINGLE_80_0_3 --output OlivOSArknightsAssistant/data/pool.json
    python scripts/build_pool.py --cache-dir .cache/gamedata
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import requests

GACHA_INDEX_URL = (
    'https://raw.githubusercontent.com/Kengxxiao/ArknightsGameData/master/zh_CN/gamedata/excel/gacha_table.json'
)
GACHA_DETAILS_URL = 'https://weedy.prts.wiki/gacha_table.json'
CHARACTER_TABLE_URL = (
    'https://raw.githubusercontent.com/Kengxxiao/ArknightsGameData/master/zh_CN/gamedata/excel/character_table.json'
)
PRTS_API = 'https://prts.wiki/api.php'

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

STANDARD_RULE_TYPES = {'NORMAL', 'SINGLE'}
REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = REPO_ROOT / 'OlivOSArknightsAssistant' / 'data' / 'pool.json'


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='生成 OlivOS 明日方舟助手的内置卡池数据池。')
    parser.add_argument('--pool-id', default=None, help='指定卡池 ID；默认自动选择当前开放的标准寻访池。')
    parser.add_argument('--output', default=str(DEFAULT_OUTPUT), help='输出 pool.json 路径。')
    parser.add_argument('--cache-dir', default=None, help='数据文件缓存目录，省略时每次下载到内存。')
    parser.add_argument('--timeout', type=float, default=60.0, help='单个请求超时秒数。')
    return parser.parse_args()


def load_json(url: str, cache_path: Path | None, timeout: float) -> dict:
    if cache_path is not None and cache_path.is_file():
        print(f'读取缓存 {cache_path}')
        with cache_path.open(encoding='utf-8') as handle:
            return json.load(handle)
    print(f'下载 {url}')
    response = requests.get(url, timeout=timeout)
    response.raise_for_status()
    text = response.content.decode('utf-8')
    data = json.loads(text)
    if cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with cache_path.open('w', encoding='utf-8') as handle:
            handle.write(text)
    return data


def select_pool(meta_pool_list: list[dict], pool_id: str | None, now: float) -> dict:
    if pool_id:
        for item in meta_pool_list:
            if item.get('gachaPoolId') == pool_id:
                return item
        raise SystemExit(f'找不到卡池 {pool_id}')

    standard_pools = [item for item in meta_pool_list if item.get('gachaRuleType') in STANDARD_RULE_TYPES]
    active = [item for item in standard_pools if item.get('openTime', 0) <= now <= item.get('endTime', 0)]
    if active:
        return max(active, key=lambda item: item.get('openTime', 0))
    started = [item for item in standard_pools if item.get('openTime', 0) <= now]
    if started:
        return max(started, key=lambda item: item.get('openTime', 0))
    if standard_pools:
        return max(standard_pools, key=lambda item: item.get('openTime', 0))
    raise SystemExit('数据源中没有标准寻访池')


def fetch_prts_meta(char_ids: list[str], timeout: float) -> dict[str, dict]:
    """从 PRTS Wiki cargoquery 接口拉取干员英文名与阵营（chara.logo 中文名）。"""
    meta: dict[str, dict] = {}
    chunk_size = 50
    for start in range(0, len(char_ids), chunk_size):
        chunk = char_ids[start : start + chunk_size]
        where = 'chara.charId IN (' + ', '.join("'" + char_id + "'" for char_id in chunk) + ')'
        params = {
            'action': 'cargoquery',
            'format': 'json',
            'tables': 'chara',
            'fields': 'chara.charId=charId, chara.en=en, chara.logo=logo, chara.profession=profession',
            'where': where,
            'limit': '500',
        }
        try:
            response = requests.get(PRTS_API, params=params, timeout=timeout)
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exception_object:
            print(f'警告：PRTS 干员元数据请求失败（{exception_object!r}），英文名与阵营改用回退值')
            return meta
        for row in payload.get('cargoquery') or []:
            title = row.get('title') or {}
            char_id = title.get('charId')
            if char_id:
                meta[char_id] = {
                    'en': (title.get('en') or '').strip(),
                    'logo': (title.get('logo') or '').strip(),
                }
    return meta


def build_operator(char_id: str, character_table: dict, prts_meta: dict) -> dict:
    raw = character_table.get(char_id)
    if raw is None:
        raise SystemExit(f'character_table 中找不到干员 {char_id}')
    name = (raw.get('name') or '').strip()
    if not name:
        raise SystemExit(f'干员 {char_id} 没有名称')
    profession_code = raw.get('profession') or ''
    prts_item = prts_meta.get(char_id) or {}
    en_name = prts_item.get('en') or (raw.get('appellation') or '').strip()
    camp = prts_item.get('logo') or ''
    return {
        'char_id': char_id,
        'name': name,
        'en_name': en_name,
        'profession': PROFESSION_NAMES.get(profession_code, profession_code),
        'camp': camp,
        'camp_logo': CAMP_LOGO_MAP.get(camp, DEFAULT_CAMP_LOGO),
    }


def build_pool(meta: dict, details: dict, character_table: dict, prts_meta: dict) -> dict:
    pool_id = meta['gachaPoolId']
    detail = details.get('detailInfo') or {}
    up_char_info = detail.get('upCharInfo') or {}
    avail_char_info = detail.get('availCharInfo') or {}

    up: dict[str, dict] = {}
    up_ids: set[str] = set()
    for item in up_char_info.get('perCharList') or []:
        rarity = str(int(item['rarityRank']) + 1)
        char_id_list = list(item.get('charIdList') or [])
        if not char_id_list:
            continue
        operators = [build_operator(char_id, character_table, prts_meta) for char_id in char_id_list]
        up_ids.update(char_id_list)
        rate = min(1.0, round(float(item.get('percent', 0)) * len(char_id_list), 6))
        bucket = up.setdefault(rarity, {'rate': 0.0, 'operators': []})
        bucket['rate'] = min(1.0, round(bucket['rate'] + rate, 6))
        bucket['operators'].extend(operators)

    operators: dict[str, list[dict]] = {}
    for item in avail_char_info.get('perAvailList') or []:
        rarity = str(int(item['rarityRank']) + 1)
        bucket = operators.setdefault(rarity, [])
        for char_id in item.get('charIdList') or []:
            if char_id in up_ids:
                continue
            bucket.append(build_operator(char_id, character_table, prts_meta))

    missing_six = not operators.get('6') and '6' not in up
    if missing_six or not operators.get('3'):
        raise SystemExit(f'卡池 {pool_id} 的可用干员数据不完整')

    return {
        'pool_id': pool_id,
        'name': meta.get('gachaPoolName', ''),
        'rule_type': meta.get('gachaRuleType', ''),
        'open_time': meta.get('openTime', 0),
        'end_time': meta.get('endTime', 0),
        'source': 'PRTS weedy gacha_table.json + ArknightsGameData gacha_table.json / character_table.json',
        'up': {rarity: up[rarity] for rarity in sorted(up, key=int, reverse=True)},
        'operators': {rarity: operators[rarity] for rarity in sorted(operators, key=int, reverse=True)},
    }


def main() -> None:
    args = parse_args()
    cache_dir = Path(args.cache_dir) if args.cache_dir else None

    def cache_path(name: str) -> Path | None:
        return cache_dir / name if cache_dir else None

    gacha_index = load_json(GACHA_INDEX_URL, cache_path('gacha_table.json'), args.timeout)
    gacha_details = load_json(GACHA_DETAILS_URL, cache_path('weedy_gacha_table.json'), args.timeout)
    character_table = load_json(CHARACTER_TABLE_URL, cache_path('character_table.json'), args.timeout)

    meta = select_pool(gacha_index.get('gachaPoolClient') or [], args.pool_id, time.time())
    details_by_id = {
        item.get('gachaPoolId'): item.get('gachaPoolDetail') or {}
        for item in gacha_details.get('gachaPoolClient') or []
    }
    detail = details_by_id.get(meta['gachaPoolId'])
    if detail is None:
        raise SystemExit(f'PRTS 卡池详情中没有 {meta["gachaPoolId"]}')

    detail_info = detail.get('detailInfo') or {}
    char_ids: list[str] = []
    for item in (detail_info.get('upCharInfo') or {}).get('perCharList') or []:
        for char_id in item.get('charIdList') or []:
            if char_id not in char_ids:
                char_ids.append(char_id)
    for item in (detail_info.get('availCharInfo') or {}).get('perAvailList') or []:
        for char_id in item.get('charIdList') or []:
            if char_id not in char_ids:
                char_ids.append(char_id)
    print(f'查询 PRTS 干员元数据（{len(char_ids)} 名干员）')
    prts_meta = fetch_prts_meta(char_ids, args.timeout)
    print(f'  命中 {len(prts_meta)} 名')

    pool = build_pool(meta, detail, character_table, prts_meta)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open('w', encoding='utf-8', newline='\n') as handle:
        json.dump(pool, handle, ensure_ascii=False, indent=2)
        handle.write('\n')

    print(f'已生成 {output_path}')
    print(f'  卡池: {pool["pool_id"]} · {pool["name"]} · {pool["rule_type"]}')
    for rarity in ('6', '5', '4', '3'):
        up_bucket = pool['up'].get(rarity)
        up_text = (
            f'UP {", ".join(op["name"] for op in up_bucket["operators"])}（{up_bucket["rate"]:.0%}）'
            if up_bucket
            else '无 UP'
        )
        print(f'  {rarity}★: 常驻 {len(pool["operators"].get(rarity, []))} 人，{up_text}')


if __name__ == '__main__':
    main()
