"""测试替身：模拟 OlivOS 的事件、Proc 与用户配置数据库。"""

import copy
from types import SimpleNamespace


class FakeDatabase:
    """内存版 Proc.database，支持注入读写异常。"""

    def __init__(self):
        self.user_configs = {}
        self.get_error = None
        self.set_error = None

    def get_user_config(self, namespace, key, platform, user_id, default_value=None, pkl=False):
        if self.get_error is not None:
            raise self.get_error
        return self.user_configs.get((namespace, key, platform, str(user_id)), default_value)

    def set_user_config(self, namespace, key, value, platform, user_id, pkl=False):
        if self.set_error is not None:
            raise self.set_error
        self.user_configs[(namespace, key, platform, str(user_id))] = copy.deepcopy(value)
        return True


class FakeProc:
    """插件加载器进程对象替身。"""

    def __init__(self):
        self.database = FakeDatabase()
        self.logs = []

    def log(self, level, message, segment=None):
        self.logs.append((level, message))


class FakeEvent:
    """消息事件替身，记录插件回复。"""

    def __init__(self, message='/方舟 帮助', user_id=20002, group_id=-1, self_id=10001):
        self.base_info = {'self_id': self_id}
        self.bot_info = SimpleNamespace(id=self_id, hash='bot-hash')
        self.platform = {'platform': 'qq', 'sdk': 'onebot', 'model': 'default'}
        self.data = SimpleNamespace(
            message=message,
            sender={'name': 'tester'},
            user_id=user_id,
            group_id=group_id,
        )
        self.replies = []
        self.reply_kwargs = []

    def reply(self, text, **kwargs):
        self.replies.append(text)
        self.reply_kwargs.append(kwargs)
