#!/usr/bin/env python3
"""生成干员基础数据 data/operators.json（供干员查询 / 公招标签计算 / 猜干员使用）。

数据源：
- 干员表、技能表、卡池表（公开招募名单）、物品表（材料名称）：
  Kengxxiao/ArknightsGameData 的 character_table.json / skill_table.json /
  gacha_table.json / item_table.json（jsDelivr 镜像，失败回退 gh-proxy）
- 干员英文名 / 子职业 / 阵营：PRTS Wiki cargoquery 接口

示例：
    python scripts/build_operators.py
    python scripts/build_operators.py --cache-dir .cache/gamedata
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from OlivOSArknightsAssistant import operators_update  # noqa: E402

DEFAULT_OUTPUT = ROOT / 'OlivOSArknightsAssistant' / 'data' / 'operators.json'


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='生成 OlivOS 明日方舟助手的干员数据 data/operators.json。')
    parser.add_argument('--output', default=str(DEFAULT_OUTPUT), help='输出 operators.json 路径。')
    parser.add_argument('--cache-dir', default=None, help='数据文件缓存目录。')
    parser.add_argument('--timeout', type=float, default=120.0, help='单个请求超时秒数。')
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cache_dir = Path(args.cache_dir) if args.cache_dir else None
    payload = operators_update.fetch_operator_payload(
        timeout=args.timeout,
        cache_dir=cache_dir,
        progress=print,
    )
    output_path = operators_update.save_operator_payload(payload, args.output)
    operators = payload['operators']
    recruit_count = sum(1 for operator in operators.values() if operator['recruit'])
    print(
        f'已生成 {output_path}（{len(operators)} 名干员，其中公招池 {recruit_count} 名，'
        f'{output_path.stat().st_size / 1024:.0f} KB）'
    )


if __name__ == '__main__':
    main()
