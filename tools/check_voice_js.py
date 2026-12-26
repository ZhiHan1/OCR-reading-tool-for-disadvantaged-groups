"""前端改动静态自检：引擎选择器的每个符号都必须先定义后使用。

不跑浏览器也能抓到的错误：变量漏定义、模板字符串拼接错位、
`model-row` 开标签缺失（这类错误只在渲染时抛 ReferenceError，
QWebEngine 里表现为整页空白，很难定位）。
"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

SRC = Path('qt_web/web/js/pages/voice.js')
s = SRC.read_text(encoding='utf-8')

CHECKS = [
    ('ENGINE_OPTIONS 定义', 'const ENGINE_OPTIONS ='),
    ('engineCaption 定义', 'function engineCaption'),
    ('engine 变量赋值', "const engine = a.backend_engine === 'sensevoice'"),
    ('引擎下拉使用 ENGINE_OPTIONS', 'optionList(ENGINE_OPTIONS, engine)'),
    ('引擎说明使用 engineCaption', 'engineCaption(engine)'),
    ('引擎 select id', 'id="asr-engine"'),
    ('change 处理器绑定', '#asr-engine'),
    ('保存 backend_engine', 'key: "backend_engine"'),
    ('回滚时恢复后端值', "A.state.asr.backend_engine || 'funasr'"),
]

ok = True
for label, needle in CHECKS:
    found = needle in s
    ok = ok and found
    print(f'{"OK  " if found else "MISS"} {label}')

# model-row 开标签数应等于 </div> 关闭 model-row 的次数：
# 每个 model-row 的模式是 <div class="model-row"> ... </div>'
opens = len(re.findall(r'<div class="model-row">', s))
# 统计以 </div> + 换行 + 下一个块结束的模式不做精确推断，
# 改为检查「model-row 开标签」后面在同一模板串里至少有一个 </div>'
row_blocks = re.findall(r'<div class="model-row">(.*?)\' \+', s, re.S)
print(f'\nmodel-row 开标签: {opens} 个')
for i, blk in enumerate(row_blocks, 1):
    if '</div>' in blk:
        continue
    # 关闭标签可能落在下一个片段，只提示
    print(f'  [!] 第 {i} 个 model-row 片段内未见 </div>')

# 关键：不能出现「model-label 直接跟 select 却没有 model-row 开标签」的残缺结构
broken = re.search(r'</div>\'\s*\+\s*\n\s*\'<select class="select" id="asr-engine"', s)
print('残缺结构（select 直接跟在 div 后）:', '发现！' if broken else '无')
if broken:
    ok = False

print('\n结论:', 'PASS' if ok else 'FAIL')
sys.exit(0 if ok else 1)
