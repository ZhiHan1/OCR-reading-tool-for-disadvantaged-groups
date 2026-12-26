"""反向验证：设置页窗格缓存与 setText 作用域（KB-PERF-034）。"""
import pathlib
import subprocess
import sys

SET = pathlib.Path('qt_web/web/js/pages/settings.js')

CASES = [
    ('① 去掉窗格缓存（每次都新建）',
     '        let pane = paneCache.get(tabKey);\n'
     '        if (!pane) {\n'
     '          pane = makePane(tabKey);\n'
     '          paneCache.set(tabKey, pane);\n'
     '        }',
     '        let pane = makePane(tabKey);'),

    ('② showTab 绕过缓存直接 makePane',
     '          const pane = getPane(key);',
     '          const pane = makePane(key);'),

    ('③ 复用时不重置模糊/透明度',
     '          pane.style.filter = "";\n'
     '          pane.style.opacity = "";',
     '          /* 未重置 */'),

    ('④ onfinish 改回 innerHTML 清空（缓存节点变孤儿）',
     '          Array.prototype.slice.call(track.children).forEach(function (c) {\n'
     '            if (c !== target && c.parentNode === track) track.removeChild(c);\n'
     '          });',
     '          track.innerHTML = "";\n'
     '          if (target) track.appendChild(target);'),

    ('⑤ 个人词库改回裸 setText（还原 ReferenceError）',
     'setTextIn(root, "#hw-count",',
     'setText("#hw-count",'),

    ('⑥ 本地 setText 不再委托（自己再实现一份）',
     '      setTextIn(root, sel, text);',
     '      const el = A.qs(sel, root); if (el) el.textContent = text;'),

    ('⑦ 动画时长公式被改（会闪帧）',
     '        const duration = 260 + dist * 70;',
     '        const duration = 200 + dist * 50;'),

    ('⑧ 起始偏移用 0 而不是 fromIdx（向左切闪目标页）',
     '        const from = "translateX(-" + fromIdx + "00%)";',
     '        const from = "translateX(0%)";'),
]

TEST = 'tests.test_settings_pane_cache'


def run():
    out = subprocess.run([sys.executable, '-m', 'unittest', TEST, '-q'],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode


def main():
    original = SET.read_bytes()
    ok = True
    try:
        for label, old, new in CASES:
            text = original.decode('utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到')
                ok = False
                continue
            SET.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code = run()
            verdict = 'PASS（测试如预期失败）' if code != 0 else 'FAIL（回退后仍通过 = 守门无效）'
            if code == 0:
                ok = False
            print(f'{label}: {verdict}')
            SET.write_bytes(original)
    finally:
        SET.write_bytes(original)
        print('源文件已还原。')
    code = run()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())