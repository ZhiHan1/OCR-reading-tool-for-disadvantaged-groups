"""验证 OCR 线程上限参数在 CPU 模式下真的生效（KB-PERF-026）。

**原 bug**：`core/ocr_engine.py` 里

    # 线程数只对 CPU 有意义：GPU 推理时开多线程反而会和 CUDA 抢调度
    if device_id != "cpu" and self.intra_op_num_threads > 0:   # ← 与注释相反

注释说「只对 CPU 有意义」，条件却排除了 CPU。结果：
- CPU 模式（`defaults.yaml` 的默认、也是唯一需要限线程的场景）**从不设置**
  `intra_op_num_threads` → rapidocr 走默认 `-1` = 开满所有核心；
- GPU 模式反而被设置了。

**键名已核实**（rapidocr 2.x `inference_engine/onnxruntime/main.py`）：
    sess_opt = self._init_sess_opts(cfg.engine_cfg)
    intra_op_num_threads = cfg.get("intra_op_num_threads", -1)
而 `cfg.engine_cfg = cfg.EngineConfig[cfg.Det.engine_type.value]`，
所以 `EngineConfig.onnxruntime.intra_op_num_threads` 是正确路径。

本脚本直接检查 `_build_params()` 的输出，不依赖推理是否真的跑起来。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

KEY_INTRA = 'EngineConfig.onnxruntime.intra_op_num_threads'
KEY_INTER = 'EngineConfig.onnxruntime.inter_op_num_threads'


def probe(device: str, threads: int) -> dict:
    """把设备与线程数写进配置，构建参数，返回是否含线程键。"""
    from core.config_manager import get_config
    from core.ocr_engine import OCREngine

    cfg = get_config()
    old_device = cfg.get('ocr', 'device', default='cpu')
    old_threads = cfg.get('ocr', 'intra_op_num_threads', default=None)
    try:
        cfg.set('ocr', 'device', value=device)
        cfg.set('ocr', 'intra_op_num_threads', value=threads)
        engine = OCREngine()
        params = engine._build_params()
        return {
            'device': device,
            'threads': threads,
            'intra': params.get(KEY_INTRA),
            'inter': params.get(KEY_INTER),
            'has_intra': KEY_INTRA in params,
            'use_cuda': params.get('EngineConfig.onnxruntime.use_cuda'),
        }
    finally:
        cfg.set('ocr', 'device', value=old_device)
        if old_threads is not None:
            cfg.set('ocr', 'intra_op_num_threads', value=old_threads)


def main() -> int:
    print('=' * 76)
    print('OCR 线程上限参数归属验证')
    print('=' * 76)
    print(f'{"设备":<10} {"配置线程":>8} {"含 intra 键":>12} {"值":>6} {"use_cuda":>10}')
    print('-' * 76)

    rows = []
    for device, threads in [('cpu', 4), ('cpu', 0), ('cuda:0', 4)]:
        try:
            r = probe(device, threads)
        except Exception as exc:  # noqa: BLE001
            print(f'{device:<10} 失败: {type(exc).__name__}: {str(exc)[:40]}')
            continue
        rows.append(r)
        print(f'{r["device"]:<10} {r["threads"]:>8} {str(r["has_intra"]):>12} '
              f'{str(r["intra"]):>6} {str(r["use_cuda"]):>10}')

    print()
    print('=' * 76)
    print('判定')
    print('=' * 76)
    ok = True
    cpu = next((r for r in rows if r['device'] == 'cpu' and r['threads'] == 4), None)
    cpu0 = next((r for r in rows if r['device'] == 'cpu' and r['threads'] == 0), None)
    gpu = next((r for r in rows if r['device'].startswith('cuda')), None)

    if cpu is None:
        print('  ✗ 无法测 CPU 模式')
        ok = False
    elif not cpu['has_intra'] or cpu['intra'] != 4:
        print(f'  ✗ CPU 模式未设置 intra_op_num_threads（实测 {cpu["intra"]}）'
              f'——修复未生效')
        ok = False
    else:
        print(f'  ✓ CPU 模式已设置 intra_op_num_threads = {cpu["intra"]}')

    if cpu0 is not None:
        if cpu0['has_intra']:
            print('  ✗ threads=0 时不应设置（0 表示用默认）')
            ok = False
        else:
            print('  ✓ threads=0 时不设置，保留 rapidocr 默认')

    if gpu is not None and gpu['has_intra']:
        print('  ✗ GPU 模式不该设置 CPU 线程数（会和 CUDA 抢调度）')
        ok = False
    elif gpu is not None:
        print('  ✓ GPU 模式不设置 CPU 线程数')

    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
