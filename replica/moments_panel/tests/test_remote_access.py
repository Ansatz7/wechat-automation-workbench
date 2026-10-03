"""Tailscale Serve 域名与面板令牌的访问边界测试。"""

from __future__ import annotations

import http.client
import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from moments_panel.server import make_handler


class DummyPanel:
    token = "test-panel-token"

    def set_scheduler(self, enabled):
        return enabled


class RemoteAccessTests(unittest.TestCase):
    def setUp(self):
        origin = "https://eva.tailce7f20.ts.net"
        self.origin = origin
        with patch.dict(os.environ, {"MOMENTS_TAILSCALE_ORIGIN": origin}):
            handler = make_handler(DummyPanel(), 17865)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join(2)

    def request(self, method, path, headers, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_tailnet_host_can_open_and_control_with_token(self):
        """只有配置的域名配合正确来源和令牌才能修改状态。"""
        host = "eva.tailce7f20.ts.net"
        status, _ = self.request("GET", "/", {"Host": host})
        self.assertEqual(status, 200)
        payload = json.dumps({"enabled": False}).encode("utf-8")
        status, _ = self.request("POST", "/api/scheduler", {
            "Host": host, "Origin": self.origin,
            "X-Panel-Token": DummyPanel.token,
            "Content-Type": "application/json",
        }, payload)
        self.assertEqual(status, 200)

    def test_other_host_or_origin_is_rejected(self):
        """非配置域名不能直接读取页面或跨来源调用接口。"""
        status, _ = self.request("GET", "/", {"Host": "other.tailce7f20.ts.net"})
        self.assertEqual(status, 403)
        payload = json.dumps({"enabled": False}).encode("utf-8")
        status, _ = self.request("POST", "/api/scheduler", {
            "Host": "eva.tailce7f20.ts.net", "Origin": "https://other.tailce7f20.ts.net",
            "X-Panel-Token": DummyPanel.token,
            "Content-Type": "application/json",
        }, payload)
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
