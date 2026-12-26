"""
OlivOS 事件入口模块。

只保留插件需要的回调：初始化、私聊/群聊消息、保存事件与卡池/干员更新、提醒定时任务；
具体消息解析与业务逻辑都在 message.py 中完成。
"""

from . import message, utils, webui

# scheduleAPI 需要包含该接口的 OlivOS 核心；旧版核心缺少该导出时跳过定时任务声明
try:
    from OlivOS import scheduleAPI
except Exception:
    scheduleAPI = None


class Event:
    def init(plugin_event, Proc):
        """插件初始化入口。"""
        utils.set_runtime_proc(Proc)
        message.handle_init(plugin_event, Proc)

    def init_after(plugin_event, Proc):
        """插件初始化后处理入口。"""
        message.handle_init_after(plugin_event, Proc)

    def private_message(plugin_event, Proc):
        """私聊消息入口。"""
        message.handle_private_message(plugin_event, Proc)

    def group_message(plugin_event, Proc):
        """群聊消息入口。"""
        message.handle_group_message(plugin_event, Proc)

    def save(plugin_event, Proc):
        """插件卸载保存入口。"""
        message.handle_save(plugin_event, Proc)

    def menu(plugin_event, Proc):
        """插件 WebUI 页面请求入口（WebUI 请求复用 menu 事件）。"""
        webui.handle_webui_event(plugin_event, Proc)

    if scheduleAPI is not None:

        @staticmethod
        @scheduleAPI.cron(id='daily_pool_update', hour=16, minute=5)
        def daily_pool_update(Proc):
            """每日 16:05（宿主调度时区）自动更新卡池数据。"""
            message.check_and_update_pools(Proc, force=True)

        @staticmethod
        @scheduleAPI.interval(id='pool_auto_check', hours=1)
        def pool_auto_check(Proc):
            """之后每小时检查：当前卡池全部过期时自动更新（启动时由 init 异步触发检查）。"""
            message.check_and_update_pools(Proc)

        @staticmethod
        @scheduleAPI.interval(id='reminder_tick', minutes=1, run_on_start=True)
        def reminder_tick(Proc):
            """启动后立即检查一次，之后每分钟发送到期的理智/签到提醒。"""
            message.check_reminders(Proc)

        @staticmethod
        @scheduleAPI.interval(id='operator_auto_check', hours=1)
        def operator_auto_check(Proc):
            """之后每小时检查：干员数据过期（默认 7 天）时自动更新（启动时由 init 异步触发检查）。"""
            message.check_and_update_operators(Proc)
