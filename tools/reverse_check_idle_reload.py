"""反向验证：worker 配置热重载优化（KB-PERF-032）。"""
import pathlib
import subprocess
import sys

VW = pathlib.Path('qt_web/voice_worker.py')

CASES = [
    ('① 主循环改回两次独立 reload',
     '                    updated, unload_updated = _reload_idle_settings(\n'
     '                        fallback_exit=idle_exit, fallback_release=idle_release)',
     '                    updated = _idle_exit_seconds(reload=True, fallback=idle_exit)\n'
     '                    unload_updated = _idle_release_seconds(reload=True, fallback=idle_release)'),

    ('② 去掉 mtime 短路',
     '        mtime = _config_mtime()\n'
     '        if mtime is not None and _IDLE_MTIME == mtime:\n'
     '            cfg = get_config()          # 内存里的已是最新，无需读盘\n'
     '        else:\n'
     '            cfg = reload_config()\n'
     '            _IDLE_MTIME = mtime',
     '        cfg = reload_config()'),

    ('③ 改坏主循环 sleep 粒度',
     '        time.sleep(0.01)',
     '        time.sleep(0.05)'),

    ('④ 失败时不返回 fallback（改为抛出）',
     '    except Exception:\n'
     '        return fallback_exit, fallback_release',
     '    except ValueError:\n'
     '        return fallback_exit, fallback_release'),
]

TEST = 'tests.test_idle_reload'


def run():
    out = subprocess.run([sys.executable, '-m', 'unittest', TEST, '-q'],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode


def main():
    original = VW.read_bytes()
    ok = True
    try:
        for label, old, new in CASES:
            text = original.decode('utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到')
                ok = False
                continue
            VW.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code = run()
            verdict = 'PASS（测试如预期失败）' if code != 0 else 'FAIL（回退后仍通过 = 守门无效）'
            if code == 0:
                ok = False
            print(f'{label}: {verdict}')
            VW.write_bytes(original)
    finally:
        VW.write_bytes(original)
        print('源文件已还原。')
    code = run()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())