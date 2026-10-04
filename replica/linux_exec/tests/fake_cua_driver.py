#!/usr/bin/env python3
"""冒充命令行：FAKE_CUA_SCRIPT 指向 {calls: [...]} 剧本，状态只写临时文件。

每项含 tool、response，可选 args（子集断言）、stderr、exit_code、sleep、raw。
调用记录只供虚构测试断言，不用于真实窗口。
"""

import json
import os
from pathlib import Path
import sys
import time


def main():
    script = Path(os.environ['FAKE_CUA_SCRIPT'])
    cursor = script.with_suffix('.cursor')
    log = script.with_suffix('.calls')
    index = int(cursor.read_text()) if cursor.exists() else 0
    calls = json.loads(script.read_text())['calls']
    tool, args = sys.argv[1], json.loads(sys.argv[2])
    with log.open('a') as output:
        output.write(json.dumps({'tool': tool, 'args': args}) + '\n')
    if index >= len(calls):
        print(json.dumps({'isError': True, 'error': 'script exhausted'}))
        return 1
    call = calls[index]
    cursor.write_text(str(index + 1))
    if tool != call['tool'] or any(args.get(k) != v for k, v in call.get('args', {}).items()):
        print(json.dumps({'isError': True, 'error': 'script mismatch'}))
        return 1
    time.sleep(call.get('sleep', 0))
    print(call.get('raw', json.dumps(call.get('response', {}))))
    print(call.get('stderr', ''), file=sys.stderr)
    return call.get('exit_code', 0)


if __name__ == '__main__':
    sys.exit(main())
