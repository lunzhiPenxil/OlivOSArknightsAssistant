# OlivOSArknightsAssistant 测试

测试覆盖以下内容：

- `test_plugin.py`：`app.json` 清单契约（无 BOM、无界面配置）、`main.Event` 回调入口、指令解析与抽卡/卡池/记录/干员/干员更新/公招/计算器/提醒/猜干员/帮助/失败回退流程、默认输出模式（图片/文字）对各类图片指令与猜干员图片的控制及指令参数覆盖，以及初始化时异步启动卡池/干员更新检查；
- `test_gacha.py`：抽卡概率表、6★ 保底递增、新寻访特惠 5★ 保底、UP 分配与用户状态迁移；
- `test_storage.py`：全局配置读写、用户保底状态（`gacha.db` SQLite，跨进程持久化/按用户隔离/损坏与出错处理）与猜干员会话（`guess.db` SQLite，群共享/跨进程持久化/损坏与出错处理）存取；
- `test_image.py`：图片渲染输出、干员头像/方形头像/材料图标下载缓存、字体回退；
- `test_history.py`：SQLite 抽卡记录（含干员 ID）、统计、Box 与出错处理；
- `test_pools_update.py`：多卡池数据构建、排序、UP 比例、加权与镜像回退；
- `test_operators.py`：干员数据完整性、数据热替换与元信息、干员查询/档案/培养材料格式化、公招标签规范化与计算结果；
- `test_operators_update.py`：干员数据构建（文本清理、公招名单、属性/天赋/技能/材料提取）、下载重试与镜像回退；
- `test_calc.py`：理智回满时间、合成玉估算与格式化；
- `test_reminders.py`：提醒 SQLite 存取、到期处理、每日顺延与主动发送（fake OlivOS）；
- `test_guess.py`：猜干员状态规范化（含历史猜测）、提示生成、答案判定与分支对比反馈；
- `test_guess_table.py`：猜干员对比表格 PNG 渲染（猜测/星级/伤害/血量/分支/阵营/位置、干员头像缩略图与占位回退）与空/稀疏数据容错；
- `test_card_image.py`：干员档案、培养材料（干员头像与材料图标）、公招结果、Box、抽卡记录与寻访统计的单张卡片 PNG 渲染、头像/图标排版与占位回退、空数据与无字体容错；
- `test_platform_adapter.py`：KOOK / QQ 官方机器人交互消息、Markdown 键盘按钮（每行最多 3 个、输入框预填按钮）、KOOK 卡片、图片合成与回退逻辑；
- `test_webui.py`：插件 WebUI 消息桥处理、设置读写、缓存浏览、后台刷新状态、安全校验与异常回包；
- `fakes.py`：事件与 Proc 的测试替身。

不要把真实账号、真实模型请求或本地开发者配置写进测试。

## 本地运行

`OlivOSArknightsAssistant/data/operators.json` 不纳入版本控制，首次运行测试前需先生成（CI 的 `test` job 会自动执行 `python scripts/build_operators.py`，该文件不会进入 `build` job 的 OPK）：

```powershell
python scripts/build_operators.py
$env:OLIVOS_SOURCE = 'D:\MyProject\run\OlivOS-dev'
python -m pytest tests -q
```

## 覆盖率

```powershell
New-Item -ItemType Directory -Force test-results | Out-Null
python -m pytest tests `
  --cov=OlivOSArknightsAssistant `
  --cov-branch `
  --cov-context=test `
  --cov-report=term-missing `
  --cov-report=xml:test-results/coverage.xml `
  --cov-report=json:test-results/coverage.json `
  --cov-report=html:test-results/html `
  --junitxml=test-results/junit.xml
```

覆盖率默认不设门槛。

## 当前基线

- 测试数：254（在支持 scheduleAPI 的核心下 255；开发版 OlivOS 会跳过 1 个定时任务声明测试）
- 行覆盖率：93.06%（4798 / 5156）
- 分支覆盖率：87.99%（1450 / 1648）
- 行与分支综合覆盖率：91.83%

## CI 顺序

`.github/workflows/ci.yml` 固定为 `flake8 -> tests + coverage -> build`，前一步失败时后续任务不会执行。`test` job 会安装 `fonts-noto-cjk` 供中文图片测试使用，并在测试前运行 `scripts/build_operators.py` 生成测试用干员数据（不传给 `build` job），`build` job 从干净的仓库检出直接打包 OPK，因此 OPK 不含 `operators.json`，插件运行时通过在线同步获取干员数据。
