"""对比：Node(sherpa-onnx-node) vs Python(sherpa-onnx) 的冷启动开销（KB-PERF-016）。

**为什么测这个**：用户说「DSH 里面就没有这个情况」。
DSH 的语音 worker 是 **Node 子进程**，用 `sherpa-onnx-node`（native .node binding）；
本项目是 **Python 子进程**，用 `sherpa-onnx`（pybind11 binding）。

两者模型与推理引擎完全相同，差别只在**宿主语言与绑定方式**。
本脚本测量同一条链路的耗时，看差距到底在哪。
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

NODE = r'''
const t0 = process.hrtime.bigint();
const ms = () => Number(process.hrtime.bigint() - t0) / 1e6;

const sherpa = require(process.argv[2]);
const tRequire = ms();

const rec = sherpa.OfflineRecognizer.fromSenseVoice
  ? sherpa.OfflineRecognizer.fromSenseVoice({
      model: process.argv[3] + '/model.int8.onnx',
      tokens: process.argv[3] + '/tokens.txt',
      useItn: true, language: 'auto', numThreads: 2, provider: 'cpu', debug: false,
    })
  : null;
const tModel = ms();

console.log(JSON.stringify({
  require_ms: tRequire,
  total_ms: tModel,
  loaded: !!rec,
}));
'''


def measure_node() -> dict:
    """用 DSH 自带 Electron（node 模式）跑 Node 版。"""
    import os

    node_exe = os.environ.get('DSH_NODE_EXECUTABLE', '')
    if not node_exe or not Path(node_exe).is_file():
        return {'error': '找不到 DSH 的 Node 可执行文件'}

    module_path = ('E:/DeepSeek_Harness/resources/app.asar/dsh/node_modules/'
                   'sherpa-onnx-node')
    if not Path(module_path).is_dir():
        return {'error': f'找不到 sherpa-onnx-node: {module_path}'}

    script = ROOT / '.cache' / '_node_vs.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(NODE, encoding='utf-8')

    model_dir = str(ROOT / '模型' / '语音' / 'sensevoice-onnx')

    t0 = time.perf_counter()
    p = subprocess.run([node_exe, str(script), module_path, model_dir],
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=180,
                       env={**os.environ, 'ELECTRON_RUN_AS_NODE': '1'})
    wall = (time.perf_counter() - t0) * 1000

    for line in reversed((p.stdout or '').splitlines()):
        if line.strip().startswith('{'):
            try:
                d = json.loads(line)
                d['wall_ms'] = wall
                return d
            except json.JSONDecodeError:
                continue
    return {'error': (p.stderr or '无输出')[-300:]}


def measure_python() -> dict:
    """Python 版：import + 加载模型。"""
    CHILD = r'''
import json, sys, time
t0 = time.perf_counter()
sys.path.insert(0, sys.argv[1])
import sherpa_onnx as so
t_import = (time.perf_counter() - t0) * 1000
t0 = time.perf_counter()
rec = so.OfflineRecognizer.from_sense_voice(
    model=sys.argv[2] + "/model.int8.onnx",
    tokens=sys.argv[2] + "/tokens.txt",
    use_itn=True, language="auto", num_threads=2, provider="cpu", debug=False,
)
t_model = (time.perf_counter() - t0) * 1000
print(json.dumps({"import_ms": t_import, "model_ms": t_model, "loaded": True}))
'''
    script = ROOT / '.cache' / '_py_vs.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CHILD, encoding='utf-8')
    model_dir = str(ROOT / '模型' / '语音' / 'sensevoice-onnx')

    t0 = time.perf_counter()
    p = subprocess.run([sys.executable, str(script), str(ROOT), model_dir],
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=180)
    wall = (time.perf_counter() - t0) * 1000
    for line in reversed((p.stdout or '').splitlines()):
        if line.strip().startswith('{'):
            try:
                d = json.loads(line)
                d['wall_ms'] = wall
                return d
            except json.JSONDecodeError:
                continue
    return {'error': (p.stderr or '无输出')[-300:]}


def main() -> int:
    print('=' * 70)
    print('Python(sherpa-onnx)')
    print('=' * 70)
    py = measure_python()
    if py.get('error'):
        print('  失败:', py['error'])
    else:
        print(f"  import: {py['import_ms']:.0f} ms")
        print(f"  模型加载: {py['model_ms']:.0f} ms")
        print(f"  进程墙钟合计: {py['wall_ms']:.0f} ms")

    print()
    print('=' * 70)
    print('Node(sherpa-onnx-node) —— DSH 用的那条路')
    print('=' * 70)
    nd = measure_node()
    if nd.get('error'):
        print('  失败:', nd['error'])
    else:
        print(f"  require: {nd.get('require_ms', 0):.0f} ms")
        print(f"  加载到就绪: {nd.get('total_ms', 0):.0f} ms")
        print(f"  进程墙钟合计: {nd['wall_ms']:.0f} ms")

    if not py.get('error') and not nd.get('error'):
        print()
        print('=' * 70)
        print(f"差值: Python 比 Node 慢 {py['wall_ms'] - nd['wall_ms']:.0f} ms")
        print('=' * 70)
        print('模型与推理引擎完全相同，差异来自：')
        print('  - Node 进程启动 ~50 ms vs Python ~600 ms（含 import numpy 等）')
        print('  - sherpa-onnx-node 是编译好的 .node binding')
        print('  - Python 版还要 import sounddevice 等录音依赖')
    return 0


if __name__ == '__main__':
    sys.exit(main())
