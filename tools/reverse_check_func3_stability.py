"""反向验证：功能3 实时扫描候选稳定、完整识别与翻译不被打断。

回退任一修复后，`tests.test_func3_scan_stability` 必须失败。
约定：try/finally 还原（KB-GOT-015）。

运行：py -3.14 tools/reverse_check_func3_stability.py
"""
import pathlib
import subprocess
import sys

FUNC3 = pathlib.Path('controllers/func3_controller.py')
SCAN = pathlib.Path('controllers/scan_mode_controller.py')
TRANS = pathlib.Path('controllers/translation_manager.py')
TTS = pathlib.Path('core/tts.py')
MAIN = pathlib.Path('qt_web/main.py')
OCR = pathlib.Path('core/ocr_engine.py')
MANGA = pathlib.Path('controllers/manga_controller.py')
GAME = pathlib.Path('controllers/game_mode_controller.py')

CASES = [
    (FUNC3, '① 功能3 消失时恢复补读未确认候选',
     "        # ---- 情况1：画面里没文字 ----\n"
     "        if not text:\n"
     "            # 未确认候选直接丢弃：它可能是淡入/背景抖动产生的半句。\n"
     "            self._prepare_start()\n"
     "            return",
     "        # ---- 情况1：画面里没文字 ----\n"
     "        if not text:\n"
     "            if self._candidate and not self._candidate_read:\n"
     "                self._speak(self._candidate)\n"
     "            self._prepare_start()\n"
     "            return"),

    (FUNC3, '② 功能3 切换时恢复补读未确认候选',
     "        # ---- 情况3：字幕切换（或差异过大，旧候选不再可信）----\n"
     "        # 旧候选若尚未确认，直接丢弃，不补读。\n"
     "        self._candidate = text",
     "        # ---- 情况3：字幕切换（或差异过大，旧候选不再可信）----\n"
     "        if self._candidate and not self._candidate_read:\n"
     "            self._speak(self._candidate)\n"
     "        self._candidate = text"),

    (FUNC3, '③ 取消候选相似度容忍（恢复逐字相等）',
     "        if text == candidate:\n"
     "            return True\n"
     "        threshold = self.CANDIDATE_SIMILARITY",
     "        return text == candidate\n"
     "        threshold = self.CANDIDATE_SIMILARITY"),

    (FUNC3, '④ 取消候选质量优选（永远保留首帧）',
     "            if not self._candidate_read and self._candidate_quality(text) > self._candidate_quality(self._candidate):\n"
     "                self._candidate = text",
     "            if False and not self._candidate_read and self._candidate_quality(text) > self._candidate_quality(self._candidate):\n"
     "                self._candidate = text"),

    (FUNC3, '⑤ 已读候选取消去重阈值保护（吞掉相似新句）',
     "        threshold = self.CANDIDATE_SIMILARITY\n"
     "        if already_read:\n"
     "            threshold = max(threshold, self.dedup.similarity_threshold)",
     "        threshold = self.CANDIDATE_SIMILARITY"),

    (SCAN, '⑥ 静态画面不再把上次结果喂给确认状态机',
     "                            # 画面没变：不重跑 OCR，但继续把上次结果喂给控制器，\n"
     "                            # 让「连续 stable_frames 帧确认」在静态文字上也能完成。\n"
     "                            if last_text:\n"
     "                                self._on_text(last_text)\n"
     "                            continue",
     "                            continue"),

    (SCAN, '⑦ 空 OCR 结果不再通知控制器',
     "                    text = self.ocr.recognize(image) or \"\"\n"
     "                    last_text = text\n"
     "                    # 空结果也要通知控制器：字幕消失时必须清空候选状态，\n"
     "                    # 否则同一句再次出现会被当成「已朗读」而不再处理。\n"
     "                    self._on_text(text)",
     "                    text = self.ocr.recognize(image)\n"
     "                    last_text = text or \"\"\n"
     "                    if text:\n"
     "                        self._on_text(text)"),

    (TRANS, '⑧ 翻译入队时恢复 stop_current（打断上一句译文）',
     "            # 不在这里调用 tts.stop_current()：请求入队时新译文还没准备好，\n"
     "            # 提前停掉正在朗读的上一句译文会直接把它拦腰截断。是否打断当前\n"
     "            # 朗读由译文真正送达后的播放策略决定（功能3 固定为排队不打断）。",
     "            if self.request_queue.qsize() == 0:\n"
     "                try:\n"
     "                    self.tts.stop_current()\n"
     "                except Exception as e:\n"
     "                    print(f\"[自动翻译] 停止朗读失败: {e}\")\n"
     "            # 不在这里调用 tts.stop_current()：请求入队时新译文还没准备好，\n"
     "            # 提前停掉正在朗读的上一句译文会直接把它拦腰截断。是否打断当前\n"
     "            # 朗读由译文真正送达后的播放策略决定（功能3 固定为排队不打断）。"),

    (TRANS, '⑨ 自动翻译新请求恢复覆盖/丢弃排队中的旧请求',
     "            # 「已有更新请求排队且本句已过期」时丢弃（见 _stale_age()）。\n"
     "            self.request_queue.put({\n"
     "                \"text\": text,\n"
     "                \"source_lang\": source_lang,\n"
     "                \"target_lang\": target_lang,\n"
     "                \"mode\": mode,\n"
     "                \"enqueued_at\": time.monotonic(),\n"
     "            })",
     "            # 「已有更新请求排队且本句已过期」时丢弃（见 _stale_age()）。\n"
     "            retained = []\n"
     "            while True:\n"
     "                try:\n"
     "                    request = self.request_queue.get_nowait()\n"
     "                except queue.Empty:\n"
     "                    break\n"
     "                if request.get(\"mode\") == MANUAL_MODE:\n"
     "                    retained.append(request)\n"
     "            for request in retained:\n"
     "                self.request_queue.put_nowait(request)\n"
     "            self.request_queue.put({\n"
     "                \"text\": text,\n"
     "                \"source_lang\": source_lang,\n"
     "                \"target_lang\": target_lang,\n"
     "                \"mode\": mode,\n"
     "                \"enqueued_at\": time.monotonic(),\n"
     "            })"),

    (TRANS, '⑩ 恢复丢弃正在翻译的旧结果（新请求到达即作废）',
     "        if result:\n"
     "            # 控制台输出译文（KB-GOT-016）：用户要求「有翻译时，",
     "        if result:\n"
     "            if mode != MANUAL_MODE and not self.request_queue.empty():\n"
     "                return\n"
     "            # 控制台输出译文（KB-GOT-016）：用户要求「有翻译时，"),

    (OCR, '⑪ 恢复把背景符号块（_ / ■）拼进正文',
     "            and len(cleaned) >= self.min_text_length\n"
     "            and any(ch.isalnum() for ch in cleaned)",
     "            and len(cleaned) >= self.min_text_length"),

    (MANGA, '⑫ 漫画模式恢复补读未确认候选',
     "        text = (text or \"\").strip()\n"
     "        if not text:\n"
     "            # 画面暂时无字：未确认候选直接丢弃，不补读（中间态不可信）\n"
     "            self._reset_pending()\n"
     "            return",
     "        text = (text or \"\").strip()\n"
     "        if not text:\n"
     "            if self._pending_new:\n"
     "                self._speak_new(self._pending_new, self._pending_full)\n"
     "            self._reset_pending()\n"
     "            return"),

    (GAME, '⑬ 游戏模式恢复补读未确认候选',
     "        if not text:\n"
     "            # 未确认候选直接丢弃（可能是 OCR 抖动/淡出中间态），不补读。\n"
     "            self._candidate = \"\"\n"
     "            self._candidate_count = 0\n"
     "            return",
     "        if not text:\n"
     "            if self._candidate:\n"
     "                self._speak_new(self._candidate)\n"
     "            self._candidate = \"\"\n"
     "            self._candidate_count = 0\n"
     "            return"),

    (TRANS, '⑭ 取消实时字幕的过期丢弃（工作线程照单全收）',
     "            # 实时字幕：已经有更新句子在排队、且本句已过期 → 直接丢，\n"
     "            # 不把算力花在播出时早已离屏的文本上（详见 _stale_age）。\n"
     "            stale_age = self._stale_age(request)\n"
     "            if stale_age is not None:",
     "            # 实时字幕：已经有更新句子在排队、且本句已过期 → 直接丢，\n"
     "            # 不把算力花在播出时早已离屏的文本上（详见 _stale_age）。\n"
     "            stale_age = None\n"
     "            if stale_age is not None:"),

    (TRANS, '⑮ 取消「没有更新请求就不丢」的保护（会截断静态文档）',
     "        if self.request_queue.qsize() <= 0:\n"
     "            return None",
     "        if False:\n"
     "            return None"),

    (TRANS, '⑯ 把漫画/游戏也纳入过期丢弃（会丢正文）',
     "STALE_DROP_MODES = (\"func3\",)",
     "STALE_DROP_MODES = (\"func3\", \"manga\", \"game\")"),

    (TRANS, '⑰ 取消 max_lag=0「全读」开关',
     "        budget = self._max_lag_seconds()\n"
     "        if budget <= 0:\n"
     "            return None",
     "        budget = self._max_lag_seconds()\n"
     "        if budget < 0:\n"
     "            return None"),

    (TRANS, '⑱ reset_auto 恢复「清所有模式」',
     "                if request.get(\"mode\") == mode:\n"
     "                    dropped += 1",
     "                if True:\n"
     "                    dropped += 1"),

    (TTS, '⑲ 取消播放端的过期丢弃（积压实时字幕全念）',
     "                if self._is_stale(item):\n"
     "                    self._skipped_stale += 1",
     "                if False and self._is_stale(item):\n"
     "                    self._skipped_stale += 1"),

    (TTS, '⑳ 取消播放端「后面没有更新句子就不丢」的保护',
     "        if self.queue.size() <= 0:\n"
     "            return False",
     "        if False:\n"
     "            return False"),

    (TTS, '㉑ 把非实时内容（漫画/游戏）也当成实时字幕',
     "                \"realtime\": bool(realtime),",
     "                \"realtime\": True,"),

    (TRANS, '㉒ 把 STALE_DROP_MODES 收回类里（UI 层导入会 ImportError，2026-12-23 事故）',
     "STALE_DROP_MODES = (\"func3\",)",
     "_STALE_DROP_MODES = (\"func3\",)"),

    (MAIN, '㉓ 去掉「单条结果出错不影响其余」的保护',
     "            try:\n"
     "                self._deliver_translation(outcome)\n"
     "            except Exception as e:  # noqa: BLE001\n"
     "                print(f\"[翻译] 推送结果失败（{getattr(outcome, 'mode', '?')}）: {e}\")",
     "            self._deliver_translation(outcome)"),
]

TEST = 'tests.test_func3_scan_stability'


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
