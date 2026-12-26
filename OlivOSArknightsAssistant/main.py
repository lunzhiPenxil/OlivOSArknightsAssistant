"""
OlivOS 事件入口模块。

只保留插件需要的回调：初始化、私聊/群聊消息与保存事件；
具体消息解析与业务逻辑都在 message.py 中完成。
"""

from . import message, utils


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
