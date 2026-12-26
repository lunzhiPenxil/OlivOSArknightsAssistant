#!/usr/bin/env python3
"""从公开数据源生成插件内置卡池数据 data/pools.json。

抓取与解析逻辑在 OlivOSArknightsAssistant/pools_update.py 中，与插件内
「/方舟 卡池更新」指令共用同一套实现；本脚本只负责生成内置快照。

数据源：
- 卡池元数据：Kengxxiao/ArknightsGameData 的 gacha_table.json（jsDelivr / gh-proxy 镜像）
- 卡池详情：PRTS weedy gacha_table.json
- 干员信息：PRTS wiki cargoquery（chara 表）

示例：
    python scripts/build_pool.py
    python scripts/build_pool.py --output OlivOSArknightsAssistant/data/pools.json
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / 'OlivOSArknightsAssistant' / 'data' / 'pools.json'


def load_pools_update():
    path = ROOT / 'OlivOSArknightsAssistant' / 'pools_update.py'
    spec = importlib.util.spec_from_file_location('olivos_ark_pools_update', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='生成 OlivOS 明日方舟助手的内置卡池数据（当前开放卡池）。')
    parser.add_argument('--output', default=str(DEFAULT_OUTPUT), help='输出 pools.json 路径。')
    parser.add_argument('--timeout', type=float, default=60.0, help='单个请求超时秒数。')
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    pools_update = load_pools_update()
    pools = pools_update.fetch_active_pools(timeout=(5, args.timeout))
    payload = {
        'version': 1,
        'generated_at': int(time.time()),
        'source': (
            'PRTS weedy gacha_table.json + ArknightsGameData gacha_table.json (jsDelivr mirror) + PRTS cargoquery'
        ),
        'pools': pools,
    }
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open('w', encoding='utf-8', newline='\n') as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write('\n')

    print(f'已生成 {output_path}（{len(pools)} 个开放卡池）')
    for pool in pools:
        up_parts = []
        for rarity in sorted(pool.get('up') or {}, key=int, reverse=True):
            bucket = pool['up'][rarity]
            names = ', '.join(op['name'] for op in bucket.get('operators') or [])
            if names:
                up_parts.append(f'{rarity}★ UP {names}（{bucket.get("rate", 0):.0%}）')
        up_text = ' ｜ '.join(up_parts) if up_parts else '无 UP'
        counts = ' / '.join(
            f'{rarity}★{len(pool["operators"].get(rarity, []))}'
            for rarity in sorted(pool.get('operators') or {}, key=int, reverse=True)
        )
        print(f'  {pool["pool_id"]} · {pool["name"]} · {pool["rule_type"]} ｜ {up_text} ｜ 常驻 {counts}')


if __name__ == '__main__':
    main()
