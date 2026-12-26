"""反向验证：bridge 加固与合并重绘（KB-PERF-024）。

回退任一修复后，`tests.test_bridge_scope` 必须失败。
"""
import pathlib
import subprocess
import sys

BR = pathlib.Path('qt_web/web/js/core/bridge.js')
DOM = pathlib.Path('qt_web/web/js/core/dom.js')
RT = pathlib.Path('qt_web/web/js/router.js')
VOICE = pathlib.Path('qt_web/web/js/pages/voice.js')
APP = pathlib.Path('qt_web/web/js/app.js')

CASES = [
    (BR, '① 作用域改回单变量',
     '  const scopeStack = [];',
     '  const scopeStack = [];\n  let activeScope = null;'),

    (BR, '② on() 改回返回 bridge',
     '      registerCleanup(off);\n      return off;',
     '      registerCleanup(off);\n      return bridge;'),

    (BR, '③ emit 改回遍历活数组',
     '      const snapshot = list.slice();\n'
     '      for (let i = 0; i < snapshot.length; i++) {\n'
     '        try {\n'
     '          snapshot[i](payload);',
     '      const snapshot = list;\n'
     '      for (let i = 0; i < snapshot.length; i++) {\n'
     '        try {\n'
     '          snapshot[i](payload);'),

    (DOM, '④ 删掉 A.onScoped',
     '  A.onScoped = function (node, ev, fn, options) {',
     '  A.ON_SCOPED_DISABLED = function (node, ev, fn, options) {'),

    (VOICE, '⑤ 语音页改回裸 A.on（window 监听泄漏）',
     "      A.onScoped(window, 'blur', stopRec);",
     "      A.on(window, 'blur', stopRec);"),

    (APP, '⑥ 首页改回逐条裸 refresh',
     "      if (A.router.current() === \"home\") A.router.requestRefresh();",
     "      if (A.router.current() === \"home\") A.router.refresh();"),
]

TEST = 'tests.test_bridge_scope'


def run():
    out = subprocess.run([sys.executable, '-m', 'unittest', TEST, '-q'],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode


def main():
    backups = {p: p.read_bytes() for p in {c[0] for c in CASES}}
    ok = True
    try:
        for path, label, old, new in CASES:
            text = backups[path].decode('utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到')
                ok = False
                continue
            path.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code = run()
            verdict = 'PASS（测试如预期失败）' if code != 0 else 'FAIL（回退后仍通过 = 守门无效）'
            if code == 0:
                ok = False
            print(f'{label}: {verdict}')
            path.write_bytes(backups[path])
    finally:
        for path, data in backups.items():
            path.write_bytes(data)
        print('源文件已还原。')
    code = run()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
