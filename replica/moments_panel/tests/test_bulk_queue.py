"""队列批量移除的原子性与执行状态保护。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from moments_panel.formats import normalize_post
from moments_panel.store import Store


class BulkQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.image = self.root / "photo.png"
        self.image.write_bytes(b"\x89PNG\r\n\x1a\n")
        self.store = Store(self.root / "queue.sqlite3")

    def add_post(self, title):
        post = normalize_post({
            "title": title, "text": "测试正文", "media": [str(self.image)],
            "scheduled_at": "", "visibility": "private", "targets": [],
        })
        return self.store.add_many([post], "test")["created"][0]

    def test_remove_selected_drafts_only(self):
        first = self.add_post("第一篇")
        second = self.add_post("第二篇")
        third = self.add_post("第三篇")
        self.assertEqual(self.store.remove_many([first, second]), {"removed": 2})
        self.assertIsNone(self.store.get(first))
        self.assertIsNone(self.store.get(second))
        self.assertIsNotNone(self.store.get(third))

    def test_rejects_whole_batch_if_any_task_is_sending(self):
        draft = self.add_post("草稿")
        sending = self.add_post("发送中")
        self.store.request_immediate(sending)
        with self.assertRaisesRegex(ValueError, "发送中或已执行"):
            self.store.remove_many([draft, sending])
        self.assertIsNotNone(self.store.get(draft))
        self.assertIsNotNone(self.store.get(sending))

    def test_rejects_missing_or_duplicate_ids(self):
        draft = self.add_post("草稿")
        with self.assertRaises(ValueError):
            self.store.remove_many([draft, draft])
        with self.assertRaisesRegex(ValueError, "已发生变化"):
            self.store.remove_many([draft, "0" * 32])
        self.assertIsNotNone(self.store.get(draft))


if __name__ == "__main__":
    unittest.main()
