"""消息工作台的误发、重复发送和定时边界测试；不操作微信。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from message_panel.store import Store
from message_panel.driver import unique_result, resolve, validate_text
from message_panel.server import Panel


class MessageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name)/'queue.db')
        self.item = self.store.save(dict(username='filehelper',name='文件传输助手',text='测试'))

    def ready(self):
        self.store.action(self.item['id'],'preview')
        item = self.store.claim()
        self.assertEqual(item['operation'],'preview')
        self.store.finish(item['id'],'ready','预览通过')

    def test_cannot_send_without_preview(self):
        with self.assertRaises(ValueError): self.store.action(self.item['id'],'send')

    def test_duplicate_send_is_rejected_and_claimed_once(self):
        self.ready()
        self.store.action(self.item['id'],'send')
        with self.assertRaises(ValueError): self.store.action(self.item['id'],'send')
        self.assertEqual(self.store.claim()['operation'],'send')
        self.assertIsNone(self.store.claim())

    def test_edit_invalidates_preview(self):
        self.ready()
        self.item['text']='修改后的消息'
        self.store.save(self.item)
        with self.assertRaises(ValueError): self.store.action(self.item['id'],'send')

    def test_stale_confirmation_cannot_send_new_revision(self):
        self.ready()
        with self.assertRaises(ValueError):
            self.store.action(self.item['id'],'send',expected_updated=self.item['updated'])

    def test_success_requires_explicit_readback(self):
        self.ready()
        self.store.action(self.item['id'],'send')
        item=self.store.claim()
        panel=Panel.__new__(Panel)
        panel.data=Path(self.tmp.name)
        panel.store=self.store
        with patch('message_panel.server.invoke', return_value={'sent':True,'verified':False}):
            panel.execute(item)
        self.assertEqual(self.store.get(item['id'])['status'],'needs_review')

    def test_restart_does_not_replay(self):
        self.ready()
        self.store.action(self.item['id'],'send')
        recovered=Store(self.store.path)
        self.assertIsNone(recovered.claim(True))
        self.assertEqual(recovered.get(self.item['id'])['status'],'needs_review')

    def test_disabled_scheduler_and_expired_task(self):
        with self.store.connect() as db:
            db.execute("UPDATE messages SET status='queued',due=1")
        self.assertIsNone(self.store.claim(False))
        self.assertEqual(self.store.get(self.item['id'])['status'],'queued')
        self.assertIsNone(self.store.claim(True))
        self.assertEqual(self.store.get(self.item['id'])['status'],'needs_review')

    def test_schedule_requires_time(self):
        self.ready()
        with self.assertRaises(ValueError): self.store.action(self.item['id'],'schedule')

    def test_pause_blocks_claim(self):
        with self.store.connect() as db: db.execute("UPDATE messages SET status='queued',due=1")
        self.store.action(self.item['id'],'pause')
        self.assertIsNone(self.store.claim(True))

    def test_worker_failure_does_not_retry(self):
        self.ready()
        self.store.action(self.item['id'],'send')
        item=self.store.claim()
        panel=Panel.__new__(Panel)
        panel.data=Path(self.tmp.name)
        panel.store=self.store
        with patch('message_panel.server.invoke', side_effect=RuntimeError('发送结果不明')):
            panel.execute(item)
        self.assertEqual(self.store.get(item['id'])['status'],'needs_review')
        self.assertIsNone(self.store.claim(True))
        self.assertFalse((panel.data/(item['id']+'.txt')).exists())

    def test_ambiguous_search_does_not_pick_first(self):
        with self.assertRaises(ValueError):
            unique_result([dict(aid='1',name='小明'),dict(aid='2',name='小明')],'小明')
        with self.assertRaises(ValueError):
            unique_result([dict(aid='1',name='小明同学')],'小明')

    def test_db_duplicate_display_names_rejected(self):
        class FakeDB:
            def search_contact(self, keyword):
                rows=[dict(username='wxid_a',remark='小明',nick_name='A'),dict(username='wxid_b',remark='小明',nick_name='B')]
                return rows[:1] if keyword=='wxid_a' else rows
        with self.assertRaises(ValueError): resolve(FakeDB(),'wxid_a')

    def test_text_limits_and_newlines(self):
        self.assertEqual(validate_text('第一行\r\n第二行'),'第一行\n第二行')
        for text in (' ', 'a'*2001, 'test\x00', None):
            with self.assertRaises(ValueError): validate_text(text)


if __name__=='__main__': unittest.main()
