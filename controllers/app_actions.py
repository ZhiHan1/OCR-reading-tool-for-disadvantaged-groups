"""UI 无关动作层：54 个 do_* 动作与状态快照的实现。

从 ``qt_web/api.py`` 搬入（P1 双 UI 解耦）。本模块只依赖标准库、``core.*``、
``controllers.*`` 与无 Qt 的 ``qt_web.modes`` / ``qt_web.hotkeys`` /
``qt_web.one_shot``，不导入任何界面库：所有界面相关操作都经 ``host`` 协议完成。
"""
import copy
import os
import threading
from typing import Optional

import yaml

from core.config_manager import load_defaults, validate_config
from core.model_manager import ModelManager
from controllers.modes import (
    MODE_ATTRS,
    MODE_TO_ATTR,
    MODES,
    ONE_SHOT_MODES,
)
from qt_web.hotkeys import normalize_hotkey
from qt_web.modes import enabled_map, queue_mode_map
from qt_web.one_shot import OneShotGuard
from utils.paths import model_drop_root, models_root

# ModelManager 实例缓存（全局单例，避免重复加载 models_config.json）
_MODEL_MANAGER: Optional["ModelManager"] = None


class AppActions:
    """54 个动作与状态快照的 UI 无关实现。

    host 协议（由 WebApi 或其它 UI 壳实现）::

        host.app                  AppController
        host.config               配置对象
        host.translation_manager  TranslationManager
        host.win                  界面窗口，提供 voice、cursor_input、enabled(mode)、
                                  queue_mode(mode)、set_mode_enabled(mode, on)、
                                  apply_hotkeys()、pause_hotkeys(bool)、
                                  hotkey_conflict(key, value)、show_voice_float()、
                                  hide_voice_float()、_enabled、_queue_mode
        host.push(msg)            推送事件到前端
        host.later(ms, fn)        延后调用（WebApi 调用时查模块全局 _later）
        host.focus_main()         把焦点还给主窗口网页
        host.pick_folder(title, directory) -> str
        host.pick_file(title, filt) -> str
        host.save_text_file(text, default_name, title) -> str
        host.pick_save_path(title, default_path, filt) -> str
        host.write_clipboard(text) -> (bool, str)
        host.refresh_input_devices() -> list
        host.input_devices        最近一次枚举到的输入设备列表
    """

    ACTION_NAMES = (
        "scan_model_folders", "open_model_folder", "state", "set_theme",
        "set_frost", "clear_result", "stop_speak", "trigger_func1",
        "func2_select", "func2_read", "func2_clear", "toggle_scan",
        "reselect_scan", "clear_scan", "translate", "speak",
        "copy_text", "tts_preview", "tts_export", "pick_folder",
        "open_folder", "pick_file", "asr_start", "asr_stop",
        "asr_state", "asr_load_model", "asr_models", "asr_devices",
        "hotwords", "hotwords_add", "hotwords_save", "hotwords_accept",
        "hotwords_dismiss", "hotwords_learn", "hotwords_export",
        "set_config", "set_config_nested", "set_mode_enabled",
        "reset_defaults", "import_config", "export_config",
        "set_hotkey", "reset_hotkeys", "hotkey_capture_start",
        "hotkey_capture_end", "enable_local_model", "disable_local_model",
        "remove_local_model", "add_local_model", "enable_online_model",
        "remove_online_model", "add_online_model", "test_online_model",
        "test_online_config",
    )

    def __init__(self, host, one_shot_guard=None):
        # 只保存 host 与纯内存状态：不要在 __init__ 访问 host.config /
        # host.translation_manager / host.push，最小实例（WebApi.__new__）也要能工作。
        self.host = host
        # 一次性识别（func1/func2）的「进行中」占位守卫（G，KB-PERF-044）。
        # 必须在主线程占位再起线程，否则快速连点会并发跑两帧 OCR（KB-PERF-025）。
        self._one_shot = one_shot_guard or OneShotGuard(ONE_SHOT_MODES)
        self._input_devices = []
        self._online_test_running = False
        self._export_thread = None

    # ---- 模型扫描 ----

    def scan_model_folders(self, p):
        """「重新扫描」按钮的入口。

        必须**同步把结果带回去**：模型发现要求文件稳定两轮才登记
        （`ModelDiscovery.seen`），只扫一轮通常什么都找不到。再加推送是
        按签名去重（`_model_scan_snapshot`），列表没变时前端收不到事件，
        用户点下去就是「没反应」。

        这里连扫两轮（第二轮必然登记），并在返回体里带上最新的模型列表，
        前端拿到响应就地刷新下拉，不依赖推送。
        """
        try:
            self._model_manager().scan()
            self._model_manager().scan()
            state = self._models_state()
            self.host.push({'type': 'model-folders-changed',
                            'asr': self.asr_models({}), 'models': state})
            count = len(state.get('local') or [])
            print(f'[模型扫描] 手动重扫完成，本地模型 {count} 个')
            return {'ok': True, 'models': state, 'count': count}
        except Exception as exc:  # noqa: BLE001
            print(f'[模型扫描] 手动重扫失败: {exc}')
            return {'ok': False, 'error': str(exc)}

    def open_model_folder(self, p):
        kind = str(p.get('kind') or 'voice')
        if kind not in ('voice', 'translation'):
            return {'ok': False, 'error': '未知模型类型'}
        path = model_drop_root(kind)
        path.mkdir(parents=True, exist_ok=True)
        return self.open_folder({'path': str(path)})

    # ---- 状态与主题 ----

    def state(self, p):
        return {"ok": True, "state": self.snapshot()}

    def set_theme(self, p):
        theme = "light" if p.get("theme") == "light" else "dark"
        self.host.config.set("ui", "web_theme", value=theme)
        self.host.config.save()
        self._push_theme()
        return {"ok": True}

    def set_frost(self, p):
        on = bool(p.get("frost"))
        self.host.config.set("ui", "web_frost", value=bool(on))
        self.host.config.save()
        self._push_theme()
        return {"ok": True}

    def _push_theme(self):
        """推送**完整**主题状态。

        前端是增量应用（有哪个字段改哪个），但推完整状态可以避免
        「只推 frost 时前端误把 theme 重置成默认值」这类问题。
        """
        c = self.host.config
        self.host.push({
            "type": "theme",
            "theme": c.get("ui", "web_theme", default="dark"),
            "frost": bool(c.get("ui", "web_frost", default=True)),
        })

    def clear_result(self, p):
        """清空结果区。

        结果文本由各前端自己持有，这里不碰 ``voice.session``——它是录音会话
        编号，不是结果文本。历史实现把它置成 ``None`` 当作「清空」，导致之后
        ``voice.close()`` / ``_discard()`` 做 ``session += 1`` 抛 TypeError。
        后端只做真正该做的事：取消尚未发送的自动输入，避免清空后旧结果继续
        糊进别的窗口（与 ``copy_text`` 的收尾一致）。
        """
        # 真实窗口里 cursor_input 挂在 WebMainWindow / QmlWindowShell（host.win）上；
        # 少数调用方/测试把最小实例挂在 app 上，两处都找。
        ci = getattr(getattr(self.host, "win", None), "cursor_input", None)
        if ci is None:
            ci = getattr(getattr(self.host, "app", None), "cursor_input", None)
        if ci is not None and hasattr(ci, "cancel_pending"):
            try:
                ci.cancel_pending()
            except Exception as e:  # noqa: BLE001
                print(f"[结果] 取消自动输入队列失败: {e}")
        return {"ok": True}

    def stop_speak(self, p):
        self.host.app.tts_service.stop_current()
        return {"ok": True}

    # ---- 首页 OCR 功能 ----
    #
    # ⚠ 一次性识别的「进行中」守卫必须放在**主线程**（KB-PERF-025）。
    # 旧实现把 `is_busy` / `is_reading` 的判断与置位都放在子线程里：
    # 快速点两次会各起一个线程，两个线程都能读到 False →
    # **两帧 OCR 并发跑同一区域**（既浪费又可能重复朗读/翻译）。
    # 现在由动作层在主线程先占位再起线程，把竞态窗口彻底关掉。
    # 仍保留控制器自身的守卫作为第二道防线。

    def _claim_one_shot(self, mode: str):
        """在主线程占位；已占用返回 False。转交守卫（G，KB-PERF-044）。"""
        return self._one_shot.claim(mode)

    def _release_one_shot(self, mode: str):
        self._one_shot.release(mode)

    def _run_one_shot(self, mode: str, action, thread_name: str):
        """起一个受占位保护的线程（执行器可注入，测试可同步跑）。"""
        def runner():
            try:
                action()
            except Exception as exc:  # noqa: BLE001
                print(f'[一次性识别] {mode} 失败: {exc}')
            finally:
                self._release_one_shot(mode)

        self._one_shot.spawn(runner, thread_name)

    def trigger_func1(self, p):
        if not self.host.win.enabled("func1"):
            return {"ok": False, "error": "功能1已禁用"}
        if not self._claim_one_shot('func1'):
            return {"ok": False, "busy": True, "error": "上一次识别还在进行中，请稍候"}
        self.host.app.stop_scan_modes()
        self._run_one_shot(
            'func1',
            lambda: self.host.app.func1.execute(
                interrupt_mode=not self.host.win.queue_mode("func1")),
            "WebFunc1",
        )
        return {"ok": True}

    def func2_select(self, p):
        if not self.host.win.enabled("func2"):
            return {"ok": False, "error": "功能2已禁用"}
        self._scan_controller("func2").select_region()
        # 框选完必须把区域状态推回前端，否则卡片徽章停在「未选区域」、
        # 「清除」按钮一直是灰的（点了没反应）。
        self._push_regions()
        return {"ok": True}

    def func2_read(self, p):
        if not self.host.win.enabled("func2"):
            return {"ok": False, "error": "功能2已禁用"}
        if not self._claim_one_shot('func2'):
            return {"ok": False, "busy": True, "error": "上一次识别还在进行中，请稍候"}
        self._run_one_shot(
            'func2',
            lambda: self._scan_controller("func2").read_region(
                interrupt_mode=not self.host.win.queue_mode("func2")),
            "WebFunc2Read",
        )
        return {"ok": True}

    def func2_clear(self, p):
        self.host.app.tts_service.stop_current()
        self._scan_controller("func2").clear_region()
        self._push_regions()
        return {"ok": True}

    def toggle_scan(self, p):
        mode = p.get("mode", "")
        controller = self._scan_controller(mode)
        if controller is None:
            return {"ok": False, "error": f"未知模式: {mode}"}
        if controller.is_running:
            controller.stop()
            # 停止扫描必须同时清掉该模式还在排队的自动翻译与朗读：
            # 否则停止后还会继续念几十秒前的旧字幕（用户反馈「卡住停不下来」）。
            self.host.translation_manager.reset_auto(mode)
            self.host.app.tts_service.stop_current()
        else:
            self.host.app.stop_scan_modes(except_mode=MODE_TO_ATTR[mode])
            # 被顺带停掉的其它扫描模式同样要清队列，否则它们的旧字幕会在
            # 新模式启动后突然念出来。
            for other_mode in MODE_TO_ATTR:
                if other_mode != mode:
                    self.host.translation_manager.reset_auto(other_mode)
            controller.start()
            # 启动路径里可能先弹框选，用户取消后 start() 什么也没做。
            # 旧实现无论如何都返回 ok:True，用户点了「启动」没反应却以为成功了
            # （KB-PERF-025）。现在按实际状态回答。
            if not controller.is_running:
                self._push_regions()
                self._push_running()
                return {"ok": False, "cancelled": True,
                        "error": "未选择区域，已取消启动"}
        # start() 在没有区域时会先让用户框选，框选结果同样要推回前端
        self._push_regions()
        self._push_running()
        return {"ok": True}

    def reselect_scan(self, p):
        controller = self._scan_controller(p.get("mode", ""))
        if controller is None:
            return {"ok": False, "error": "未知模式"}
        controller.reselect_region()
        # 扫描类控制器没有 on_region_changed 回调（只在 func2 上接了），
        # 这里手动补一次推送，否则重选成功后前端仍认为「未选区域」。
        self._push_regions()
        self._push_running()
        return {"ok": True}

    def clear_scan(self, p):
        mode = p.get("mode", "")
        controller = self._scan_controller(mode)
        if controller is None:
            return {"ok": False, "error": "未知模式"}
        self.host.app.tts_service.stop_current()
        self.host.translation_manager.reset_auto(mode)
        controller.clear_region()
        self._push_regions()
        return {"ok": True}

    # ---- 翻译页 ----

    def translate(self, p):
        text = str(p.get("text", "")).strip()
        if not text:
            return {"ok": False, "error": "没有要翻译的内容"}

        # 与旧 UI 的「翻译」按钮（_on_translate_click）完全一致：
        # 请求交给翻译工作线程（enqueue_manual），结果经结果队列由主线程轮询，
        # 再以 translate-result 事件推回前端。
        #
        # 不能调 TranslationController.translate()：它没有返回值，结果只通过
        # on_result 回调送出，直接取返回值永远是空 —— 这正是翻译页「点翻译
        # 显示翻译完成但译文空白」的原因。
        source = str(p.get("source") or self.host.config.get("translation", "source_lang", default="auto"))
        target = str(p.get("target") or self.host.config.get("translation", "target_lang", default="zh"))
        try:
            self.host.translation_manager.enqueue_manual(text, source, target)
        except Exception as e:  # noqa: BLE001
            print(f"[Web翻译] 提交翻译请求失败: {e}")
            return {"ok": False, "error": f"提交翻译请求失败: {e}"}
        return {"ok": True, "pending": True}

    def speak(self, p):
        text = str(p.get("text", "")).strip()
        if not text:
            # 空文本以前也返回 ok:true：前端显示「已朗读」，实际一句都没排队。
            return {"ok": False, "error": "请先输入测试文本"}
        # 旧 UI 的「朗读译文」「试听语音」都是打断模式（interrupt=True），
        # 用默认的排队模式会出现「点了没反应，等前面读完才响」。
        #
        # dedup=False 不能省（见 core/tts_service.py::speak 的 docstring）：
        # 手动触发时同一句 2 秒内重复点，默认去重会静默丢弃，
        # 用户看到的就是「点了没反应」。
        try:
            self.host.app.tts_service.speak(text, interrupt=True, dedup=False)
        except Exception as e:  # noqa: BLE001
            print(f"[Web朗读] 朗读失败: {e}")
            return {"ok": False, "error": str(e)}
        return {"ok": True}

    def copy_text(self, p):
        """把文本写入系统剪贴板。

        QWebEngine 里 navigator.clipboard 常被权限拦掉，前端复制一律走这里。
        """
        text = str(p.get("text") or "")
        if not text:
            return {"ok": False, "error": "没有要复制的内容"}
        try:
            ok, error = self.host.write_clipboard(text)
        except Exception as e:  # noqa: BLE001
            print(f"[剪贴板] 复制失败: {e}")
            return {"ok": False, "error": str(e)}
        if not ok:
            return {"ok": False, "error": error}
        # 用户手动复制后，不能再让尚未发送的自动输入覆盖剪贴板/内容，
        # 也要停掉稍后的剪贴板恢复计时（否则会把旧剪贴板写回去）。
        # 真实窗口里 cursor_input 挂在 WebMainWindow（host.win）上；
        # 少数调用方/测试把最小实例挂在 app 上，两处都找。
        ci = getattr(getattr(self.host, "win", None), "cursor_input", None)
        if ci is None:
            ci = getattr(getattr(self.host, "app", None), "cursor_input", None)
        if ci is not None and hasattr(ci, "cancel_pending"):
            try:
                ci.cancel_pending()
            except Exception as e:  # noqa: BLE001
                print(f"[剪贴板] 取消自动输入队列失败: {e}")
        return {"ok": True}

    # ---- TTS 页 ----

    def tts_preview(self, p):
        text = str(p.get("text", "")).strip()
        if not text:
            return {"ok": False, "error": "请先输入要朗读的文字"}
        self._apply_tts_params(p)
        self.host.app.tts_service.speak(text)
        return {"ok": True}

    def tts_export(self, p):
        """导出 MP3：合成 + 编码耗时，放到后台线程，结果用事件推送回前端。"""
        text = str(p.get("text") or "").strip()
        if not text:
            return {"ok": False, "error": "请先输入要导出的文字"}

        # 同一时间只允许一个导出任务
        if getattr(self, "_export_thread", None) is not None and self._export_thread.is_alive():
            return {"ok": False, "error": "已有导出任务正在进行"}

        params = {
            "text": text,
            "backend": str(p.get("source") or "sapi"),
            "voice": str(p.get("voice") or ""),
            "rate": p.get("rate", 0),
            "pitch": p.get("pitch", 0),
            "volume": self._page_volume(),
            "out_dir": str(p.get("dir") or ""),
            "filename": str(p.get("filename") or ""),
        }

        self._export_thread = threading.Thread(
            target=self._tts_export_worker,
            args=(params,),
            daemon=True,
            name="WebTTSExport",
        )
        self._export_thread.start()
        return {"ok": True, "pending": True}

    def pick_folder(self, p):
        path = self.host.pick_folder(
            str(p.get('title') or '选择导出文件夹'),
            str(p.get('directory') or models_root()),
        )
        self.host.focus_main()
        return {"ok": True, "path": path} if path else {"ok": False, "cancelled": True, "error": "未选择"}

    def open_folder(self, p):
        """在资源管理器里打开目录。

        **不能对不存在的路径返回 ok:True**（KB-PERF-025）：用户点「打开」没反应，
        以为是软件卡了。现在明确报错。
        """
        path = str(p.get("path") or "").strip()
        if not path:
            return {"ok": False, "error": "未指定目录"}
        if not os.path.isdir(path):
            return {"ok": False, "error": f"目录不存在：{path}"}
        try:
            os.startfile(path)  # noqa: S606
        except OSError as exc:
            return {"ok": False, "error": f"无法打开目录：{exc}"}
        return {"ok": True}

    def pick_file(self, p):
        filt = str(p.get("filter") or "所有文件 (*.*)")
        path = self.host.pick_file("选择文件", filt)
        # 原生模态对话框关闭后，QWebEngineView 不会自动拿回键盘焦点，
        # 表现为「弹窗里的输入框点着却打不进字」。这里主动把焦点还给网页。
        self.host.focus_main()
        return {"ok": True, "path": path} if path else {"ok": False, "error": "未选择"}

    # ---- 语音输入 ----

    def asr_start(self, p):
        source = str(p.get("source") or "button")
        return self.host.win.voice.start(source)

    def asr_stop(self, p):
        return self.host.win.voice.stop(str(p.get('source') or 'button'), p.get('session'))

    def asr_state(self, p):
        return self.host.win.voice.snapshot()

    def asr_load_model(self, p):
        return self.host.win.voice.load_model()

    def asr_models(self, p):
        return {'ok': True, 'models': self.host.win.voice.registry.list(),
                'selected': self.host.config.get('asr', 'local_model', default='paraformer_large')}

    def _refresh_input_devices(self):
        """内部枚举实现：经 host 刷新并缓存输入设备列表。"""
        devices = self.host.refresh_input_devices()
        self._input_devices = list(devices or [])
        return list(devices or [])

    def asr_devices(self, p):
        """刷新麦克风列表。只在用户打开下拉/换设备时调用，枚举本身不走定时器。"""
        devices = self._refresh_input_devices()
        self.host.push({'type': 'asr-devices', 'devices': devices})
        return {'ok': True, 'devices': devices,
                'selected': str(self.host.config.get('asr', 'device_name', default='') or '')}

    # ---- 个人词库（热词）----

    def _hotword_payload(self, extra=None):
        """热词相关动作的统一返回结构。"""
        from core import hotword_learning

        words = list(self.host.config.get('asr', 'hotwords', default=None) or [])
        data = {
            'ok': True,
            'hotwords': [str(w) for w in words],
            'candidates': hotword_learning.list_candidates(),
            'threshold': float(self.host.config.get('asr', 'hotword_threshold', default=0.8) or 0.8),
            'fuzzy': bool(self.host.config.get('asr', 'hotword_fuzzy', default=True)),
        }
        if extra:
            data.update(extra)
        return data

    def hotwords(self, p):
        """读取正式词表 + 候选池。"""
        return self._hotword_payload()

    def hotwords_add(self, p):
        """批量导入词表（手动粘贴/文件内容）。"""
        text = str(p.get('text') or '')
        if not text.strip():
            return {'ok': False, 'error': '内容为空'}
        from core import hotword_learning

        count, added = hotword_learning.merge_into_hotwords(text)
        self.host.config.save()
        from core.hotwords import reload_hotwords

        reload_hotwords()
        return self._hotword_payload({'added': count, 'entries': added,
                                      'message': f'已新增 {count} 条' if count else '没有新增条目'})

    def hotwords_save(self, p):
        """整体保存词表（界面里编辑后保存）。"""
        words = p.get('hotwords')
        if not isinstance(words, list):
            return {'ok': False, 'error': '词表格式不正确'}
        cleaned = []
        seen = set()
        for w in words:
            w = str(w).strip()
            if not w or w in seen:
                continue
            seen.add(w)
            cleaned.append(w)
        self.host.config.set('asr', 'hotwords', value=cleaned)
        self.host.config.save()
        from core.hotwords import reload_hotwords

        reload_hotwords()
        return self._hotword_payload({'message': f'已保存 {len(cleaned)} 条'})

    def hotwords_accept(self, p):
        """确认候选：并入正式词表后从候选池移除。"""
        rights = p.get('rights') or []
        if isinstance(rights, str):
            rights = [rights]
        rights = [str(r).strip() for r in rights if str(r).strip()]
        if not rights:
            return {'ok': False, 'error': '未选择候选'}
        from core import hotword_learning

        current = [str(w) for w in (self.host.config.get('asr', 'hotwords', default=None) or [])]
        known = set(current)
        candidates = {str(c.get('right', '')): c for c in hotword_learning.list_candidates()}
        added = []
        for right in rights:
            cand = candidates.get(right)
            if cand is None:
                continue
            wrong = str(cand.get('wrong') or '').strip()
            entry = f'{wrong}->{right}' if wrong else right
            if entry in known:
                continue
            known.add(entry)
            current.append(entry)
            added.append(entry)
        if added:
            self.host.config.set('asr', 'hotwords', value=current)
            self.host.config.save()
            from core.hotwords import reload_hotwords

            reload_hotwords()
        hotword_learning.dismiss_candidates(rights)
        return self._hotword_payload({'accepted': len(added),
                                      'message': f'已并入 {len(added)} 条到正式词表'})

    def hotwords_dismiss(self, p):
        """拒绝候选：移出候选池并记录，之后不再出现。"""
        rights = p.get('rights') or []
        if isinstance(rights, str):
            rights = [rights]
        from core import hotword_learning

        n = hotword_learning.dismiss_candidates(rights)
        return self._hotword_payload({'message': f'已忽略 {n} 条'})

    def hotwords_learn(self, p):
        """从一次「识别原文 -> 用户确认文本」的修改中学习候选。

        参数：raw（识别原文）、final（用户最终文本）。
        只进候选池，不直接改词表。
        """
        raw = str(p.get('raw') or '')
        final = str(p.get('final') or '')
        from core import hotword_learning

        pairs = hotword_learning.extract_edits(raw, final)
        added = hotword_learning.add_candidates(pairs, source='confirm')
        return self._hotword_payload({
            'pairs': [{'wrong': w, 'right': r} for w, r in pairs],
            'added': added,
            'message': f'提取到 {len(pairs)} 处改动' if pairs else '没有可学习的改动',
        })

    def hotwords_export(self, p):
        """导出词表文本到文件。"""
        from core import hotword_learning

        text = hotword_learning.export_hotwords()
        if not text.strip():
            return {'ok': False, 'error': '词表为空'}
        path = self.host.save_text_file(text, 'hotwords.txt', '导出个人词库')
        return {'ok': True, 'path': path}

    # 说明：语音模型不做「手工导入/移除」。模型放进 EXE 同级 模型/语音/ 后，
    # ModelRegistry.scan() 会自动识别并登记（启动即扫 + 每 3s/30s 轮询），
    # 原先的 do_asr_import_model / do_asr_remove_model 前端从未调用，已删除。

    # ---- 配置 ----

    def set_config(self, p):
        section = str(p.get("section", ""))
        key = str(p.get("key", ""))
        if not section or not key:
            return {"ok": False, "error": "参数不完整"}
        if section == 'asr' and key in ('local_model', 'backend_engine', 'input_mode',
                                        'segment_silence_ms', 'turn_silence_ms'):
            if self.host.win.voice.phase != 'idle':
                return {'ok': False, 'error': '请先停止当前录音，再切换模式或模型'}
            value = p.get('value')
            if key == 'input_mode' and value not in ('manual', 'realtime', 'auto'):
                return {'ok': False, 'error': '未知语音模式'}
            if key == 'backend_engine' and value not in ('funasr', 'sensevoice', 'paraformer_onnx'):
                return {'ok': False, 'error': '未知识别引擎'}
            if key in ('segment_silence_ms', 'turn_silence_ms'):
                bounds = (400, 2000) if key == 'segment_silence_ms' else (2000, 10000)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not bounds[0] <= value <= bounds[1]:
                    return {'ok': False, 'error': '静音判定时间超出范围'}
                p['value'] = int(value)
            if key in ('local_model', 'backend_engine'):
                # 切引擎/换模型都要先把旧后端从内存里放掉，否则两个模型同时常驻。
                if key == 'local_model':
                    self.host.win.voice.registry.get(str(value))
                # 用 release_model 而不是 unload：卸载模型但保留进程，
                # 省掉重新 spawn + import 约 0.7 秒（KB-PERF-017）。
                if not self.host.win.voice.release_model():
                    return {'ok': False, 'error': '旧模型未能卸载'}
        before = copy.deepcopy(self.host.config.data)
        candidate = copy.deepcopy(before)
        candidate.setdefault(section, {})[key] = p.get('value')
        validate_config(candidate)
        self.host.config.set(section, key, value=p.get("value"))
        self.host.config.save()
        self._apply_current(before)
        if section == "asr" and key == "floating_window":
            if bool(p.get("value")):
                self.host.win.show_voice_float()
            else:
                self.host.win.hide_voice_float()
        if section == "asr" and key == "local_model":
            # 只持久化选择；GUI 进程不加载 ASR 权重（识别跑在独立 worker 里），
            # 下一次识别/点「加载当前模型」时 worker 会按这里的值加载。
            self.host.win.voice.registry.scan()
        return {"ok": True}

    def set_config_nested(self, p):
        section = str(p.get("section", "ocr"))
        sub = str(p.get("sub", ""))
        key = str(p.get("key", ""))
        if not sub or not key:
            return {"ok": False, "error": "参数不完整"}
        before = copy.deepcopy(self.host.config.data)
        candidate = copy.deepcopy(before)
        candidate.setdefault(section, {}).setdefault(sub, {})[key] = p.get('value')
        validate_config(candidate)
        self.host.config.set(section, sub, key, value=p.get("value"))
        self.host.config.save()
        self._apply_current(before)
        return {"ok": True}

    def set_mode_enabled(self, p):
        mode = str(p.get("mode", ""))
        enabled = bool(p.get("enabled"))
        if mode not in MODES:
            return {"ok": False, "error": "未知功能"}
        self.host.win.set_mode_enabled(mode, enabled)
        self.host.push({"type": "enabled-changed", "mode": mode, "enabled": enabled})
        return {"ok": True}

    def _apply_current(self, before=None, full=False):
        self.host.app.reload_config()
        c = self.host.config
        self.host.win._enabled = enabled_map(c)
        self.host.win._queue_mode = queue_mode_map(c)
        old = before or {}
        if full or old.get('hotkeys') != c.data.get('hotkeys'):
            self.host.win.apply_hotkeys()
        if full or old.get('ocr', {}).get('device') != c.get('ocr', 'device', default='cpu'):
            self.host.app.ocr_service.reload_device(c.get('ocr', 'device', default='cpu'))
        if full or old.get('asr', {}).get('floating_window') != c.get('asr', 'floating_window', default=False):
            if c.get('asr', 'floating_window', default=False):
                self.host.win.show_voice_float()
            else:
                self.host.win.hide_voice_float()
        if full or old.get('translation') != c.data.get('translation'):
            self._release_models()
        self._push_theme()
        if full:
            self.host.push({'type': 'config-replaced', 'state': self.snapshot()})
        else:
            self.host.push({'type': 'config-current', 'config': copy.deepcopy(c.data)})

    def _replace_current(self, candidate):
        candidate = validate_config(candidate)
        from qt_web.hotkeys import safe_normalize

        # 冲突校验统一走共享逻辑（KB-PERF-038）：原来这里自己写了一遍
        # normalize + used set，与 main.py 的 hotkey_conflict 重复。
        # 用 safe_normalize：用户配置里可能本来就有格式非法的旧值，
        # 不能因此让「恢复默认/导入配置」整个失败。
        used = {}
        for key, value in (candidate.get('hotkeys') or {}).items():
            normalized = safe_normalize(value)
            if not normalized or normalized.startswith('mouse:'):
                continue
            if normalized in used:
                raise ValueError(
                    f"配置中的快捷键存在冲突：{used[normalized]} 与 {key} 都是 {normalized}")
            used[normalized] = key
        before = copy.deepcopy(self.host.config.data)
        self.host.config.replace(candidate)
        # 整份配置替换时结束旧会话，防止旧识别结果继续输入。
        self.host.win.cursor_input.cancel()
        self.host.win.voice.close()
        self.host.win.voice._state('idle', '配置已更新，点击重新开始')
        self.host.app.stop_scan_modes()
        self._apply_current(before, full=True)
        return {'ok': True, 'state': self.snapshot()}

    def reset_defaults(self, p):
        if not p.get('confirmed'):
            return {'ok': False, 'error': '请先确认覆盖当前配置'}
        return self._replace_current(_keep_hotwords(load_defaults(), self.host.config.data))

    def import_config(self, p):
        if not p.get('confirmed'):
            return {'ok': False, 'error': '请先确认导入并覆盖当前配置'}
        from pathlib import Path
        source = Path(str(p.get('path') or ''))
        if not source.is_file() or source.stat().st_size > 2 * 1024 * 1024:
            return {'ok': False, 'error': '请选择小于 2MB 的配置文件'}
        candidate = yaml.safe_load(source.read_text(encoding='utf-8-sig'))
        if not isinstance(candidate, dict):
            return {'ok': False, 'error': '配置文件格式不正确'}
        return self._replace_current(
            _keep_hotwords(candidate, self.host.config.data, only_if_missing=True)
        )

    def export_config(self, p):
        path = str(p.get('path') or '')
        if not path:
            path = self.host.pick_save_path(
                '导出当前配置',
                str(self.host.config.config_path.parent / 'settings-export.yaml'),
                '配置文件 (*.yaml *.yml)',
            )
            self.host.focus_main()
        if not path:
            return {'ok': False, 'cancelled': True}
        return {'ok': True, 'path': self.host.config.export(path)}

    # ---- 快捷键 ----

    def set_hotkey(self, p):
        key = str(p.get("key", ""))
        raw_value = str(p.get("value", ""))
        try:
            value = normalize_hotkey(raw_value) if raw_value.strip() else ""
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        conflict = self.host.win.hotkey_conflict(key, value)
        if conflict:
            return {"ok": False, "error": f"与 {conflict} 冲突"}
        if key == "asr_talk":
            return {'ok': False, 'error': '语音输入快捷键已移除'}
        else:
            self.host.config.set("hotkeys", key, value=value)
            self.host.config.save()
            self.host.win.apply_hotkeys()
        return {"ok": True, "value": value, "hotkeys": self._hotkeys()}

    def reset_hotkeys(self, p):
        if not p.get('confirmed'):
            return {'ok': False, 'error': '请先确认恢复默认按键'}
        self.host.config.data['hotkeys'] = load_defaults()['hotkeys']
        self.host.config.save()
        self.host.win.apply_hotkeys()
        return {"ok": True, "hotkeys": self._hotkeys()}

    def hotkey_capture_start(self, p):
        """录制期间暂停全局热键，避免按 F7 触发功能1。"""
        self.host.win.pause_hotkeys(True)
        return {"ok": True}

    def hotkey_capture_end(self, p):
        self.host.win.pause_hotkeys(False)
        return {"ok": True}

    # ---- 翻译模型（本地 GGUF 走 ModelManager，在线服务商走 translation.online_providers） ----

    def _model_manager(self) -> ModelManager:
        global _MODEL_MANAGER
        if _MODEL_MANAGER is None:
            _MODEL_MANAGER = ModelManager()
        return _MODEL_MANAGER

    def _release_models(self):
        """模型变更后卸载缓存（对应旧 UI 的 _release_translation_models）。"""
        service = getattr(self.host.app, "translation_service", None)
        if service is not None:
            try:
                service.unload_model()
            except Exception as e:  # noqa: BLE001
                print(f"[Web设置] 释放翻译服务模型失败: {e}")
        try:
            self.host.translation_manager.reset_model()
        except Exception as e:  # noqa: BLE001
            print(f"[Web设置] 释放自动翻译模型失败: {e}")

    def enable_local_model(self, p):
        mm = self._model_manager()
        mid = str(p.get("id", ""))
        model = next((m for m in mm.get_all_models() if m.get("id") == mid), None)
        if model is None:
            return {"ok": False, "error": "本地模型不存在"}
        if not mm.enable_model(mid):
            # enable_model 最常见的失败原因就是模型文件已被删除/移动，
            # 直接说清楚路径比「启用失败」有用得多。
            path = str(model.get("path") or "")
            if path and not os.path.exists(path):
                return {"ok": False, "error": f"模型文件不存在：{path}"}
            return {"ok": False, "error": "启用本地模型失败"}
        self.host.config.set("translation", "model", value="gguf")
        self.host.config.set("translation", "active_provider", value="")
        self.host.config.save()
        try:
            self.host.app.translation.switch_model("gguf")
        except Exception as e:  # noqa: BLE001
            print(f"[Web设置] 切换翻译模型失败: {e}")
        self._release_models()
        return {"ok": True, "name": model.get("name", mid)}

    def disable_local_model(self, p):
        mm = self._model_manager()
        ok = mm.disable_model(str(p.get("id", "")))
        self._release_models()
        return {"ok": bool(ok), "error": None if ok else "禁用失败"}

    def remove_local_model(self, p):
        mm = self._model_manager()
        mid = str(p.get("id", ""))
        # 先确认真的在列表里。若已经删掉了（用户连点、或列表没刷新），
        # 直接回 ok=True + gone 标记，让前端把列表刷新到最新，而不是抛
        # 「删除失败（模型可能仍被占用）」这种会让人以为删不掉的话。
        if not any(m.get("id") == mid for m in mm.get_all_models()):
            return {"ok": True, "gone": True, "error": None}
        # 与旧 UI 的 _on_delete_local_model 一致：先卸载已加载的模型再删文件。
        # Windows 上文件被 llama.cpp 占用时删除会失败，顺序反了就是「删不掉」。
        self._release_models()
        ok = mm.remove_model(mid, delete_file=False)
        if not ok:
            return {"ok": False, "error": "删除失败：模型文件可能仍被占用，请先禁用模型后重试"}
        return {"ok": True, "gone": True, "error": None}

    def add_local_model(self, p):
        mm = self._model_manager()
        path = str(p.get("path", ""))
        name = str(p.get("name") or "").strip()
        ok = mm.add_model(path, model_name=name or None, copy_to_dir=False)
        if not ok:
            return {"ok": False, "error": "添加本地模型失败（需为存在的 .gguf 文件，且未重复添加）"}
        # 模型 id 就是文件名（去扩展名），回传给前端就地选中
        model_id = os.path.splitext(os.path.basename(path))[0]
        added = next((m for m in mm.get_all_models() if m.get("id") == model_id), None)
        return {
            "ok": True,
            "id": model_id,
            "name": str((added or {}).get("name", model_id)),
        }

    def enable_online_model(self, p):
        name = str(p.get("name", ""))
        providers = self.host.config.get("translation", "online_providers", default=None) or []
        if not any(pv.get("name") == name for pv in providers):
            return {"ok": False, "error": "在线模型不存在"}
        self.host.config.set("translation", "active_provider", value=name)
        self.host.config.set("translation", "model", value="custom_openai")
        self.host.config.save()
        try:
            self.host.app.translation.switch_model("custom_openai")
        except Exception as e:  # noqa: BLE001
            print(f"[Web设置] 切换在线翻译失败: {e}")
        self._release_models()
        return {"ok": True, "name": name}

    def remove_online_model(self, p):
        name = str(p.get("name", ""))
        remaining = [
            pv
            for pv in (self.host.config.get("translation", "online_providers", default=None) or [])
            if pv.get("name") != name
        ]
        self.host.config.set("translation", "online_providers", value=remaining)
        if str(self.host.config.get("translation", "active_provider", default="")) == name:
            self.host.config.set("translation", "active_provider", value="")
            self.host.config.set("translation", "model", value="gguf")
        self.host.config.save()
        self._release_models()
        return {"ok": True}

    def add_online_model(self, p):
        name = str(p.get("name", "")).strip()
        if not name:
            return {"ok": False, "error": "名称不能为空"}
        provider = {
            "name": name,
            "preset": str(p.get("preset", "")),
            "base_url": str(p.get("base_url", "")),
            "api_key": str(p.get("api_key", "")),
            "model": str(p.get("model", "")),
            "app_id": str(p.get("app_id", "")),
            "secret": str(p.get("secret", "")),
            "region": str(p.get("region", "")),
            "body_template": str(p.get("body_template", "")),
            "response_path": str(p.get("response_path", "")),
        }
        current = [
            pv
            for pv in (self.host.config.get("translation", "online_providers", default=None) or [])
            if pv.get("name") != name
        ]
        current.append(provider)
        self.host.config.set("translation", "online_providers", value=current)
        self.host.config.save()
        # 与旧 UI 一致：保存后直接启用
        return self.enable_online_model({"name": name})

    def test_online_model(self, p):
        """对已保存的在线服务商做真实连通性测试（后台执行，不阻塞界面）。"""
        name = str(p.get("name", ""))
        providers = {
            pv.get("name"): pv
            for pv in (self.host.config.get("translation", "online_providers", default=None) or [])
        }
        if name not in providers:
            return {"ok": False, "error": "在线模型不存在"}
        return self._start_online_test(providers[name])

    def test_online_config(self, p):
        """测试弹窗里尚未保存的配置（后台执行，不阻塞界面）。"""
        return self._start_online_test(
            {
                "name": str(p.get("name", "")),
                "preset": str(p.get("preset", "")),
                "base_url": str(p.get("base_url", "")),
                "api_key": str(p.get("api_key", "")),
                "model": str(p.get("model", "")),
                "app_id": str(p.get("app_id", "")),
                "secret": str(p.get("secret", "")),
                "region": str(p.get("region", "")),
                "body_template": str(p.get("body_template", "")),
                "response_path": str(p.get("response_path", "")),
            }
        )

    def _start_online_test(self, provider: dict):
        """在后台线程做连通性测试，立即返回 pending（KB-PERF-023）。

        **为什么必须异步**：底层 `urlopen(timeout=20)` 是同步阻塞调用，
        原来直接在主线程跑，点「测试连接」界面会假死到超时
        （而前端超时也是 20 s，所以经常是「等到超时才算失败」）。

        结果通过 `online-test-result` 事件推回前端。
        """
        import threading

        name = str(provider.get("name") or "")
        if getattr(self, '_online_test_running', False):
            return {"ok": False, "error": "上一次测试还在进行中，请稍候"}
        self._online_test_running = True

        def worker():
            try:
                result = self._test_provider(provider)
            except Exception as exc:  # noqa: BLE001
                result = {"ok": False, "error": str(exc)}
            finally:
                self._online_test_running = False
            # 回到主线程推送（host.push 内部只做信号 emit，安全）
            try:
                self.host.later(0, lambda: self.host.push({
                    'type': 'online-test-result',
                    'name': name,
                    'ok': bool(result.get('ok')),
                    'message': result.get('message', ''),
                    'error': result.get('error', ''),
                }))
            except Exception:
                pass

        threading.Thread(target=worker, name='OnlineTest', daemon=True).start()
        return {"ok": True, "pending": True, "name": name}

    def _test_provider(self, provider: dict):
        """用**独立实例**试译一句，绝不改动全局 config（KB-PERF-023）。

        **为什么不再临时改全局配置**：旧实现为了复用 `translation_service`
        会先把 config 指向测试服务商、测完再还原。这有两个问题：
        1. 那段窗口里后台翻译线程读的是被改写过的配置 → 竞态；
        2. 还原失败会污染用户配置。

        现在直接按 provider 字段构造一个 `CustomOpenAITranslationModel` 实例
        （它接受全部显式参数，`_ensure_config` 只补 None 的字段），
        用完即弃，对全局状态零影响。
        """
        try:
            from core.custom_openai_translation_model import CustomOpenAITranslationModel
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"在线模型不可用：{exc}"}

        def pick(*keys, default=""):
            """provider 里的字段名有几种写法（body_template/request_body），统一取。"""
            for key in keys:
                value = provider.get(key)
                if value not in (None, ""):
                    return str(value)
            return default

        try:
            model = CustomOpenAITranslationModel(
                # 注意：空字符串要传 None，否则 _ensure_config 不会回填配置里的值
                base_url=pick('base_url') or None,
                api_key=pick('api_key') or None,
                model=pick('model') or None,
                request_body=pick('body_template', 'request_body') or None,
                response_path=pick('response_path') or None,
                auth_header=pick('auth_header') or None,
                preset=pick('preset') or None,
                appid=pick('app_id', 'appid') or None,
                secret=pick('secret') or None,
                region=pick('region') or None,
            )
            result = model.translate("Hello, world.")
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

        text = str(result or "")
        ok = bool(text.strip()) and "失败" not in text
        if ok:
            return {"ok": True, "message": f"连接成功：{text[:40]}"}
        return {"ok": False, "error": text or "无返回内容"}

    # ================= 状态构建 =================

    def _sensevoice_ready(self, c):
        """SenseVoice 模型是否就绪（只看文件，不加载模型）。

        状态快照会被频繁调用，这里绝不能触发模型加载；
        `resolve_sources()` 只做几次 stat，代价可忽略。
        """
        try:
            from core import asr_sensevoice
            from utils.paths import app_root
            configured = str(c.get('asr', 'sensevoice_path', default='') or '') or None
            info = asr_sensevoice.resolve_sources(str(app_root()), configured)
            return bool(info.get('ok'))
        except Exception:
            return False

    def snapshot(self) -> dict:
        c = self.host.config
        tts = {
            "backend": c.get("tts", "backend", default="sapi"),
            "voice_name": c.get("tts", "voice_name", default=""),
            "edge_voice": c.get("tts", "edge_voice", default=""),
            "rate": c.get("tts", "rate", default=0),
            "volume": c.get("tts", "volume", default=1.0),
            "pitch": c.get("tts", "pitch", default=0),
            "test_text": c.get('tts', 'test_text', default='你好，这是语音测试，今天的天气非常不错。'),
            # 导出参数：web 的 TTS 页（qt_web/web/js/pages/tts.js:87,96）读的就是这两个键。
            # 目前没有写入方（两个界面都只把它们当本页临时值），这里读出是为了让
            # state.tts 的形状与 web 读到的字段对齐；用户手工写进 config.yaml 时两套 UI 都生效。
            "export_dir": c.get("tts", "export_dir", default="") or "",
            "filename_pattern": c.get("tts", "filename_pattern", default="") or "",
        }

        voices = {"sapi": [], "edge": []}
        try:
            # 本机语音：core.tts.get_available_voices() -> {name, culture, gender, age}
            from core.tts import get_available_voices

            for v in get_available_voices():
                name = str(v.get("name", ""))
                voices["sapi"].append(
                    {
                        "value": name,
                        "display": f"{name} · {v.get('gender', '')} · {v.get('culture', '')}".strip(" ·"),
                        "gender": str(v.get("gender", "")),
                        "age": str(v.get("age", "")),
                    }
                )
        except Exception as e:  # noqa: BLE001
            print(f"[语音列表] 本机语音加载失败: {e}")

        try:
            # 在线语音：edge_tts_backend.get_voices() -> {name, label, gender, locale}
            from core.edge_tts_backend import get_voices as get_edge_voices

            for v in get_edge_voices():
                voices["edge"].append(
                    {
                        "value": str(v.get("name", "")),
                        "display": f"{v.get('label', '')} · {v.get('gender', '')} · {v.get('locale', '')}".strip(" ·"),
                    }
                )
        except Exception as e:  # noqa: BLE001
            print(f"[语音列表] 在线语音加载失败: {e}")

        # 可选推理设备：CPU 永远第一，其后每块可用 GPU。
        #
        # **不能在这里同步探测**（KB-PERF-031）：首次 `probe_devices()` 要 332 ms
        # （干净进程实测：import onnxruntime 245 ms + nvidia-smi 55 ms + 解析），
        # 而 ``snapshot()`` 跑在 Qt 主线程上——首次打开设置页会卡约 0.33 秒。
        # 现在只读缓存：没探测过就先只给 CPU，后台预热完成后再推
        # `ocr-devices` 事件让前端刷新下拉框。
        devices = [{"value": "cpu", "label": "CPU（处理器）"}]
        try:
            from core import device_manager

            cached = device_manager.cached_selectable_devices()
            for d in (cached or [])[1:]:
                devices.append({"value": d.get("id", ""), "label": device_manager.device_display_name(d)})
        except Exception as e:  # noqa: BLE001
            print(f"[设备列表] 读取失败: {e}")

        input_devices = getattr(self.host, "input_devices", None)
        if input_devices is None:
            input_devices = self._input_devices

        return {
            "theme": c.get("ui", "web_theme", default="dark"),
            "frost": bool(c.get("ui", "web_frost", default=True)),
            "enabled": dict(self.host.win._enabled),
            "queueModes": dict(self.host.win._queue_mode),
            "regions": self._mode_flags("has_region"),
            "running": self._mode_flags("is_running", MODE_TO_ATTR),
            "hotkeys": self._hotkeys(),
            "asr": {
                "backend": c.get("asr", "backend", default="local"),
                "local_model": c.get("asr", "local_model", default="paraformer_large"),
                "copy_to_clipboard": bool(c.get("asr", "copy_to_clipboard", default=True)),
                "auto_input": bool(c.get('asr', 'auto_input', default=True)),
                "floating_window": bool(c.get("asr", "floating_window", default=False)),
                "model_status": self.host.win.voice.model_status,
                "models": self.host.win.voice.registry.list(),
                "input_mode": c.get('asr', 'input_mode', default='manual'),
                "segment_silence_ms": c.get('asr', 'segment_silence_ms', default=800),
                "turn_silence_ms": c.get('asr', 'turn_silence_ms', default=3000),
                "idle_exit_seconds": int(c.get('asr', 'idle_exit_seconds', default=300)),
                "idle_release_seconds": int(c.get('asr', 'idle_release_seconds', default=0)),
                "backend_engine": c.get('asr', 'backend_engine', default='funasr'),
                "sensevoice_ready": self._sensevoice_ready(c),
                "device_name": str(c.get('asr', 'device_name', default='') or ''),
                "devices": list(input_devices),
            },
            "translation": {
                "source_lang": c.get("translation", "source_lang", default="auto"),
                "target_lang": c.get("translation", "target_lang", default="zh"),
                **{f"{mode}_enabled": bool(c.get("translation", f"{mode}_enabled",
                                                  default=False))
                   for mode in MODES},
            },
            "tts": tts,
            "voices": voices,
            "models": self._models_state(),
            "recognition": {
                "func1_copy": bool(c.get("recognition", "func1_copy", default=False)),
                "func2_copy": bool(c.get("recognition", "func2_copy", default=False)),
                "func1_read": bool(c.get("recognition", "func1_read", default=True)),
                "func2_read": bool(c.get("recognition", "func2_read", default=True)),
            },
            "ocr": {
                "device": c.get("ocr", "device", default="cpu"),
                "devices": devices,
                "func3": {
                    "repeat_cooldown": c.get("ocr", "func3", "repeat_cooldown", default=3.0),
                    "similarity_threshold": c.get("ocr", "func3", "similarity_threshold", default=0.85),
                    "min_length_for_similarity": c.get("ocr", "func3", "min_length_for_similarity", default=3),
                    "stable_frames": c.get("ocr", "func3", "stable_frames", default=2),
                    "short_text_max_len": c.get("ocr", "func3", "short_text_max_len", default=2),
                },
                "manga_mode": {
                    "scan_interval": c.get("ocr", "manga_mode", "scan_interval", default=0.4),
                    "stable_frames": c.get("ocr", "manga_mode", "stable_frames", default=2),
                    "history_size": c.get("ocr", "manga_mode", "history_size", default=6),
                },
                "game_mode": {
                    "scan_interval": c.get("ocr", "game_mode", "scan_interval", default=0.3),
                    "stable_frames": c.get("ocr", "game_mode", "stable_frames", default=2),
                    "history_size": c.get("ocr", "game_mode", "history_size", default=5),
                },
            },
        }

    def _hotkeys(self) -> dict:
        """当前热键配置（键清单统一来自 qt_web/hotkeys.py，KB-PERF-038）。"""
        from qt_web.hotkeys import HOTKEY_KEYS

        return {k: self.host.config.get("hotkeys", k, default="") for k in HOTKEY_KEYS}

    def _models_state(self) -> dict:
        """本地 GGUF 模型来自 ModelManager；在线服务商来自 translation.online_providers。"""
        local = []
        try:
            mm = self._model_manager()
            for m in mm.get_all_models():
                local.append(
                    {
                        "id": str(m.get("id") or m.get("name") or ""),
                        "name": str(m.get("name") or "未命名"),
                        "active": bool(m.get("is_active")),
                    }
                )
        except Exception as e:  # noqa: BLE001
            print(f"[模型列表] 本地模型加载失败: {e}")

        online = []
        active_provider = str(self.host.config.get("translation", "active_provider", default="") or "")
        for pv in self.host.config.get("translation", "online_providers", default=None) or []:
            name = str(pv.get("name", "未命名"))
            online.append(
                {
                    "name": name,
                    "preset": str(pv.get("preset", "")),
                    "active": name == active_provider,
                }
            )

        return {"local": local, "online": online}

    def translation_usable(self, mode: str = "") -> bool:
        """翻译链路当前是否真的能翻（有已启用的本地模型，或配好了在线服务商）。

        只用于 GUI 侧兜底：自动翻译开关打开但没有任何可用模型时，后端翻译会
        失败且**不产生任何结果**，这一帧既没有原文（原文被跳过显示）也没有译文，
        用户侧表现就是「识别到了，但文字不显示、也不朗读」。这种情况下退回
        「显示 + 朗读原文」，行为与翻译关闭时一致。
        """
        try:
            if str(self.host.config.get("translation", "active_provider", default="") or ""):
                return True
            for m in self._model_manager().get_all_models():
                if m.get("is_active"):
                    return True
        except Exception as e:  # noqa: BLE001
            print(f"[翻译可用性] 判断失败: {e}")
            return True  # 判断不出来就别阻断，保持原行为
        return False

    # ================= 推送 =================

    def _push_running(self):
        """推送各扫描模式的运行状态。

        **不再发聚合的 `running` 事件**（KB-PERF-027）：前端从未订阅它
        （全仓 `bridge.on('running')` 命中 0 处），只吃逐模式的 `scan-state`。
        一次「启动」原本要发 9 条推送，其中 2 条是无人接收的死信——
        每条都要走一次 QWebChannel 序列化 + JSON.parse。
        """
        flags = self._mode_flags("is_running", MODE_TO_ATTR)
        for mode, running in flags.items():
            self.host.push({"type": "scan-state", "mode": mode, "running": running})

    def _push_regions(self):
        """推送各模式的区域状态。

        同上：聚合的 `regions` 事件无人订阅，只保留逐模式 `region-changed`。
        """
        flags = self._mode_flags("has_region")
        for mode, has_region in flags.items():
            self.host.push({"type": "region-changed", "mode": mode, "has_region": has_region})

    # ================= 内部工具 =================

    def _mode_flags(self, probe: str, attrs: dict = None) -> dict:
        """{页面模式: bool(探针)}，probe 可以是属性（is_running）或方法（has_region）。

        只对**已构造**的控制器取值——懒构造下没构造过就不可能正在扫描/已选区域，
        没必要为了拼一个 False 去把控制器造出来。
        """
        attrs = MODE_ATTRS if attrs is None else attrs
        app = getattr(self.host, "app", None)
        built = getattr(app, "_lazy", {}) if app is not None else {}
        out = {}
        for mode, attr in attrs.items():
            controller = built.get(attr)
            value = getattr(controller, probe, False) if controller is not None else False
            out[mode] = bool(value() if callable(value) else value)
        return out

    def _scan_controller(self, mode: str):
        attr = MODE_ATTRS.get(mode)
        return getattr(self.host.app, attr, None) if attr else None

    def _apply_tts_params(self, p: dict):
        """TTS 页的参数只对本页生效，不改全局配置。"""
        kwargs = {}
        if p.get("rate") is not None:
            kwargs["rate"] = int(p["rate"])
        if p.get("pitch") is not None:
            kwargs["pitch"] = int(p["pitch"])
        source = str(p.get("source") or "").strip()
        if source in ("sapi", "edge"):
            kwargs["backend"] = source
        voice = str(p.get("voice") or "").strip()
        if voice:
            if source == "edge":
                kwargs["edge_voice"] = voice
            else:
                kwargs["voice_name"] = voice
        if not kwargs:
            return
        try:
            self.host.app.tts_service.update_settings(**kwargs)
        except Exception as e:  # noqa: BLE001
            print(f"[TTS] 参数应用失败: {e}")

    # ---------- 导出 MP3 ----------

    def _page_volume(self) -> float:
        """TTS 页没有音量滑块，导出时沿用全局音量配置。"""
        try:
            return float(self.host.config.get("tts", "volume", default=1.0))
        except Exception:
            return 1.0

    def _tts_export_worker(self, params: dict):
        """后台线程：合成 → 编码 → 落盘，过程与结果都推给前端。"""
        from qt_web.tts_export import export_mp3

        def progress(ratio, label):
            self.host.push({"type": "tts-progress", "ratio": float(ratio), "text": label})

        try:
            result = export_mp3(progress=progress, **params)
        except Exception as e:  # noqa: BLE001
            result = {"ok": False, "error": str(e)}

        if result.get("ok"):
            self.host.push(
                {
                    "type": "tts-export-done",
                    "ok": True,
                    "path": result.get("path", ""),
                    "size": result.get("size", 0),
                }
            )
        else:
            self.host.push(
                {"type": "tts-export-done", "ok": False, "error": result.get("error") or "导出失败"}
            )


def _keep_hotwords(target: dict, current: dict, only_if_missing: bool = False) -> dict:
    """导入 / 恢复默认时保留当前热词。

    热词没有前端编辑入口，一旦被覆盖就只能手改 YAML；除非导入文件
    自己带了 asr.hotwords，否则沿用当前词表。
    """
    current_asr = current.get('asr') if isinstance(current, dict) else None
    hotwords = current_asr.get('hotwords') if isinstance(current_asr, dict) else None
    if not hotwords:
        return target
    asr = target.get('asr')
    if not isinstance(asr, dict):
        asr = {}
        target['asr'] = asr
    if only_if_missing and 'hotwords' in asr:
        return target
    asr['hotwords'] = copy.deepcopy(hotwords)
    return target
