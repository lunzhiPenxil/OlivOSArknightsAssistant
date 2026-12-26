"""
插件的静态配置模块。

只放不会随运行变化的常量：命名空间、可写数据目录、默认配置、抽卡概率参数。
动态读写逻辑放在 storage.py，业务算法放在 gacha.py。
"""

import os

plugin_name = 'OlivOSArknightsAssistant'

# 可写数据统一放在 plugin/data/<namespace>/ 下，不能写进 OPK 解包目录。
plugin_data_dir = os.path.join('plugin', 'data', plugin_name)
global_config_file_name = 'global_config.json'
avatar_folder_name = 'avatar'
art_folder_name = 'art'
builtin_pools_file_name = 'pools.json'
builtin_operators_file_name = 'operators.json'
user_pools_file_name = 'pools.json'
user_operators_file_name = 'operators.json'
history_db_file_name = 'history.db'
reminder_db_file_name = 'reminders.db'

# 干员数据自动更新间隔（天）：超过该天数后启动/定时检查会联网重建 operators.json
operators_auto_update_days = 7

# 每个用户在抽卡历史库中最多保留的记录条数（超出后删除最早记录）
history_max_rows = 2000

# 用户保底状态与猜干员会话保存在 Proc.database 中的配置项名称。
user_state_config_key = 'gacha_state'
guess_state_config_key = 'guess_state'

output_mode_image = 'image'
output_mode_text = 'text'
output_mode_text_alias = {'文字', '纯文字', 'text'}
output_mode_image_alias = {'图片', '图', 'image'}

default_global_config = {
    'default_output_mode': output_mode_image,
    'avatar_enable': True,
    # 在线更新指令默认关闭，仅能在 WebUI 设置中开启后显示于帮助并可执行
    'pool_update_command_enable': False,
    'operator_update_command_enable': False,
}

# 指令前缀与命令根词：/方舟 单抽、/方舟 十连、/方舟 帮助、/方舟 状态
allowed_prefix_list = ['/', '／', '.', '。']
command_root = '方舟'

single_draw_count = 1
ten_draw_count = 10

# 标准寻访基础概率
base_six_rate = 0.02
base_five_rate = 0.08
base_four_rate = 0.50
base_three_rate = 0.40

# 连续 50 次未出 6★ 后，下一次（第 51 抽）起每抽 +2%，直至 100%
pity_start = 50
pity_step = 0.02

# 新寻访特惠：每个卡池前 10 次寻访内必得 1 名 5★ 或以上干员（每池一次）
newbie_guard_draws = 10

# 干员半身像来源（PRTS Wiki），下载后裁剪为 124x360 缓存到 plugin/data 下
avatar_url_template = 'https://torappu.prts.wiki/assets/char_portrait/{char_id}_1.png'
avatar_crop_box = (20, 0, 144, 360)
avatar_request_timeout = (5, 15)

# 单抽立绘来源：PRTS Wiki 媒体文件「立绘_<干员名>_1.png」（精英 1 立绘）
# {md5_first} 为文件名 MD5 的首字符，{md5_prefix} 为前两个字符，{file_name} 为 URL 编码后的文件名
elite_art_url_template = 'https://media.prts.wiki/{md5_first}/{md5_prefix}/{file_name}'
elite_art_request_timeout = (5, 30)
