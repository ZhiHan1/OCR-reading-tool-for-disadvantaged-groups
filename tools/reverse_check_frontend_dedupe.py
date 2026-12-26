"""反向验证：前端重复实现收敛（KB-PERF-030）。"""
import pathlib
import subprocess
import sys

APP = pathlib.Path('qt_web/web/js/app.js')
COMP = pathlib.Path('qt_web/web/js/ui/components.js')
TR = pathlib.Path('qt_web/web/js/pages/translate.js')
TTS = pathlib.Path('qt_web/web/js/pages/tts.js')
SET = pathlib.Path('qt_web/web/js/pages/settings.js')

CASES = [
    (APP, '① alert 改回自己拼样式（不委托 showToast）',
     '    showToast(text, { duration: 12000, wrap: true, color: "var(--ink-rose)" });',
     '    const item = document.createElement("div"); item.textContent = text;'),

    (COMP, '② 删掉共享 paintStatus',
     '  function paintStatus(el, text, kind) {',
     '  function PAINT_DISABLED(el, text, kind) {'),

    (COMP, '③ 删掉共享 LANG_CODES',
     '  const LANG_CODES = {',
     '  const LANG_CODES_DISABLED = {'),

    (TR, '④ translate 自带语言表副本回来',
     '  const nameOf = C.langName;',
     '  const CODES = { 自动检测: "auto", 英语: "en" };\n'
     '  function nameOf(code) { return CODES[code] || "自动检测"; }'),

    (TTS, '⑤ tts 恢复内联上色三元',
     '        A.components.paintStatus(status, text, kind);',
     '        status.style.color = kind === "err" ? "var(--ink-rose)" : kind === "ok" ? "var(--ink-green)" : "";'),

    (SET, '⑥ settings 恢复内联 ink-green',
     "          C.paintStatus(slot.el, '✅ ' + (msg.message || '连接成功'), 'ok');",
     "          slot.el.style.color = 'var(--ink-green)';\n"
     "          slot.el.textContent = '✅ ' + (msg.message || '连接成功');"),
]

TEST = 'tests.test_frontend_dedupe'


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