"""测试替身：模拟 OlivOS 的事件与 Proc。"""

from types import SimpleNamespace


class FakeProc:
    """插件加载器进程对象替身。"""

    def __init__(self):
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
