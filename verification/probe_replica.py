"""仅测试指定项目的无障碍热激活，不调用聊天/数据库/发布接口。"""
import json
from pathlib import Path
from wechatauto.uia_driver import WeChatUIA

out = Path(__file__).parent
driver = WeChatUIA(timeout=5, search_timeout=1)
handles = driver._wechat_hwnds()
if len(handles) != 1:
    raise RuntimeError(f'Expected one Weixin main window, found {len(handles)}')
hwnd = handles[0]
root = driver._anchor(hwnd)
before = {'class': root.ClassName, 'children': [c.ClassName for c in root.GetChildren()]}
print('BEFORE', json.dumps(before), flush=True)
ok = driver._hot_activate_accessibility(hwnd, verify=True, max_candidates=1)
root = driver._anchor(hwnd)
rows = []
def walk(node, depth=0):
    if len(rows) >= 1500 or depth > 24:
        return
    rows.append({'depth': depth, 'class': node.ClassName, 'type': node.ControlTypeName,
                 'id': node.AutomationId})
    for child in node.GetChildren():
        walk(child, depth + 1)
walk(root)
result = {'before': before, 'activated': ok, 'after_class': root.ClassName,
          'node_count': len(rows), 'nodes': rows}
(out / 'replica-probe.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print('RESULT', json.dumps({k:v for k,v in result.items() if k != 'nodes'}), flush=True)
