# OlivOSArknightsAssistant

OlivOS 平台上的明日方舟助手机器人插件。已完成四期规划：一期模拟抽卡（单抽/十连、图片/文字模式），二期「卡池与记录」（多卡池切换与自动更新、抽卡记录/统计/Box），三期「干员与公招」（干员档案/培养材料查询、公招标签计算器），四期「工具与娱乐」（理智/合成玉计算、理智/签到提醒、猜干员小游戏）。

## 功能

| 指令 | 说明 |
| --- | --- |
| `/方舟 单抽 [图片\|文字]` | 在当前卡池单抽 1 次 |
| `/方舟 十连 [图片\|文字]` | 在当前卡池十连 10 次 |
| `/方舟 卡池` | 查看可用卡池列表（标注当前选中） |
| `/方舟 卡池 <编号\|名称>` | 切换当前抽卡卡池 |
| `/方舟 卡池更新` | 从公开数据源在线更新卡池数据（默认关闭，需在 WebUI 设置中开启后才会出现在帮助中并可执行） |
| `/方舟 记录 [条数]` | 查看最近抽卡记录（默认 10 条，1~30） |
| `/方舟 统计` | 查看寻访统计（各星级数量/占比、UP 数、平均 6★ 间隔） |
| `/方舟 box` | 查看已获得的干员（按稀有度去重，含获得次数） |
| `/方舟 干员 <名称>` | 查询干员档案：特性、满级属性、天赋、技能（支持中文名/英文名/干员 ID/子串） |
| `/方舟 材料 <名称>` | 查询干员培养材料：精英化、技能 1→7 级、技能专精消耗（别名：培养、养成） |
| `/方舟 干员更新` | 从公开数据源在线更新干员档案/公招/材料数据（别名：更新干员；默认关闭，需在 WebUI 设置中开启） |
| `/方舟 公招 <标签...>` | 公开招募标签组合计算（1~3 个标签；支持简称如 近战/术师/资深） |
| `/方舟 理智 <当前理智> [上限]` | 计算理智回满所需时间与预计回满时刻（默认上限 135，每 6 分钟恢复 1 点） |
| `/方舟 合成玉 [天数]` | 估算指定天数可获得的合成玉（日常 100/天 + 周常 500/周 + 剿灭 1800/周，默认 7 天） |
| `/方舟 理智提醒 <当前理智> [上限]` | 在当前会话设置理智回满提醒，到期主动发送消息 |
| `/方舟 签到提醒 [HH:MM]` | 设置每日签到提醒（默认 09:00，同一会话重复设置会更新） |
| `/方舟 提醒列表` | 查看当前会话待触发的提醒（编号、类型、下次时间） |
| `/方舟 取消提醒 <编号\|全部>` | 取消当前会话的指定提醒或全部提醒 |
| `/方舟 猜干员 [答案\|提示\|放弃]` | 猜干员小游戏：不带参数开始，`提示` 获取提示，`放弃` 查看答案 |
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
  - UP 干员比例按卡池数据生效（如标准池 6★ 占 50%、限定池 70% 等），并支持加权干员（weightUp）
  - 保底分组：标准寻访（NORMAL/SINGLE）共享 6★ 保底计数（跨池继承，出 6★ 重置）；中坚寻访（CLASSIC*）独立一组；限定寻访、联合行动等其他卡池按池独立计数；同组换池保留 6★ 计数、重置新寻访特惠
  - 保底计数按用户（平台 + 用户 ID）持久化，出 6★ 后重置
- 提醒与猜干员：
  - 提醒保存在 SQLite 中，由每分钟运行的定时任务检查到期并主动发送到创建提醒的私聊或群聊；需要 OlivOS 核心支持 `scheduleAPI` 且对应机器人账号在线
  - 理智提醒为一次性提醒，时间按「(上限 - 当前理智) × 6 分钟」计算；签到提醒为每日循环提醒（仅提醒，不执行游戏内自动签到）
  - 猜干员会话按用户保存在 `Proc.database`（键 `guess_state`）；开局给出星级与职业提示，另有 3 条额外提示（子职业/阵营/位置、特性、名称遮罩）；答错时会对比星级高低、职业/位置/阵营是否相同

## WebUI 管理页面

插件通过 `webui_config` 注册了 OlivOS WebUI 插件页面（侧栏「明日方舟助手」），页面为自包含的 `webui/index.html`，无需外部资源或额外服务：

- **设置**：管理 `global_config.json` 中的默认输出模式（图片/文字）与头像开关，并可分别开关两个在线更新指令（`/方舟 卡池更新`、`/方舟 干员更新`，默认关闭；关闭时帮助中不显示且指令不可用，开启后才会显示在帮助中并可执行），保存后立即生效
- **缓存与刷新**：查看卡池数据、干员数据、图片缓存（头像/立绘数量与占用）和数据库文件状态；支持手动刷新卡池数据、干员数据或全部刷新
- **缓存浏览**：浏览当前加载的卡池（开放时间/UP/各星级数量）、搜索筛选干员缓存（名称/ID/职业/星级/仅公招）、查看头像与立绘缓存文件及对应干员
- 手动刷新在后台 daemon 线程执行，不阻塞插件消息事件与 WebUI 请求；页面轮询刷新状态，完成后自动重新加载缓存数据
- 页面运行在 OlivOS WebUI 沙箱中，只能通过消息桥调用 `Event.menu` 的插件事件（`OlivOSArknightsAssistant_WebUI_State / SaveSettings / Refresh / Browse`），不能直接发起网络请求或访问宿主存储

## 配置与数据文件

首次加载插件后会在 OlivOS 运行目录生成以下文件：

- `plugin/data/OlivOSArknightsAssistant/global_config.json`：

```json
{
  "default_output_mode": "image",
  "avatar_enable": true
}
```

  - `default_output_mode`：`image`（图片，默认）或 `text`（纯文字）
  - `avatar_enable`：图片模式是否使用干员头像（`false` 时使用纯色卡片且不联网下载）
- 头像缓存：`plugin/data/OlivOSArknightsAssistant/avatar/<char_id>.png`
- 单抽立绘缓存：`plugin/data/OlivOSArknightsAssistant/art/<char_id>.png`
- 在线更新的卡池数据：`plugin/data/OlivOSArknightsAssistant/pools.json`（存在时覆盖内置卡池）
- 在线更新的干员数据：`plugin/data/OlivOSArknightsAssistant/operators.json`（比内置数据更新时覆盖内置干员数据）
- 抽卡记录与统计：`plugin/data/OlivOSArknightsAssistant/history.db`（SQLite，每用户最多保留 2000 条）
- 理智/签到提醒：`plugin/data/OlivOSArknightsAssistant/reminders.db`（SQLite）
- 用户保底状态与当前选中卡池：存放在 OlivOS 用户配置数据库（`Proc.database`），命名空间 `OlivOSArknightsAssistant`，键 `gacha_state`
- 猜干员会话：同样存放在 `Proc.database`，键 `guess_state`

## 内置卡池数据

内置数据位于 `OlivOSArknightsAssistant/data/pools.json`，包含构建时开放的全部卡池（标准寻访优先排序），离线可用。
`/方舟 卡池` 列表会显示每个卡池的开放状态（进行中 / 未开始 / 已结束及时间）。

### 自动更新与定时任务

插件通过 OlivOS `scheduleAPI` 声明四个定时任务（需要支持 `scheduleAPI` 的核心；旧版核心会跳过定时任务，仍可手动更新卡池/干员数据，但提醒不会自动发送）：

- 每天 16:05（宿主调度时区）自动抓取并更新卡池数据
- 每小时检查：若当前卡池已全部过期则自动更新（首次检查由 `init` 异步线程触发）
- 启动后立即检查一次，之后每分钟检查一次到期的理智/签到提醒并主动发送
- 每小时检查一次干员数据是否过期（默认 7 天），过期时重建 `operators.json`（首次检查由 `init` 异步线程触发）

插件 `init` 会用后台 daemon 线程异步启动卡池与干员数据的首次更新检查，不阻塞 OlivOS 启动流程；同一类更新通过互斥锁串行化，避免并发重复拉取。

自动更新成功后写入 `plugin/data/OlivOSArknightsAssistant/pools.json`（重载后 `init` 优先载入）；更新失败只记录日志并保留原有卡池数据。
也可以在 WebUI 设置中开启更新指令后手动发送 `/方舟 卡池更新`（或在 WebUI 缓存页点击刷新按钮），或重新生成内置快照：

```bash
python scripts/build_pool.py
```

数据来源：PRTS `weedy.prts.wiki/gacha_table.json`、`Kengxxiao/ArknightsGameData` 的 `gacha_table.json`（jsDelivr 镜像，失败时回退 gh-proxy）、PRTS Wiki `cargoquery` 接口（干员中文/英文名、职业、阵营）。

## 干员与公招数据

干员档案由 `scripts/build_operators.py` 从公开数据源构建（当前约 471 名干员，其中公开招募池 163 名），包含基础信息、特性、满级属性、天赋、7 级技能、培养材料（精英化/技能升级/专精）与公招标记。

该文件**不纳入版本控制，也不内置进 OPK**：CI 仅在 `test` job 中运行构建脚本供测试使用，不会传递给 `build` job；打出的 OPK 不包含 `operators.json`，运行时依赖网络同步获取数据。本地开发/测试前需要先生成：

```bash
python scripts/build_operators.py
```

数据来源：`Kengxxiao/ArknightsGameData` 的 `character_table.json`、`skill_table.json`、`gacha_table.json`（公招名单）、`item_table.json`（材料名称）（jsDelivr 镜像，失败时回退 gh-proxy），以及 PRTS Wiki `cargoquery` 接口（英文名、子职业、阵营）。构建逻辑对下载与 PRTS 请求内置重试，失败时直接退出，避免产出缺失字段的数据。

### 运行期自动更新

- OPK 不内置干员数据：初始化（`init`）载入本地数据后，会立即用后台守护线程异步启动卡池与干员数据的更新检查，不阻塞启动流程；线程内只做本地条件判断，满足条件才联网
- 首次启动若既无内置快照也无 `plugin/data/<ns>/operators.json`，后台检查会立即联网抓取重建（约 30MB 数据表 + PRTS 干员元数据），成功后热替换内存数据并原子写入用户目录的 `operators.json`；后续启动直接复用该文件
- 兼容旧版内置快照：若插件目录带有内置 `data/operators.json`，启动时比较其与用户目录数据的 `generated_at`，取较新者
- 每小时定时任务（`scheduleAPI.interval`，首次检查已由 `init` 异步触发）：当前生效数据的生成时间超过 `config.operators_auto_update_days`（默认 7 天）或完全没有数据时，自动联网重建；有效期内只做本地判断，不联网；同一类更新通过互斥锁避免并发重复拉取
- 同步完成前，发送 `/方舟 干员`、`/方舟 材料`、`/方舟 公招`、`/方舟 猜干员` 会提示“干员数据尚未载入，正在自动同步；也可在 WebUI 缓存页手动刷新干员数据”
- 可在 WebUI 设置中开启干员更新指令后发送 `/方舟 干员更新`（或 `/方舟 更新干员`）手动更新，或直接使用 WebUI 缓存页的刷新按钮；旧核心缺少 `scheduleAPI` 时自动任务不会运行，但仍可通过上述方式手动更新
- 单次在线重建比卡池更新重（约 30MB 下载）；更新失败只记录日志并保留原有数据，不会影响抽卡与其他查询

## 安装 / 部署

- 源码模式：把 `OlivOSArknightsAssistant/` 放入 OlivOS 的 `plugin/app/` 目录后重载插件。
- OPK：使用 olivos-plugin-developer skill 自带的打包脚本校验或打包（自动包含 `webui/index.html` 静态页面）：

```bash
python <skill目录>/scripts/package_opk.py OlivOSArknightsAssistant --check-only
python <skill目录>/scripts/package_opk.py OlivOSArknightsAssistant -o dist --sha256
```

依赖：OlivOS 自带的 Pillow 与 requests，无需额外安装依赖。

## 开发与测试

测试前需先生成未入库的干员数据（CI 的 `test` job 会自动执行，产物不进入 OPK）：

```powershell
python scripts/build_operators.py
$env:OLIVOS_SOURCE = 'D:\MyProject\run\OlivOS-dev'
python -m pytest tests -q
```

静态检查：

```bash
python -m flake8 .
python -m ruff check .
```

## 计划

- 一期（已完成）：模拟抽卡（单抽/十连，图片/文字模式，原版风格结果图）
- 二期（已完成）：多卡池切换与自动更新、抽卡记录/统计/Box
- 三期（已完成）：干员档案/技能/材料查询、公招标签计算器
- 四期（已完成）：合成玉/理智计算、理智/签到提醒、猜干员小游戏

## 许可证

沿用仓库原许可证：GNU Affero General Public License v3.0（见 [LICENSE](LICENSE)）。
