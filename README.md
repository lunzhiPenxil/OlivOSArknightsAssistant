# OlivOSArknightsAssistant

OlivOS 平台上的明日方舟助手机器人插件。当前已完成一期「模拟抽卡」：支持单抽与十连、图片模式与纯文字模式。

## 功能

| 指令 | 说明 |
| --- | --- |
| `/方舟 单抽 [图片\|文字]` | 单抽 1 次 |
| `/方舟 十连 [图片\|文字]` | 十连 10 次 |
| `/方舟 状态` | 查看当前卡池、默认输出模式与保底进度 |
| `/方舟 帮助` | 查看指令与当前卡池 UP 信息 |

- 指令前缀允许 `/`、`／`、`.`、`。`，也支持 `/方舟单抽` 这种不带空格的写法；群聊中 `@机器人 /方舟 单抽` 也可以触发。
- 输出模式默认值来自配置文件，指令后加 `图片` / `文字` 可临时覆盖。
- 图片模式贴近游戏原版「寻访结果」界面：
  - 十连：1024×576 暗色舞台背景，10 张 112×305 干员半身像卡片横排，带稀有度光效（4★ 紫色光柱/星点、5★ 金色光柱、6★ 橙黄斜纹卡背 + 橙金光柱/网点光带）、卡片顶部星级条与底部职业图标。
  - 单抽：原版「获得干员」结算画面——专用背景 + 干员精英 1 立绘 + 阵营 Logo + 带文字职业图标 + 星级五角星 + 中英文姓名 + 随机装饰星/光柱 + 暗角打光 + 底部渐变；缺字体或立绘下载失败时回退为「卡片放大居中」单抽图。
- 干员半身像与精一立绘首次使用时从 PRTS Wiki 下载并缓存到 `plugin/data/OlivOSArknightsAssistant/avatar/` 与 `art/`，下载失败时用卡背 + 干员名占位 / 回退卡片单抽。保底进度随图片消息的附带文字展示。
- 界面素材（背景、卡背、星级条、光效、装饰星、阵营 Logo、职业图标）位于 `OlivOSArknightsAssistant/data/ui/`，版权归鹰角网络所有，来源见 `data/ui/SOURCES.md`。
- 抽卡规则采用游戏标准寻访规则：
  - 基础概率 6★ 2% / 5★ 8% / 4★ 50% / 3★ 40%
  - 连续 50 次未出 6★ 后，下一抽起 6★ 概率每抽 +2%，直至 100%（第 99 抽必出）
  - 新寻访特惠：每个卡池前 10 次寻访内必得 1 名 5★ 或以上干员（每池一次）
  - UP 干员：6★ 占该稀有度 50%，5★ 占 50%
  - 保底计数按用户（平台 + 用户 ID）持久化，出 6★ 后重置

## 配置

首次加载插件后会在 OlivOS 运行目录生成 `plugin/data/OlivOSArknightsAssistant/global_config.json`：

```json
{
  "default_output_mode": "image",
  "avatar_enable": true
}
```

- `default_output_mode`：`image`（图片，默认）或 `text`（纯文字）
- `avatar_enable`：图片模式是否使用干员头像（`false` 时使用纯色卡片且不联网下载）
- 头像缓存：`plugin/data/OlivOSArknightsAssistant/avatar/<char_id>.png`
- 用户保底状态：存放在 OlivOS 用户配置数据库（`Proc.database`），命名空间 `OlivOSArknightsAssistant`，键 `gacha_state`

## 内置卡池数据

一期内置当前标准寻访卡池「现实之上六百米」（`SINGLE_80_0_3`），数据位于 `OlivOSArknightsAssistant/data/pool.json`，离线可用。
需要更新卡池时运行：

```bash
python scripts/build_pool.py
# 可选：指定卡池 ID 或复用本地缓存
python scripts/build_pool.py --pool-id SINGLE_80_0_3 --cache-dir .cache/gamedata
```

数据来源：PRTS Wiki `gacha_table.json` 与 `Kengxxiao/ArknightsGameData` 的 `gacha_table.json` / `character_table.json`。

## 安装 / 部署

- 源码模式：把 `OlivOSArknightsAssistant/` 放入 OlivOS 的 `plugin/app/` 目录后重载插件。
- OPK：使用 olivos-plugin-developer skill 自带的打包脚本校验或打包：

```bash
python <skill目录>/scripts/package_opk.py OlivOSArknightsAssistant --check-only
python <skill目录>/scripts/package_opk.py OlivOSArknightsAssistant -o dist --sha256
```

依赖：OlivOS 自带的 Pillow 与 requests，无需额外安装依赖。

## 开发与测试

```powershell
$env:OLIVOS_SOURCE = 'D:\MyProject\run\OlivOS-dev'
python -m pytest tests -q
```

静态检查：

```bash
python -m flake8 .
python -m ruff check .
```

## 计划

- 二期：多卡池切换与列表、卡池在线更新、限定池/联合行动规则、抽卡历史统计、Box 查询
- 三期：干员档案/技能/材料查询、公招标签计算器
- 四期：合成玉/理智计算、理智/签到提醒、猜干员小游戏

## 许可证

沿用仓库原许可证：GNU Affero General Public License v3.0（见 [LICENSE](LICENSE)）。
