"""探测本机 SAPI 哪个音频格式编号产出 PCM 16kHz 单声道。"""
import io
import struct
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

TMP = Path('.cache/_probe.wav')


def fmt_of(path):
    try:
        with open(path, 'rb') as f:
            head = f.read(64)
    except OSError:
        return None
    idx = head.find(b'fmt ')
    if idx < 0:
        return None
    tag, ch, rate, _b, _a, bits = struct.unpack('<HHIIHH', head[idx + 8: idx + 24])
    return dict(tag=tag, channels=ch, rate=rate, bits=bits)


def main():
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        for type_id in range(0, 80):
            try:
                fmt = win32com.client.Dispatch('SAPI.SpAudioFormat')
                fmt.Type = type_id
                TMP.unlink(missing_ok=True)
                stream = win32com.client.Dispatch('SAPI.SpFileStream')
                stream.Format = fmt
                stream.Open(str(TMP), 3, False)
                voice = win32com.client.Dispatch('SAPI.SpVoice')
                voice.AudioOutputStream = stream
                voice.Speak('测试')
                stream.Close()
                info = fmt_of(TMP)
                if info and info['tag'] == 1 and info['rate'] == 16000 and info['channels'] == 1:
                    print(f'  Type={type_id:2d} -> PCM {info["rate"]}Hz '
                          f'{info["channels"]}ch {info["bits"]}bit  ← 可用')
                elif info:
                    print(f'  Type={type_id:2d} -> tag={info["tag"]} '
                          f'{info["rate"]}Hz {info["channels"]}ch {info["bits"]}bit')
            except Exception:
                continue
    finally:
        pythoncom.CoUninitialize()
        TMP.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
