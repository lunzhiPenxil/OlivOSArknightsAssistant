# 寻访结果界面素材来源

`data/ui/` 下的背景、卡背、星级条、光效贴图、装饰星、阵营 Logo 与职业图标来自《明日方舟》
客户端界面素材，版权归 © HYPERGRYPH（鹰角网络）所有，仅用于模拟寻访结果的视觉展示。

整理与参考来源：

- 布局参数与素材整理参考：[Banami873/astrbot_plugin_arknight_gacha_simulator](https://github.com/Banami873/astrbot_plugin_arknight_gacha_simulator)
- 职业图标：`图标_职业_*_大图_白.png`，来自 [RF-Tar-Railt/arknights-toolkit](https://github.com/RF-Tar-Railt/arknights-toolkit)
- 带文字职业图标：PRTS Wiki 媒体文件 `图标_职业_<职业>_带文字.png`
- 干员半身像（`char_portrait`）运行期按需从 PRTS Wiki 下载并缓存：`https://torappu.prts.wiki/assets/char_portrait/{char_id}_1.png`
- 干员方形头像（`char_avatar`，头部居中的 180x180 头像，用于猜干员对比表格缩略图）运行期按需从 PRTS Wiki 下载并缓存：`https://torappu.prts.wiki/assets/char_avatar/{char_id}.png`
- 材料图标（`item_icon`，183x183 PNG，用于培养材料卡片）运行期按需从 PRTS Wiki 下载并缓存：`https://torappu.prts.wiki/assets/item_icon/{icon_id}.png`
- 单抽精英 1 立绘运行期按需从 PRTS Wiki 媒体库下载并缓存：`立绘_<干员名>_1.png`（缓存到 `plugin/data/<namespace>/art/<char_id>.png`）
- 干员英文名与阵营：PRTS Wiki `cargoquery`（`chara.en` / `chara.logo`）

## 十连素材

| 文件 | 用途 | 原始素材 |
| --- | --- | --- |
| `background.png` | 寻访结果暗色舞台背景（1024x576） | `gacha_beijing_composed.png` |
| `card_back_3.png` / `card_back_4.png` / `card_back_5.png` | 3★ / 4★ / 5★ 卡背底框 | `back_low_1_3.png` / `back_four.png` / `back_five.png` |
| `card_back_6.png` | 6★ 卡背（橙黄斜纹网点底） | `back_six.png`（arknights-toolkit） |
| `star_1.png` ~ `star_6.png` | 星级条 | `star_1.png` ~ `star_6.png` |
| `beam_4.png` / `beam_5.png` | 4★ / 5★ 光柱 | `sixing_01.png` / `wuxingguang_01.png` |
| `six_beam.png` / `six_tail.png` | 6★ 光柱 / 网点光带（上下两段各用一次） | `six_01.png` / `six_02.png`（arknights-toolkit） |
| `star_light.png` | 4★ 星点光效（运行时染成紫色） | `star_light.png` |
| `profession/*.png` | 8 个职业图标 | `图标_职业_*_大图_白.png` |

## 单抽素材

| 文件 | 用途 | 原始素材 |
| --- | --- | --- |
| `single_background.png` | 单抽「获得干员」结算画面专用背景（1024x576） | `gacha_beijing_composed_single.png` |
| `single_radial.png` | 放射星形装饰底纹 | `beijing_05.png` |
| `single_star.png` | 星级五角星（数量 = 干员星级） | `wujiaoxing_01.png` |
| `deco_star_04.png` / `deco_star_24.png` / `deco_star_25.png` / `deco_star_26.png` | 随机装饰星与拖尾光柱 | `star_04.png` / `star_24.png` / `star_25.png` / `star_26.png` |
| `camp/*.png` | 阵营 Logo（由原始 510px 缩放到 256px） | `ui_camp_logo_0/logo_*.png` |
| `profession_labeled/*.png` | 带文字的职业图标（图标 + 职业名） | PRTS `图标_职业_<职业>_带文字.png` |
