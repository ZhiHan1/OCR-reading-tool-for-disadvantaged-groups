"""生成中文测试语料并实测准确率（KB-ASR-021）。

**为什么要造语料**：`tests/data` 只有两段合成短句，无法区分模型准确率。
本脚本用 Windows 内置 SAPI 合成一批**贴近本项目实际场景**的句子
（材料牌号、工具操作、日常语句），然后用 CER 客观比较各配置。

⚠️ SAPI 合成语音与真人语音有差距，**CER 只能纵向比较配置差异**，
不能当作产品的绝对准确率。
"""
from __future__ import annotations

import io
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

OUT_DIR = ROOT / '.cache' / 'tts_corpus'

SENTENCES = [
    '今天天气不错，我们出去走走吧。',
    '请把这份文档翻译成英文。',
    '会议定在明天下午三点半。',
    '这个功能需要支持离线模式和在线模式。',
    '第一季度营收同比增长百分之十七点五。',
    '用 TP1 紫铜做样品，注意退火温度。',
    '这批电解铜的价格比上周涨了不少。',
    '打开设置页面，把识别引擎切换一下。',
    '框选屏幕上的任意区域，然后朗读出来。',
    '热词表里要加上昆仑万象和智谱清言。',
    '阴极铜的纯度要求是百分之九十九点九九。',
    '漆包线的绕包工艺需要严格控制张力。',
]


def synth(text: str, path: Path) -> bool:
    """用 SAPI 合成一段中文 WAV。

    ⚠️ 两个实测坑：
    1. `SpAudioFormat.Type = 62` 在本机产出的是 **ADPCM 4-bit / 22050Hz**
       （`wFormatTag=2`），Python 的 `wave` 会报 `unknown format: 2`；
    2. 逐号探测后发现本机**只有 Type=0** 可用（PCM 22050Hz 单声道 16bit），
       16 kHz 格式不可用。

    所以：用 Type=0 合成，再在读取时**重采样到 16 kHz**（`read_wav` 已做）。
    合成语音与真人语音有差距，CER 只用于**配置间纵向比较**。
    """
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        path.unlink(missing_ok=True)
        fmt = win32com.client.Dispatch('SAPI.SpAudioFormat')
        fmt.Type = 0                     # 本机唯一可用的 PCM 格式
        stream = win32com.client.Dispatch('SAPI.SpFileStream')
        stream.Format = fmt
        stream.Open(str(path), 3, False)  # SSFMCreateForWrite
        voice = win32com.client.Dispatch('SAPI.SpVoice')
        voice.AudioOutputStream = stream
        voice.Speak(text)
        stream.Close()
        return path.is_file() and path.stat().st_size > 1000
    except Exception as e:  # noqa: BLE001
        print(f'  ! SAPI 合成失败: {e}')
        return False
    finally:
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def read_wav(path: Path):
    import numpy as np

    with wave.open(str(path), 'rb') as w:
        rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        frames = w.readframes(w.getnframes())
    pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        pcm = pcm.reshape(-1, ch).mean(axis=1)
    if rate != 16000:
        n = int(round(len(pcm) * 16000 / rate))
        pcm = np.interp(np.linspace(0, len(pcm) - 1, n),
                        np.arange(len(pcm)), pcm).astype(np.float32)
    return pcm


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def strip_punct(t: str) -> str:
    return ''.join(c for c in t if c.isalnum() or '\u4e00' <= c <= '\u9fff')


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1) 合成语料
    wavs = []
    for i, sent in enumerate(SENTENCES, 1):
        path = OUT_DIR / f'zh_{i:02d}.wav'
        if not path.exists():
            if not synth(sent, path):
                print('无法合成语料，请确认安装了 pywin32')
                return 1
        wavs.append((sent, path))
    print(f'语料就绪：{len(wavs)} 句，位于 {OUT_DIR}')
    print()

    # 2) 跑多个配置
    from core import asr_sensevoice
    src = asr_sensevoice.resolve_sources(str(ROOT))
    if not src.get('ok'):
        print('SenseVoice 不可用')
        return 1

    configs = [('auto', True), ('zh', True), ('auto', False)]
    summary = []

    for lang, itn in configs:
        rec = asr_sensevoice.SenseVoiceRecognizer(src, language=lang, use_itn=itn)
        rec.load()
        total_err = 0
        total_len = 0
        rows = []
        for ref, path in wavs:
            audio = read_wav(path)
            hyp = rec.transcribe(audio)
            r, h = strip_punct(ref), strip_punct(hyp)
            err = levenshtein(r, h)
            total_err += err
            total_len += len(r)
            rows.append((ref, hyp, err, len(r)))
        cer = total_err / total_len if total_len else 0
        summary.append((lang, itn, cer, total_err, total_len))

        print(f'=== language={lang}  ITN={itn}  CER={cer:.2%} '
              f'（{total_err}/{total_len} 字错）===')
        for ref, hyp, err, ln in rows:
            mark = '✓' if err == 0 else f'✗ {err} 字'
            print(f'  {mark:8s} 参考: {ref}')
            if err:
                print(f'           识别: {hyp}')
        print()
        rec.unload()

    print('=' * 70)
    print('| language | ITN | CER | 字错/总字 |')
    print('| --- | --- | --- | --- |')
    for lang, itn, cer, err, ln in summary:
        print(f'| {lang} | {itn} | {cer:.2%} | {err}/{ln} |')
    print()
    print('注：语料为 SAPI 合成音，仅供配置间纵向比较，不代表真人语音绝对准确率。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
