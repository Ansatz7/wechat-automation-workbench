"""消息命令入口：默认核对会话并预览，只有 --send 会真实发送。"""
import argparse
import json
from pathlib import Path
from message_panel.driver import run, contacts
from wechat_desktop_lock import desktop_lock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--username', default='filehelper')
    parser.add_argument('--text-file', type=Path)
    parser.add_argument('--text', default='消息工作台测试，请忽略')
    parser.add_argument('--expected-name')
    parser.add_argument('--search')
    parser.add_argument('--send', action='store_true')
    args = parser.parse_args()
    if args.search is not None:
        result = {'contacts': contacts(args.search)}
    else:
        text = args.text_file.read_text(encoding='utf-8') if args.text_file else args.text
        with desktop_lock():
            result = run(args.username, text, args.send, args.expected_name)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
