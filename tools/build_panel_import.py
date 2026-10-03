"""将发布台正文快照转成当前机器可导入的未排期草稿。"""
import argparse
import json
from pathlib import Path

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--include-posted', action='store_true', help='包含已发表历史记录，仅供审查，勿重发')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    payload = json.loads((root / 'migration/panel-drafts.snapshot.json').read_text(encoding='utf-8'))
    posts = []
    for saved in payload['posts']:
        if saved['original_status'] == 'posted' and not args.include_posted:
            continue
        media = []
        for item in saved['media']:
            path = (root / item).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError(f'素材路径无效：{item}')
            media.append(str(path))
        marker = '[已发表历史·勿重发] ' if saved['original_status'] == 'posted' else '[迁移审查·未排期] '
        posts.append({'title': marker + saved['title'], 'text': saved['text'], 'media': media,
                      'scheduled_at': '', 'visibility': saved['visibility'], 'targets': saved['targets']})
    if not posts:
        raise ValueError('没有待迁移草稿')
    output = args.output or root / 'migration/generated/panel-drafts.import.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({'version': 1, 'posts': posts}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'已生成 {len(posts)} 条未排期草稿：{output}')

if __name__ == '__main__':
    main()
