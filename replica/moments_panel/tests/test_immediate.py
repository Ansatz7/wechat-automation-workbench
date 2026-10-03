"""立即发送队列的安全边界测试，不连接微信。"""

from __future__ import annotations

import tempfile
import threading
import unittest
import json
from pathlib import Path
from unittest.mock import patch

from moments_panel.formats import normalize_post
from moments_panel.server import Panel
from moments_panel.store import Store


class ImmediateQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.image = self.root / "photo.png"
        self.image.write_bytes(b"\x89PNG\r\n\x1a\n")
        self.store = Store(self.root / "queue.sqlite3")

    def add_post(self, *, media=True):
        post = normalize_post({
            "title": "立即发送测试", "text": "测试正文",
            "media": [str(self.image)] if media else [],
            "scheduled_at": "", "visibility": "private", "targets": [],
        })
        return self.store.add_many([post], "test")["created"][0]

    def test_immediate_runs_with_scheduler_disabled_and_no_schedule(self):
        post_id = self.add_post()
        self.assertEqual(self.store.request_immediate(post_id)["status"], "immediate")

        panel = Panel.__new__(Panel)
        panel.store = self.store
        panel.scheduler_enabled = False
        panel.lock = threading.Lock()
        panel.stop_event = threading.Event()
        called = threading.Event()

        def fake_send(item):
            self.assertEqual(item["id"], post_id)
            self.store.finish(post_id, True, "mocked")
            called.set()

        panel.send = fake_send
        worker = threading.Thread(target=panel.worker, daemon=True)
        worker.start()
        self.assertTrue(called.wait(4), "关闭定时器时也应处理立即发送请求")
        panel.stop_event.set()
        worker.join(2)
        self.assertEqual(self.store.get(post_id)["status"], "posted")

    def test_missing_image_cannot_be_sent_now(self):
        post_id = self.add_post(media=False)
        with self.assertRaisesRegex(ValueError, "缺少图片"):
            self.store.request_immediate(post_id)
        self.assertEqual(self.store.get(post_id)["status"], "draft")

    def test_unclaimed_request_does_not_send_after_restart(self):
        post_id = self.add_post()
        self.store.request_immediate(post_id)
        reopened = Store(self.root / "queue.sqlite3")
        self.assertEqual(reopened.get(post_id)["status"], "needs_review")
        self.assertIsNone(reopened.claim_immediate())

    def test_preparation_failure_leaves_review_status(self):
        post_id = self.add_post()
        self.store.request_immediate(post_id)
        item = self.store.claim_immediate()
        blocked = self.root / "blocked"
        blocked.write_text("file, not directory", encoding="utf-8")
        panel = Panel.__new__(Panel)
        panel.store = self.store
        with patch("moments_panel.server.DATA", blocked):
            panel.send(item)
        self.assertEqual(self.store.get(post_id)["status"], "needs_review")

    def test_edited_queue_body_is_used_for_publishing(self):
        """发布时应读取队列里保存的新正文，不重新读取导入来源文件。"""
        post_id = self.add_post()
        self.store.update(post_id, {"body": "昨晚在发布台修改的正文"})
        panel = Panel.__new__(Panel)
        panel.store = self.store

        def fake_run(command, **_kwargs):
            text_path = Path(command[command.index("--text-file") + 1])
            self.assertEqual(text_path.read_text(encoding="utf-8"), "昨晚在发布台修改的正文")
            return type("Result", (), {
                "returncode": 0,
                "stdout": json.dumps({"published": True, "text_matches": True,
                                      "image_count_matches": True, "visibility_matches": True}),
                "stderr": "",
            })()

        with patch("moments_panel.server.DATA", self.root), patch(
            "moments_panel.server.subprocess.run", side_effect=fake_run
        ):
            panel.send(self.store.get(post_id))
        self.assertEqual(self.store.get(post_id)["status"], "posted")


if __name__ == "__main__":
    unittest.main()
