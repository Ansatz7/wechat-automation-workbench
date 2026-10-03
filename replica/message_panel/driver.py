"""精确选人、空草稿校验、单条文本发送与读回。"""
import time


def validate_text(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 2000:
        raise ValueError('消息需要 1–2000 字，不能全为空白')
    if any(ord(c) < 32 and c not in '\n\r\t' for c in text):
        raise ValueError('消息含不支持的控制字符')
    return text.replace('\r\n', '\n').replace('\r', '\n')


def contacts(keyword):
    if not isinstance(keyword, str) or not keyword.strip():
        raise ValueError('请输入联系人昵称、备注或微信号')
    from wechatauto.db import WeChatDB
    rows = WeChatDB().search_contact(keyword.strip())
    result = {r['username']: r for r in rows}
    if keyword.strip() in ('文件传输助手', 'filehelper'):
        result['filehelper'] = dict(username='filehelper', nick_name='文件传输助手', remark='')
    return list(result.values())


def resolve(db, username):
    if username == 'filehelper':
        return '文件传输助手'
    hits = [r for r in db.search_contact(username) if r['username'] == username]
    if len(hits) != 1:
        raise ValueError('联系人账号已失效，请重新搜索选择')
    name = hits[0]['remark'] or hits[0]['nick_name']
    if not name:
        raise ValueError('联系人没有可搜索的名称')
    duplicates = {r['username'] for r in db.search_contact(name)
                  if name in (r['remark'], r['nick_name'])}
    if duplicates != {username}:
        raise ValueError('联系人名称有重名，请先在微信里设置唯一备注')
    return name


def unique_result(results, name):
    matches = {r['aid']: r for r in results if r['name'] == name
               and r.get('section') not in ('聊天记录', '公众号', '小程序')}
    if len(matches) != 1:
        raise ValueError('微信搜索没有唯一的精确结果；请设置唯一备注后重试')
    return next(iter(matches.values()))


def value(editor):
    pattern = editor.GetValuePattern()
    if pattern is None:
        raise RuntimeError('无法读取输入框内容，已停止')
    return pattern.Value.replace('\r\n', '\n').replace('\r', '\n')


def chat_name(root):
    from post_moments import find
    title = find(root, lambda c: (c.AutomationId or '').split('.')[-1] == 'current_chat_name_label', max_depth=35)
    if title is None:
        raise RuntimeError('无法读取聊天标题，已停止')
    return title.Name


def run(username, text, send=False, expected_name=None):
    text = validate_text(text)
    from wechatauto.db import WeChatDB
    from post_moments import get_window, get_panel, find
    db = WeChatDB()
    name = resolve(db, username)
    if expected_name and name != expected_name:
        raise ValueError('联系人名称已变化，请重新预览')
    driver, _, root = get_window()
    driver._win = root
    if get_panel(root) is not None:
        raise RuntimeError('朋友圈编辑页仍打开，请先处理朋友圈草稿')
    if not driver.back_to_chat_tab():
        raise RuntimeError('无法进入聊天页')
    box = driver._search_box(root)
    if box is None or not driver._set_text(box, name):
        raise RuntimeError('无法在微信搜索联系人')
    time.sleep(0.8)
    chosen = unique_result(driver._collect_results(name), name)
    if not driver._click_ctrl(chosen['cell']):
        raise RuntimeError('无法打开目标会话')
    time.sleep(0.7)
    editor = driver._chat_input()
    if editor is None or chat_name(root) != name:
        raise RuntimeError('当前会话与收件人不一致，已停止')
    if value(editor).strip():
        raise RuntimeError('该会话已有输入草稿，请先自行处理，工作台不会覆盖')
    # 预览只定位并核对会话；正文保留在网页，不写入微信草稿。
    if not send:
        return dict(previewed=True, username=username, name=name, text=text)
    before = max((m['sort_seq'] for m in db.get_messages(username, limit=20)), default=0)
    if not driver._set_text(editor, text):
        raise RuntimeError('无法写入消息正文，未点击发送')
    time.sleep(0.3)
    if chat_name(root) != name or value(editor) != text:
        raise RuntimeError('粘贴后正文或会话校验失败；请检查微信草稿，未点击发送')
    button = find(root, lambda c: c.ControlTypeName == 'ButtonControl' and c.Name == '发送')
    if button is None:
        raise RuntimeError('未找到明确的发送按钮；正文保留在微信草稿')
    # 使用按钮，不依赖用户的 Enter / Ctrl+Enter 设置。
    if not driver._click_ctrl(button):
        raise RuntimeError('发送按钮点击结果不明确，请检查微信')
    for _ in range(10):
        time.sleep(0.8)
        msgs = db.get_messages(username, limit=20)
        if any(m['sender_id'] == 2 and m['sort_seq'] > before and m['content'] == text for m in msgs):
            return dict(sent=True, verified=True, name=name, username=username,
                        detail='已在目标会话的本机数据库读回新消息；不代表对方已读')
    raise RuntimeError('已点击发送，但未读回对应新消息；请核对微信，勿直接重发')
