"""实测 OCR 在 CPU 与 CUDA 下的速度差（KB-PERF-020）。

**用户问**：OCR 识别有必要使用 GPU 吗？如果没有必要，CUDA 运行库可以移除。

本项目 `config.yaml` 当前是 `ocr.device: cuda:0`，而 CUDA 运行库在打包产物里
占 **1844 MB**（gpu_runtime/）。要判断值不值得留，必须实测：
- GPU 比 CPU 快多少？
- 这个提速对用户的真实场景（框选一行文字）有没有感知？

方法：用真实 OCR 引擎分别以 cpu / cuda:0 跑同一批图片，比较耗时。
"""
from __future__ import annotations

import io
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def make_test_images():
    """造几张有文字的测试图（用 PIL 画，不依赖外部素材）。"""
    from PIL import Image, ImageDraw

    out = []
    base = ROOT / '.cache' / 'ocr_bench'
    base.mkdir(parents=True, exist_ok=True)

    cases = [
        ('line', (600, 60), '框选屏幕上的任意区域然后朗读出来'),
        ('para', (900, 300),
         '面向阅读障碍与低视力用户的桌面辅助工具\n'
         '框选屏幕任意区域后自动识别并朗读\n'
         '支持本地离线语音识别与翻译'),
        ('grid', (1200, 500),
         '裸铜线 裸铜丝 漆包线 绕包线 电磁线\n'
         '镀锡铜线 镀锡铜丝 镀镍铜丝 铜包铝 铜包钢\n'
         '软铜线 硬铜线 无氧铜杆 低氧铜杆 光亮铜杆\n'
         '连铸连轧 上引连铸 铜基合金 高铜合金 铬锆铜'),
    ]
    for name, size, text in cases:
        img = Image.new('RGB', size, 'white')
        d = ImageDraw.Draw(img)
        d.multiline_text((20, 20), text, fill='black', spacing=8)
        p = base / f'{name}.png'
        img.save(p)
        out.append((name, p))
    return out


def bench(device: str, images) -> dict:
    """在指定设备上跑 OCR，返回每张图的中位耗时。"""
    from PIL import Image

    from core.config_manager import get_config
    from core.ocr_engine import OCREngine

    cfg = get_config()
    old = cfg.get('ocr', 'device', default='cpu')
    cfg.set('ocr', 'device', value=device)
    try:
        # OCREngine() 无参构造，内部用全局 get_config()
        engine = OCREngine()
        engine.reload_device(device)
        pil = {name: Image.open(p).convert('RGB') for name, p in images}

        # 预热：第一次会加载模型/初始化 CUDA，不计入
        t0 = time.perf_counter()
        engine.recognize(pil[images[0][0]])
        warm_s = time.perf_counter() - t0

        rows = []
        for name, _ in images:
            times = []
            text = ''
            for _ in range(5):
                t0 = time.perf_counter()
                res = engine.recognize(pil[name])
                times.append((time.perf_counter() - t0) * 1000)
                if res:
                    text = res
            rows.append({'name': name, 'ms': statistics.median(times),
                         'text': text})
        return {'device': device, 'warm_s': warm_s, 'rows': rows}
    finally:
        cfg.set('ocr', 'device', value=old)


def _ocr_once(engine, path: Path) -> str:
    """兼容保留：直接按路径识别（当前未使用）。"""
    return ''


def main() -> int:
    print('准备测试图…')
    images = make_test_images()
    for name, p in images:
        print(f'  {name}: {p.name}')

    print()
    print('检查设备可用性…')
    from core import device_manager
    print(' ', device_manager.diagnostic_text()[:200].replace('\n', ' '))

    results = []
    for dev in ('cpu', 'cuda:0'):
        print(f'\n在 {dev} 上跑 OCR…', flush=True)
        try:
            results.append(bench(dev, images))
        except Exception as e:  # noqa: BLE001
            print(f'  {dev} 失败: {type(e).__name__}: {e}')
            results.append({'device': dev, 'error': str(e)[:200]})

    print()
    print('=' * 78)
    print('OCR 耗时对比（中位数，5 次）')
    print('=' * 78)
    by_dev = {r['device']: r for r in results}
    names = [n for n, _ in images]
    print(f'{"图片":<10} {"CPU":>12} {"CUDA":>12} {"加速比":>10}')
    print('-' * 78)
    for n in names:
        cpu = next((row['ms'] for row in by_dev.get('cpu', {}).get('rows', [])
                    if row['name'] == n), None)
        gpu = next((row['ms'] for row in by_dev.get('cuda:0', {}).get('rows', [])
                    if row['name'] == n), None)
        if cpu and gpu:
            print(f'{n:<10} {cpu:>9.0f} ms {gpu:>9.0f} ms {cpu / gpu:>9.2f}x')
        else:
            print(f'{n:<10} {cpu if cpu else "—":>12} {gpu if gpu else "—":>12}')

    print()
    print('文本一致性检查：')
    for n in names:
        a = next((row['text'] for row in by_dev.get('cpu', {}).get('rows', [])
                  if row['name'] == n), '')
        b = next((row['text'] for row in by_dev.get('cuda:0', {}).get('rows', [])
                  if row['name'] == n), '')
        same = '一致' if a == b else '**不同**'
        print(f'  {n:<10} {same}')
        if a != b:
            print(f'    CPU : {a[:70]!r}')
            print(f'    CUDA: {b[:70]!r}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
