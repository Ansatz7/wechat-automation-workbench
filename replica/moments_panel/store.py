"""朋友圈定时任务的 SQLite 持久化。"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .formats import normalize_post


def fingerprint(post: dict) -> str:
    relevant = {key: post[key] for key in ("title", "body", "media", "scheduled_at", "visibility", "targets")}
    return hashlib.sha256(json.dumps(relevant, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class Store:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS posts (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    media_json TEXT NOT NULL,
                    scheduled_at TEXT NOT NULL,
                    scheduled_ts REAL,
                    visibility TEXT NOT NULL,
                    targets_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    issues_json TEXT NOT NULL,
                    error TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT '',
                    fingerprint TEXT NOT NULL UNIQUE,
                    created_ts REAL NOT NULL,
                    updated_ts REAL NOT NULL,
                    sent_ts REAL
                );
                CREATE INDEX IF NOT EXISTS idx_posts_due ON posts(status, scheduled_ts);
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    post_id TEXT,
                    at_ts REAL NOT NULL,
                    message TEXT NOT NULL
                );
            """)
            # 进程中断后无法确定上一次是否已经点下“发表”，禁止自动重试。
            changed = db.execute("UPDATE posts SET status='needs_review', error='程序中断时任务正在执行；请核对微信朋友圈后手动处理' WHERE status='running'").rowcount
            pending_now = db.execute("UPDATE posts SET status='needs_review', error='程序重启前的立即发送请求尚未执行；请重新确认' WHERE status='immediate'").rowcount
            if changed:
                db.execute("INSERT INTO events(post_id,at_ts,message) VALUES(NULL,?,?)",
                           (time.time(), f"恢复 {changed} 个执行中任务，已转为需核对"))
            if pending_now:
                db.execute("INSERT INTO events(post_id,at_ts,message) VALUES(NULL,?,?)",
                           (time.time(), f"恢复 {pending_now} 个未执行的立即发送请求，已转为需核对"))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA busy_timeout=10000")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def decode(row):
        item = dict(row)
        item["media"] = json.loads(item.pop("media_json"))
        item["targets"] = json.loads(item.pop("targets_json"))
        item["issues"] = json.loads(item.pop("issues_json"))
        return item

    def list_posts(self):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM posts ORDER BY CASE status WHEN 'running' THEN 0 WHEN 'immediate' THEN 1 WHEN 'queued' THEN 2 WHEN 'needs_review' THEN 3 WHEN 'draft' THEN 4 ELSE 5 END, COALESCE(scheduled_ts, 9999999999), created_ts DESC").fetchall()
            return [self.decode(row) for row in rows]

    def get(self, post_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
            return self.decode(row) if row else None

    def add_many(self, posts, source=""):
        created, skipped = [], 0
        now = time.time()
        with self.connect() as db:
            for post in posts:
                post_id = uuid.uuid4().hex
                cur = db.execute("""INSERT OR IGNORE INTO posts
                    (id,title,body,media_json,scheduled_at,scheduled_ts,visibility,targets_json,
                     status,issues_json,error,source,fingerprint,created_ts,updated_ts)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (post_id, post["title"], post["body"], json.dumps(post["media"], ensure_ascii=False),
                     post["scheduled_at"], post["scheduled_ts"], post["visibility"],
                     json.dumps(post["targets"], ensure_ascii=False), post["status"],
                     json.dumps(post["issues"], ensure_ascii=False), "", source,
                     fingerprint(post), now, now))
                if cur.rowcount:
                    created.append(post_id)
                    db.execute("INSERT INTO events(post_id,at_ts,message) VALUES(?,?,?)",
                               (post_id, now, f"导入任务：{post['status']}"))
                else:
                    skipped += 1
        return {"created": created, "skipped_duplicates": skipped}

    def update(self, post_id, changes):
        old = self.get(post_id)
        if old is None:
            raise KeyError("任务不存在")
        if old["status"] in ("immediate", "running", "posted"):
            raise ValueError("即将发送、执行中或已发布的任务不可编辑")
        raw = {"title": changes.get("title", old["title"]),
               "text": changes.get("body", old["body"]),
               "media": changes.get("media", old["media"]),
               "scheduled_at": changes.get("scheduled_at", old["scheduled_at"]),
               "visibility": changes.get("visibility", old["visibility"]),
               "targets": changes.get("targets", old["targets"])}
        post = normalize_post(raw)
        if old["status"] in ("paused", "needs_review") and post["status"] == "queued":
            post["status"] = old["status"]
        with self.connect() as db:
            try:
                db.execute("""UPDATE posts SET title=?,body=?,media_json=?,scheduled_at=?,scheduled_ts=?,
                    visibility=?,targets_json=?,status=?,issues_json=?,error='',fingerprint=?,updated_ts=?
                    WHERE id=?""",
                    (post["title"], post["body"], json.dumps(post["media"], ensure_ascii=False),
                     post["scheduled_at"], post["scheduled_ts"], post["visibility"],
                     json.dumps(post["targets"], ensure_ascii=False), post["status"],
                     json.dumps(post["issues"], ensure_ascii=False), fingerprint(post), time.time(), post_id))
            except sqlite3.IntegrityError as exc:
                raise ValueError("队列中已有完全相同的图文与时间") from exc
            db.execute("INSERT INTO events(post_id,at_ts,message) VALUES(?,?,?)",
                       (post_id, time.time(), "修改任务"))
        return self.get(post_id)

    def action(self, post_id, action):
        item = self.get(post_id)
        if item is None:
            raise KeyError("任务不存在")
        current = item["status"]
        if action == "pause" and current == "queued":
            status = "paused"
        elif action in ("resume", "requeue") and current in ("paused", "needs_review", "draft"):
            candidate = normalize_post({"title": item["title"], "text": item["body"],
                                        "media": item["media"], "scheduled_at": item["scheduled_at"],
                                        "visibility": item["visibility"], "targets": item["targets"]})
            if candidate["issues"]:
                raise ValueError("暂不能排队：" + "；".join(candidate["issues"]))
            status = "queued"
        else:
            raise ValueError(f"当前状态 {current} 不能执行 {action}")
        with self.connect() as db:
            db.execute("UPDATE posts SET status=?,error='',issues_json='[]',updated_ts=? WHERE id=?",
                       (status, time.time(), post_id))
            db.execute("INSERT INTO events(post_id,at_ts,message) VALUES(?,?,?)",
                       (post_id, time.time(), f"{current} → {status}"))
        return self.get(post_id)

    def remove(self, post_id):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            item = db.execute("SELECT status FROM posts WHERE id=?", (post_id,)).fetchone()
            if item is None:
                raise KeyError("任务不存在")
            if item["status"] in ("immediate", "running"):
                raise ValueError("即将发送或执行中的任务不可移除")
            db.execute("DELETE FROM posts WHERE id=?", (post_id,))
            db.execute("INSERT INTO events(post_id,at_ts,message) VALUES(?,?,?)",
                       (post_id, time.time(), "删除执行记录" if item["status"] == "posted" else "从队列移除"))

    def remove_many(self, post_ids):
        """一次移除选中的未执行任务；任何一条状态不合适时整批保留。"""
        if not isinstance(post_ids, list) or not 1 <= len(post_ids) <= 500:
            raise ValueError("请选择 1–500 条队列任务")
        if any(not isinstance(post_id, str) or len(post_id) != 32 for post_id in post_ids):
            raise ValueError("队列任务编号无效或重复")
        if len(set(post_ids)) != len(post_ids):
            raise ValueError("队列任务编号无效或重复")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            placeholders = ",".join("?" for _ in post_ids)
            rows = db.execute(
                f"SELECT id,status FROM posts WHERE id IN ({placeholders})", post_ids
            ).fetchall()
            if len(rows) != len(post_ids):
                raise ValueError("所选任务已发生变化，请刷新队列")
            if any(row["status"] not in ("queued", "draft", "paused", "needs_review") for row in rows):
                raise ValueError("所选任务包含发送中或已执行的内容，请刷新队列")
            db.execute(f"DELETE FROM posts WHERE id IN ({placeholders})", post_ids)
            now = time.time()
            db.executemany("INSERT INTO events(post_id,at_ts,message) VALUES(?,?,?)",
                           [(post_id, now, "批量移出队列") for post_id in post_ids])
        return {"removed": len(post_ids)}

    def claim_due(self):
        now = time.time()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM posts WHERE status='queued' AND scheduled_ts<=? ORDER BY scheduled_ts LIMIT 1", (now,)).fetchone()
            if row is None:
                return None
            item = self.decode(row)
            if now - item["scheduled_ts"] > 300:
                db.execute("UPDATE posts SET status='needs_review',error=?,updated_ts=? WHERE id=?",
                           ("发送时间已错过 5 分钟；没有补发", now, item["id"]))
                db.execute("INSERT INTO events(post_id,at_ts,message) VALUES(?,?,?)",
                           (item["id"], now, "过期任务转为需核对"))
                return "expired"
            db.execute("UPDATE posts SET status='running',updated_ts=? WHERE id=?", (now, item["id"]))
            db.execute("INSERT INTO events(post_id,at_ts,message) VALUES(?,?,?)",
                       (item["id"], now, "开始发送"))
            return item

    def request_immediate(self, post_id):
        """即时发送不要求发送时间，但必须通过正文、图片和可见范围校验。"""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
            if row is None:
                raise KeyError("任务不存在")
            item = self.decode(row)
            if item["status"] not in ("draft", "paused", "queued", "needs_review"):
                raise ValueError("当前任务不能立即发送")
            busy = db.execute("SELECT 1 FROM posts WHERE status IN ('immediate','running') LIMIT 1").fetchone()
            if busy:
                raise ValueError("已有图文正在发送，请等待其完成")
            candidate = normalize_post({"title": item["title"], "text": item["body"],
                                        "media": item["media"], "scheduled_at": item["scheduled_at"],
                                        "visibility": item["visibility"], "targets": item["targets"]},
                                       require_schedule=False)
            if candidate["issues"]:
                raise ValueError("暂不能立即发送：" + "；".join(candidate["issues"]))
            now = time.time()
            db.execute("UPDATE posts SET status='immediate',issues_json='[]',error='',updated_ts=? WHERE id=?",
                       (now, post_id))
            db.execute("INSERT INTO events(post_id,at_ts,message) VALUES(?,?,?)",
                       (post_id, now, "用户确认立即发送"))
        return self.get(post_id)

    def claim_immediate(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM posts WHERE status='immediate' ORDER BY updated_ts LIMIT 1").fetchone()
            if row is None:
                return None
            item = self.decode(row)
            now = time.time()
            db.execute("UPDATE posts SET status='running',updated_ts=? WHERE id=?", (now, item["id"]))
            db.execute("INSERT INTO events(post_id,at_ts,message) VALUES(?,?,?)",
                       (item["id"], now, "开始立即发送"))
            return item

    def finish(self, post_id, success, detail):
        now = time.time()
        status = "posted" if success else "needs_review"
        with self.connect() as db:
            db.execute("UPDATE posts SET status=?,error=?,sent_ts=?,updated_ts=? WHERE id=?",
                       (status, "" if success else detail[:1000], now if success else None, now, post_id))
            db.execute("INSERT INTO events(post_id,at_ts,message) VALUES(?,?,?)",
                       (post_id, now, "已发布" if success else "发送失败，需核对原因"))

    def events(self, limit=12):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
