"""定时提醒（reminders）测试：SQLite 存取、到期处理与主动发送。"""

import sqlite3
from types import SimpleNamespace

from fakes import FakeProc

import OlivOSArknightsAssistant.reminders as reminders


def _context(**overrides):
    context = {
        'user_key': 'qq:100',
        'bot_hash': 'bot-hash',
        'platform': 'qq',
        'sdk': 'onebot',
        'send_type': 'private',
        'target_id': '100',
        'host_id': None,
    }
    context.update(overrides)
    return context


def test_init_and_add_list_round_trip():
    assert reminders.init_db() is True
    reminder_id = reminders.add_reminder(_context(), 'sanity', '理智满了', 1000, 'once', now=500)
    assert reminder_id is not None
    items = reminders.list_reminders('private', '100')
    assert [item['id'] for item in items] == [reminder_id]
    assert items[0]['kind'] == 'sanity'
    assert items[0]['message'] == '理智满了'
    assert items[0]['due_ts'] == 1000
    assert items[0]['repeat_mode'] == 'once'
    assert items[0]['platform'] == 'qq'
    assert reminders.list_reminders('private', '200') == []
    assert reminders.list_reminders('group', '100') == []


def test_add_reminder_rejects_incomplete_context():
    reminders.init_db()
    assert (
        reminders.add_reminder(
            {'user_key': '', 'bot_hash': 'h', 'send_type': 'private', 'target_id': '1'}, 'sanity', 'x', 1
        )
        is None
    )
    assert reminders.add_reminder({'user_key': 'qq:1'}, 'sanity', 'x', 1) is None
    assert reminders.upsert_daily_reminder({'user_key': 'qq:1'}, 'signin', 'x', 1) is None


def test_upsert_daily_reminder_updates_existing():
    reminders.init_db()
    first = reminders.upsert_daily_reminder(_context(), 'signin', '签到一', 2000, now=100)
    second = reminders.upsert_daily_reminder(_context(message='ignored'), 'signin', '签到二', 3000, now=200)
    assert first == second
    items = reminders.list_reminders('private', '100')
    assert len(items) == 1
    assert items[0]['message'] == '签到二'
    assert items[0]['due_ts'] == 3000


def test_cancel_reminder_and_cancel_all():
    reminders.init_db()
    first = reminders.add_reminder(_context(), 'sanity', '甲', 1000)
    second = reminders.add_reminder(_context(), 'signin', '乙', 2000)
    group = reminders.add_reminder(_context(send_type='group', target_id='999'), 'sanity', '丙', 3000)
    assert first and second and group

    assert reminders.cancel_reminder('private', '100', first) is True
    assert reminders.cancel_reminder('private', '100', first) is False
    assert [item['id'] for item in reminders.list_reminders('private', '100')] == [second]
    assert reminders.cancel_all('private', '100') == 1
    assert reminders.list_reminders('private', '100') == []
    assert [item['id'] for item in reminders.list_reminders('group', '999')] == [group]


def test_get_due_reminders_filters_and_orders():
    reminders.init_db()
    later = reminders.add_reminder(_context(), 'sanity', '后', 2000)
    due_later = reminders.add_reminder(_context(), 'sanity', '先', 1000)
    future = reminders.add_reminder(_context(), 'sanity', '未来', 3000)
    due = reminders.get_due_reminders(now=2000)
    assert [item['id'] for item in due] == [due_later, later]
    assert future not in [item['id'] for item in due]
    assert reminders.get_due_reminders(now=999) == []


def test_process_due_sends_once_and_reschedules_daily():
    reminders.init_db()
    fixed_id = reminders.add_reminder(_context(), 'sanity', '单次', 1000)
    daily_id = reminders.add_reminder(_context(), 'signin', '每日', 1000, 'daily')
    sent = []

    def sender(Proc, reminder):
        sent.append(reminder['id'])
        return True

    now = 1000 + 5 * 86400
    assert reminders.process_due(FakeProc(), now=now, sender=sender) == 2
    assert sent == [fixed_id, daily_id]

    items = reminders.list_reminders('private', '100')
    assert [item['id'] for item in items] == [daily_id]
    assert items[0]['due_ts'] > now
    assert items[0]['due_ts'] == 1000 + 6 * 86400
    assert reminders.process_due(FakeProc(), now=now, sender=sender) == 0


def test_process_due_keeps_reminder_on_send_failure():
    reminders.init_db()
    reminder_id = reminders.add_reminder(_context(), 'sanity', '单次', 1000)

    def failing_sender(Proc, reminder):
        raise RuntimeError('boom')

    proc = FakeProc()
    assert reminders.process_due(proc, now=1000, sender=failing_sender) == 0
    assert [item['id'] for item in reminders.list_reminders('private', '100')] == [reminder_id]
    assert any('发送提醒异常' in message for _, message in proc.logs)

    assert reminders.process_due(proc, now=1000, sender=lambda Proc, r: False) == 0
    assert reminders.process_due(proc, now=1000, sender=lambda Proc, r: True) == 1
    assert reminders.list_reminders('private', '100') == []


class _FakeEvent:
    def __init__(self):
        self.sent = []

    def send(self, send_type, target_id, message, **kwargs):
        self.sent.append((send_type, target_id, message, kwargs))
        return {'active': True}


class _FakeOlivOS:
    def __init__(self):
        self.events = []
        self.fake_kwargs = []

        outer = self

        class API:
            @staticmethod
            def Event(sdk_event, log_func):
                event = _FakeEvent()
                event.sdk_event = sdk_event
                outer.events.append(event)
                return event

        class contentAPI:
            @staticmethod
            def fake_sdk_event(bot_info, **kwargs):
                outer.fake_kwargs.append((bot_info, kwargs))
                return SimpleNamespace(bot_info=bot_info)

        self.API = API
        self.contentAPI = contentAPI


def test_send_active_message_private_and_group(monkeypatch):
    fake_olivos = _FakeOlivOS()
    monkeypatch.setattr(reminders, '_import_olivos', lambda: fake_olivos)
    bot = SimpleNamespace(id=10001, hash='bot-hash', platform={'sdk': 'onebot', 'platform': 'qq'})
    proc = FakeProc()
    proc.Proc_data = {'bot_info_dict': {'bot-hash': bot}}

    reminder = {
        'id': 1,
        'bot_hash': 'bot-hash',
        'send_type': 'private',
        'target_id': '20002',
        'host_id': None,
        'message': '提醒内容',
    }
    assert reminders.send_active_message(proc, reminder) is True
    assert fake_olivos.events[0].sent == [('private', 20002, '提醒内容', {})]
    assert fake_olivos.events[0].sdk_event.bot_info is bot
    assert fake_olivos.fake_kwargs[0][1]['message_mode_tx'] == 'olivos_string'

    reminder_group = {
        'id': 2,
        'bot_hash': 'bot-hash',
        'send_type': 'group',
        'target_id': '-12345',
        'host_id': '6789',
        'message': '群提醒',
    }
    assert reminders.send_active_message(proc, reminder_group) is True
    assert fake_olivos.events[1].sent == [('group', -12345, '群提醒', {'host_id': 6789})]


def test_send_active_message_failures(monkeypatch):
    proc = FakeProc()
    assert reminders.send_active_message(proc, {'bot_hash': 'missing'}) is False

    class _FailingEvent(_FakeEvent):
        def send(self, *args, **kwargs):
            raise RuntimeError('network down')

    class _FailingOlivOS(_FakeOlivOS):
        def __init__(self, result=None, fail=False):
            super().__init__()
            self.result = result
            self.fail = fail

            class API:
                @staticmethod
                def Event(sdk_event, log_func):
                    event = _FailingEvent() if fail else _FakeEvent()
                    event.result = result
                    return event

            class contentAPI:
                @staticmethod
                def fake_sdk_event(bot_info, **kwargs):
                    return SimpleNamespace(bot_info=bot_info)

            self.API = API
            self.contentAPI = contentAPI

    class _ResultEvent(_FakeEvent):
        def __init__(self, result):
            super().__init__()
            self.result = result

        def send(self, *args, **kwargs):
            super().send(*args, **kwargs)
            return self.result

    bot = SimpleNamespace(id=10001, hash='bot-hash')
    proc.Proc_data = {'bot_info_dict': {'bot-hash': bot}}
    reminder = {
        'id': 1,
        'bot_hash': 'bot-hash',
        'send_type': 'private',
        'target_id': '1',
        'host_id': None,
        'message': 'x',
    }

    failing = _FailingOlivOS(fail=True)
    monkeypatch.setattr(reminders, '_import_olivos', lambda: failing)
    assert reminders.send_active_message(proc, reminder) is False

    class _FalseOlivOS:
        class contentAPI:
            @staticmethod
            def fake_sdk_event(bot_info, **kwargs):
                return SimpleNamespace(bot_info=bot_info)

        class API:
            @staticmethod
            def Event(sdk_event, log_func):
                return _ResultEvent({'active': False, 'data': {'error': 'denied'}})

    monkeypatch.setattr(reminders, '_import_olivos', lambda: _FalseOlivOS())
    assert reminders.send_active_message(proc, reminder) is False

    class _ZeroOlivOS:
        class contentAPI:
            @staticmethod
            def fake_sdk_event(bot_info, **kwargs):
                return SimpleNamespace(bot_info=bot_info)

        class API:
            @staticmethod
            def Event(sdk_event, log_func):
                return _ResultEvent(False)

    monkeypatch.setattr(reminders, '_import_olivos', lambda: _ZeroOlivOS())
    assert reminders.send_active_message(proc, reminder) is False


def test_reminders_when_connection_unavailable(monkeypatch):
    monkeypatch.setattr(reminders, '_connect', lambda: None)
    assert reminders.init_db() is False
    assert reminders.add_reminder(_context(), 'sanity', 'x', 1) is None
    assert reminders.upsert_daily_reminder(_context(), 'signin', 'x', 1) is None
    assert reminders.list_reminders('private', '1') is None
    assert reminders.cancel_reminder('private', '1', 1) is False
    assert reminders.cancel_all('private', '1') == -1
    assert reminders.get_due_reminders(1) is None
    assert reminders._mark_sent({'id': 1, 'repeat_mode': 'once'}, 1) is False
    assert reminders.process_due(FakeProc(), now=1, sender=lambda p, r: True) == 0


class _BrokenConnection:
    row_factory = None

    def execute(self, *args, **kwargs):
        raise sqlite3.Error('broken')

    def commit(self):
        pass

    def close(self):
        pass


def test_reminders_sqlite_errors(monkeypatch):
    monkeypatch.setattr(reminders, '_connect', lambda: _BrokenConnection())
    assert reminders.init_db() is False
    assert reminders.add_reminder(_context(), 'sanity', 'x', 1) is None
    assert reminders.upsert_daily_reminder(_context(), 'signin', 'x', 1) is None
    assert reminders.list_reminders('private', '1') is None
    assert reminders.cancel_reminder('private', '1', 1) is False
    assert reminders.cancel_all('private', '1') == -1
    assert reminders.get_due_reminders(1) is None
    assert reminders._mark_sent({'id': 1, 'repeat_mode': 'once'}, 1) is False


def test_connect_handles_path_error(monkeypatch):
    def fail_path():
        raise OSError('disk unavailable')

    monkeypatch.setattr(reminders.storage, 'get_reminder_db_path', fail_path)
    assert reminders._connect() is None


def test_import_olivos_and_non_numeric_target():
    olivos = reminders._import_olivos()
    assert hasattr(olivos, 'API')
    assert reminders._coerce_target('42') == 42
    assert reminders._coerce_target('abc') == 'abc'


def test_process_due_logs_mark_failure(monkeypatch):
    reminders.init_db()
    reminders.add_reminder(_context(), 'sanity', 'x', 1000)
    monkeypatch.setattr(reminders, '_mark_sent', lambda reminder, now: False)
    proc = FakeProc()
    assert reminders.process_due(proc, now=1000, sender=lambda p, r: True) == 0
    assert any('标记提醒状态失败' in text for _, text in proc.logs)
