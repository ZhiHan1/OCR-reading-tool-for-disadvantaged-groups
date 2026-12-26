"""渲染 voice 页面的设置区 HTML，检查标签是否配对。

比正则扫描可靠：直接调用页面模块的 render 逻辑，
用真实的 A.state 走一遍模板拼接，再看输出 HTML 的 div 是否平衡。
"""
import io
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# 最小化前端环境：voice.js 是 IIFE，依赖全局 A（应用命名空间）。
STUB = r"""
globalThis.window = globalThis;
const captured = [];
globalThis.__captured = captured;
const A = {
  state: { asr: {
    models: [{ id: 'paraformer_large', name: 'Paraformer-Large', available: true, path: '/models/pf' }],
    local_model: 'paraformer_large', input_mode: 'auto', idle_exit_seconds: 0,
    backend_engine: 'sensevoice', device_name: '', devices: [],
    model_status: '已加载：测试', copy_to_clipboard: false, auto_input: true, floating_window: false,
  } },
  esc: (v) => String(v == null ? '' : v),
  qs: () => null, on: () => {}, bridge: { call: () => Promise.resolve({ ok: true }), on: () => {} },
  pages: {},
};
globalThis.APP = A;
A.components = {
  card: (t, c, body) => body,
  btn: (label, opt) => '<button id="' + (opt && opt.id || '') + '">' + label + '</button>',
  info: (text, label, opt) => '<button type="button" class="info-btn"' + (opt && opt.id ? ' id="' + opt.id + '"' : '') + ' data-tip="' + String(text == null ? '' : text).replace(/&/g, '&amp;').replace(/\"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;') + '">ⓘ</button>',
};
"""


def main() -> int:
    from pathlib import Path
    src = Path('qt_web/web/js/pages/voice.js').read_text(encoding='utf-8')

    # 把 render 里依赖的辅助函数一起放进最终代码：直接整体 eval 文件，
    # 然后手工调用 A.pages.voice_input.render。
    code = STUB + '\n' + src + '\n' + r"""
try {
  const page = A.pages.voice_input;
  const html = page.render();
  console.log('__HTML_START__');
  console.log(html);
  console.log('__HTML_END__');
} catch (e) {
  console.log('__RENDER_ERROR__ ' + (e && e.message));
}
"""
    tmp = Path('.cache/_voice_render.js')
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(code, encoding='utf-8')

    import subprocess
    out = subprocess.run(['node', str(tmp)], capture_output=True, text=True,
                         encoding='utf-8', errors='replace')
    text = (out.stdout or '') + (out.stderr or '')
    if '__RENDER_ERROR__' in text:
        print('渲染抛错:', text.split('__RENDER_ERROR__')[1].strip()[:300])
        return 1
    if '__HTML_START__' not in text:
        print('未取得渲染结果（node 是否可用？）')
        print(text[:600])
        return 1
    html = text.split('__HTML_START__')[1].split('__HTML_END__')[0]

    opens = len(re.findall(r'<div\b', html))
    closes = len(re.findall(r'</div>', html))
    print(f'渲染成功，HTML 长度 {len(html)} 字符')
    print(f'<div> 开: {opens}  关: {closes}  差值: {opens - closes}')

    has_engine = 'id="asr-engine"' in html
    # 三档引擎都要出现在下拉里
    has_sv_option = 'SenseVoice（推荐，自带标点）' in html
    has_pf_onnx = 'Paraformer-ONNX（省内存，无标点）' in html
    has_funasr = 'Paraformer-PyTorch（完整标点，占内存）' in html
    selected = bool(re.search(r'<option value="sensevoice"[^>]*selected', html))
    print('含引擎下拉:', has_engine)
    print('含 SenseVoice 选项:', has_sv_option)
    print('含 Paraformer-ONNX 选项:', has_pf_onnx)
    print('含 Paraformer-PyTorch 选项:', has_funasr)
    print('SenseVoice 被选中（state 里是 sensevoice）:', selected)
    caption_ok = 'SenseVoice INT8' in html
    print('引擎说明文案正确:', caption_ok)

    balanced = opens == closes
    ok = (balanced and has_engine and has_sv_option and has_pf_onnx
          and has_funasr and selected and caption_ok)
    print('\n结论:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
