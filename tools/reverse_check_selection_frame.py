"""反向验证“框选画面复用”修复（KB-SEL-007）。

回退修复后，`tests.test_selection_frame` 必须失败。
重点是「顺序」：把 take_capture 挪到 capture_region 之后，
必须能被测试抓住——否则修了个寂寞，仍然识别到下一帧。
"""
import pathlib
import subprocess
import sys

SVC = pathlib.Path('core/screenshot_service.py')
SEL = pathlib.Path('qt_ui/selector.py')
ADP = pathlib.Path('qt_ui/selector_adapter.py')

CASES = [
    (SVC, '① 恢复「松手后实时截屏」（本 bug 的原状）',
     """        # 1) 优先：框选期间的画面
        selector = self.selector
        take = getattr(selector, 'take_capture', None)
        if callable(take):
            try:
                caught = take()
            except Exception as e:  # noqa: BLE001
                print(f"[截图服务] 取框选画面失败: {e}")
                caught = None
            if caught is not None:
                return region, caught

        # 2) 回退：实时截图（选择器不支持复用时的老行为）
        image = self.capture_region(region)
        return region, image""",
     """        image = self.capture_region(region)
        return region, image"""),

    (SEL, '② 去掉 _finish 里的截图',
     '        self._result_image = self._grab_result_image(self._result)\n',
     ''),

    (SEL, '③ take_capture 不再清空（会串图）',
     '        image = getattr(self, \'_result_image\', None)\n        self._result_image = None\n        return image',
     '        return getattr(self, \'_result_image\', None)'),

    (ADP, '④ 适配器后台线程分支不再带回图像',
     "            take = getattr(selector, 'take_capture', None)\n"
     "            self._image = take() if callable(take) else None",
     "            self._image = None"),

    # 适配器有两条路径（主线程 / 后台线程），必须都覆盖：
    # 只删一条时另一条仍满足「存在 take_capture 赋值」，测试会假阴性。
    (ADP, '⑤ 适配器主线程分支不再带回图像',
     "                take = getattr(selector, 'take_capture', None)\n"
     "                self._last_image = take() if callable(take) else None",
     "                self._last_image = None"),
]

TEST = 'tests.test_selection_frame'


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
