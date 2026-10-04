"""「微信是否运行」的判断；Linux 只读 /proc，不连接微信。"""

import sys
import unittest
from unittest.mock import patch

from moments_panel import server


@unittest.skipUnless(sys.platform == "linux", "仅 Linux")
class LinuxWechatRunningTests(unittest.TestCase):
    def test_true_when_a_process_is_named_wechat(self):
        with patch.object(server.Path, "glob", return_value=[server.Path("/proc/1/comm")]), \
             patch.object(server.Path, "read_text", return_value="wechat\n"):
            self.assertTrue(server.wechat_is_running())

    def test_false_for_other_names_and_unreadable_entries(self):
        def read(self, **kwargs):
            if str(self).startswith("/proc/2/"):
                raise OSError
            return "WeChatAppEx\n"
        with patch.object(server.Path, "glob", return_value=[server.Path("/proc/1/comm"),
                                                             server.Path("/proc/2/comm")]), \
             patch.object(server.Path, "read_text", read):
            self.assertFalse(server.wechat_is_running())


if __name__ == "__main__":
    unittest.main()
