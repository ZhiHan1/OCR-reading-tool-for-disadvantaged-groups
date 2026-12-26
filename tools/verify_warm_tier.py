"""真机验证暖进程档：闲置释放后内存确实下降、且能重新加载（KB-PERF-017）。

模拟 worker 的完整生命周期：
1. 加载模型 → 记录内存
2. 发 `release` 命令 → 记录内存（应大幅下降）
3. 再次 load → 确认能正常加载并识别
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

WRAPPER = r'''
import sys
root = {root!r}
sys.path.insert(0, root)
import core.config_manager as cm
_o = cm.reload_config
def _p():
    c = _o(); c.set("asr", "backend_engine", value="sensevoice"); return c
cm.reload_config = _p
import qt_web.voice_pipeline as vp
vp.reload_config = _p
from qt_web.voice_worker import main
main()
'''


def main() -> int:
    try:
        import psutil
    except ImportError:
        print('需要 psutil')
        return 1

    wrapper = ROOT / '.cache' / '_warm_verify.py'
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(WRAPPER.format(root=str(ROOT)), encoding='utf-8')

    model = {'id': 'paraformer_large', 'name': 'Paraformer-Large',
             'path': str(ROOT / '模型' / '语音' / 'paraformer-large')}

    p = subprocess.Popen([sys.executable, '-u', str(wrapper)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, cwd=str(ROOT),
                         text=True, encoding='utf-8', errors='replace')
    proc = psutil.Process(p.pid)

    def send(obj):
        p.stdin.write(json.dumps(obj, ensure_ascii=False) + '\n')
        p.stdin.flush()

    def wait_event(want=('model', 'idle', 'released', 'error'), timeout=90):
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            line = p.stdout.readline()
            if not line:
                return None
            line = line.strip()
            if not line.startswith('{'):
                continue
            try:
                m = json.loads(line)
            except json.JSONDecodeError:
                continue
            if m.get('type') in want:
                return m
        return None

    ok = True
    try:
        time.sleep(0.5)
        base = proc.memory_info().rss / 1048576

        t0 = time.perf_counter()
        send({'command': 'load', 'session': 1, 'model': model})
        m = wait_event(('model', 'error'))
        load_s = time.perf_counter() - t0
        if not m or m.get('type') == 'error':
            print('加载失败:', m)
            return 1
        loaded = proc.memory_info().rss / 1048576
        print(f'① 加载后      {loaded:6.0f} MB   ({load_s:.2f} s)')

        t0 = time.perf_counter()
        send({'command': 'release', 'session': 1})
        m = wait_event(('released', 'error'))
        rel_s = time.perf_counter() - t0
        time.sleep(0.3)
        released = proc.memory_info().rss / 1048576
        print(f'② 释放后      {released:6.0f} MB   ({rel_s:.2f} s)')

        freed = loaded - released
        if freed < 150:
            print(f'✗ 只释放 {freed:.0f} MB，暖进程档无效')
            ok = False
        else:
            print(f'   ✓ 释放 {freed:.0f} MB')

        # 再加载，确认可恢复
        t0 = time.perf_counter()
        send({'command': 'load', 'session': 2, 'model': model})
        m = wait_event(('model', 'error'))
        reload_s = time.perf_counter() - t0
        if not m or m.get('type') == 'error':
            print('✗ 释放后无法重新加载:', m)
            ok = False
        else:
            again = proc.memory_info().rss / 1048576
            print(f'③ 重新加载    {again:6.0f} MB   ({reload_s:.2f} s)')
            if reload_s > 3:
                print(f'   注意：重新加载 {reload_s:.2f} s 偏慢')
            else:
                print(f'   ✓ 恢复耗时 {reload_s:.2f} s')
    finally:
        p.kill()
        try:
            p.wait(timeout=5)
        except Exception:
            pass

    print()
    print('结论:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
