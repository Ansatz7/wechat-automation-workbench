"""消息任务持久化；发送请求只能领取一次，中断不重发。"""
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from .driver import validate_text

TZ = timezone(timedelta(hours=8))


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY, username TEXT NOT NULL, name TEXT NOT NULL,
                text TEXT NOT NULL, scheduled_at TEXT NOT NULL DEFAULT '', due REAL,
                status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', created REAL NOT NULL,
                updated REAL NOT NULL)''')
            db.execute("UPDATE messages SET status='needs_review', detail='程序中断，请核对微信后处理' WHERE status IN ('running','immediate','previewing','preview_pending')")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def all(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM messages ORDER BY created DESC')]

    def get(self, ident):
        with self.connect() as db:
            row = db.execute('SELECT * FROM messages WHERE id=?', (ident,)).fetchone()
            if row is None:
                raise ValueError('消息不存在')
            return dict(row)

    def save(self, data):
        text = validate_text(data.get('text'))
        username, name = data.get('username'), data.get('name')
        if not isinstance(username, str) or not username.strip() or len(username) > 200:
            raise ValueError('请先选择接收人')
        if not isinstance(name, str) or not name.strip() or len(name) > 200:
            raise ValueError('联系人名称无效')
        schedule = data.get('scheduled_at') or ''
        due = None
        if schedule:
            due = datetime.strptime(schedule, '%Y-%m-%dT%H:%M').replace(tzinfo=TZ).timestamp()
            if due <= time.time():
                raise ValueError('定时时间必须晚于当前时间（北京时间）')
        ident = data.get('id') or uuid.uuid4().hex
        with self.connect() as db:
            row = db.execute('SELECT status FROM messages WHERE id=?', (ident,)).fetchone()
            if row and row['status'] not in ('draft', 'ready', 'paused'):
                raise ValueError('此状态不可编辑；需核对和已发送记录不能覆盖')
            now = time.time()
            if row:
                db.execute("UPDATE messages SET username=?,name=?,text=?,scheduled_at=?,due=?,status='draft',detail='',updated=? WHERE id=?",
                           (username, name, text, schedule, due, now, ident))
            else:
                db.execute("INSERT INTO messages VALUES(?,?,?,?,?,?,'draft','',?,?)",
                           (ident, username, name, text, schedule, due, now, now))
        return self.get(ident)

    def action(self, ident, action, expected_updated=None):
        rules = {'preview': (('draft','ready','paused'), 'preview_pending'),
                 'send': (('ready',), 'immediate'), 'schedule': (('ready',), 'queued'),
                 'pause': (('queued',), 'paused'), 'reviewed': (('needs_review',), 'closed'),
                 'archive': (('draft','ready','paused'), 'closed')}
        if action not in rules:
            raise ValueError('未知操作')
        allowed, target = rules[action]
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM messages WHERE id=?', (ident,)).fetchone()
            if row is None or row['status'] not in allowed:
                raise ValueError('任务状态已变化，请刷新；发送必须先预览')
            if expected_updated is not None and row['updated'] != expected_updated:
                raise ValueError('消息已在其他页面修改，请重新核对内容')
            if action == 'schedule' and (not row['due'] or row['due'] <= time.time()):
                raise ValueError('请先编辑未来的定时时间并重新预览')
            db.execute('UPDATE messages SET status=?,detail=?,updated=? WHERE id=?',
                       (target, '', time.time(), ident))
        return self.get(ident)

    def claim(self, enabled=False):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            now = time.time()
            if enabled:
                db.execute("UPDATE messages SET status='needs_review',detail='错过计划时间超过 5 分钟，未补发' WHERE status='queued' AND due<?", (now-300,))
            row = db.execute("SELECT * FROM messages WHERE status IN ('preview_pending','immediate') OR (status='queued' AND due<=? AND ?=1) ORDER BY CASE status WHEN 'immediate' THEN 0 WHEN 'preview_pending' THEN 1 ELSE 2 END, created LIMIT 1", (now, int(enabled))).fetchone()
            if row is None:
                return None
            item = dict(row)
            item['operation'] = 'preview' if row['status'] == 'preview_pending' else 'send'
            db.execute('UPDATE messages SET status=?,updated=? WHERE id=?',
                       ('previewing' if item['operation']=='preview' else 'running', now, row['id']))
            return item

    def finish(self, ident, status, detail, name=None):
        with self.connect() as db:
            db.execute('UPDATE messages SET status=?,detail=?,name=COALESCE(?,name),updated=? WHERE id=?',
                       (status, detail, name, time.time(), ident))
