"""本机消息工作台，默认不启用定时发送。"""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from .store import Store

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent


def invoke(args, timeout=150):
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    proc = subprocess.run([sys.executable, str(PROJECT/'send_message.py'), *args],
                          cwd=PROJECT, env=env, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=timeout)
    if proc.returncode:
        lines = (proc.stderr or proc.stdout).strip().splitlines()
        raise RuntimeError(lines[-1] if lines else '微信脚本执行失败')
    return json.loads(proc.stdout.strip().splitlines()[-1])


class Panel:
    def __init__(self, data=None):
        self.data = Path(data or ROOT/'data')
        self.store = Store(self.data/'messages.sqlite3')
        self.token = secrets.token_urlsafe(32)
        self.enabled = False
        self.stop = threading.Event()

    def worker(self):
        while not self.stop.wait(.5):
            try:
                item = self.store.claim(self.enabled)
                if item:
                    self.execute(item)
            except Exception as exc:
                print(f'[worker] {exc}', flush=True)

    def execute(self, item):
        path = self.data / (item['id']+'.txt')
        sending = item['operation'] == 'send'
        try:
            path.write_text(item['text'], encoding='utf-8')
            args = ['--username', item['username'], '--text-file', str(path)]
            if sending:
                args += ['--send', '--expected-name', item['name']]
            result = invoke(args)
            if sending:
                if not (result.get('sent') is True and result.get('verified') is True):
                    raise RuntimeError('未收到明确的发送读回结果，请检查微信')
                self.store.finish(item['id'], 'sent', result['detail'])
            else:
                if result.get('previewed') is not True:
                    raise RuntimeError('预览未通过')
                self.store.finish(item['id'], 'ready', '已核对唯一会话与空输入框；发送时会再次检查', result['name'])
        except Exception as exc:
            self.store.finish(item['id'], 'needs_review' if sending else 'draft', str(exc))
        finally:
            path.unlink(missing_ok=True)


def handler(panel, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def output(self, value, status=200, mime='application/json; charset=utf-8'):
            raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            for key, val in {'Content-Type':mime, 'Content-Length':str(len(raw)), 'Cache-Control':'no-store',
                             'X-Content-Type-Options':'nosniff', 'Referrer-Policy':'no-referrer',
                             'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"}.items():
                self.send_header(key,val)
            self.end_headers()
            self.wfile.write(raw)

        def allowed(self, token=False):
            if self.headers.get('Host') not in (f'127.0.0.1:{port}', f'localhost:{port}'):
                self.output({'error':'仅允许本机访问'},403)
                return False
            origin = self.headers.get('Origin')
            if origin and origin not in (f'http://127.0.0.1:{port}',f'http://localhost:{port}'):
                self.output({'error':'请求来源不符'},403)
                return False
            if token and self.headers.get('X-Panel-Token') != panel.token:
                self.output({'error':'请刷新工作台'},403)
                return False
            return True

        def do_GET(self):
            path = urlsplit(self.path).path
            if not self.allowed(path.startswith('/api/')):
                return
            if path == '/api/state':
                self.output(dict(messages=panel.store.all(), scheduler_enabled=panel.enabled))
            elif path in ('/','/app.css','/app.js'):
                filename, mime = {'/':('index.html','text/html'),'/app.css':('app.css','text/css'),'/app.js':('app.js','text/javascript')}[path]
                raw = (ROOT/'static'/filename).read_text(encoding='utf-8').replace('__PANEL_TOKEN__',panel.token)
                self.output(raw.encode(),mime=mime+'; charset=utf-8')
            else:
                self.output({'error':'页面不存在'},404)

        def do_POST(self):
            if not self.allowed(True):
                return
            try:
                size = int(self.headers.get('Content-Length','0'))
                if not 0 < size <= 100000:
                    raise ValueError('请求为空或过大')
                data = json.loads(self.rfile.read(size))
                if not isinstance(data,dict):
                    raise ValueError('请求必须为对象')
                path = urlsplit(self.path).path
                if path == '/api/save':
                    result = panel.store.save(data)
                elif path == '/api/action':
                    if data.get('action') in ('send','schedule') and not isinstance(data.get('expected_updated'), (int,float)):
                        raise ValueError('缺少消息版本，请刷新后重新确认')
                    result = panel.store.action(data.get('id'), data.get('action'), data.get('expected_updated'))
                elif path == '/api/scheduler':
                    if not isinstance(data.get('enabled'),bool):
                        raise ValueError('开关值无效')
                    panel.enabled = data['enabled']
                    result = dict(enabled=panel.enabled)
                elif path == '/api/contacts':
                    keyword = data.get('keyword')
                    if not isinstance(keyword,str) or not 1 <= len(keyword.strip()) <= 100:
                        raise ValueError('请输入 1–100 字的关键词')
                    result = invoke(['--search', keyword],timeout=90)
                else:
                    self.output({'error':'接口不存在'},404)
                    return
                self.output(result)
            except (ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
                self.output({'error':str(exc)},400)
            except Exception as exc:
                print(f'[http] {exc}',flush=True)
                self.output({'error':'服务器处理失败，请查看日志'},500)
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=17866)
    parser.add_argument('--open',action='store_true',help='启动后打开浏览器；已运行则打开现有工作台')
    args = parser.parse_args()
    # 先绑定端口，再恢复任务，避免重复启动修改正在执行的任务状态。
    url = f'http://127.0.0.1:{args.port}/'
    try:
        server = ThreadingHTTPServer(('127.0.0.1',args.port),BaseHTTPRequestHandler)
    except OSError:
        if args.open:
            import urllib.request
            import webbrowser
            with urllib.request.urlopen(url,timeout=3) as response:
                if '<title>消息工作台</title>' in response.read().decode('utf-8'):
                    webbrowser.open(url)
                    return
        raise
    panel = Panel()
    server.RequestHandlerClass = handler(panel,args.port)
    thread = threading.Thread(target=panel.worker,daemon=True)
    thread.start()
    if args.open:
        import webbrowser
        webbrowser.open(url)
    print(f'消息工作台：http://127.0.0.1:{args.port}/',flush=True)
    try:
        server.serve_forever()
    finally:
        panel.stop.set()
        server.server_close()


if __name__ == '__main__':
    main()
