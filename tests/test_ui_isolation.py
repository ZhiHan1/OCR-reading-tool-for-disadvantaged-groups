"""两套 UI 的导入隔离守门（P2）。

仓库里现在有两条并行界面栈：

- 老界面 ``qt_web/``：``QWebEngineView`` + ``QWebChannel`` + HTML/JS；
- 新界面 ``qt_qml/``：``QQmlApplicationEngine`` + ``.qml``。

两套栈同时装进一个进程会互相拖累（WebEngine 的 Chromium 初始化、QML 的
scene graph、各自的 GL 上下文）。所以用静态导入检查把边界钉死：

1. ``core/`` 与 ``controllers/`` 不得导入任何 Qt 绑定
   （``PySide6`` / ``PyQt5`` / ``PyQt6``，含 ``PySide6.QtCore`` 等子模块）；
2. ``qt_qml/`` 不得导入 ``PySide6.QtWebEngine*`` / ``PySide6.QtWebChannel``；
3. ``qt_web/`` 不得导入 ``PySide6.QtQml`` / ``PySide6.QtQuick`` /
   ``PySide6.QtQuickControls2``。

扫描方式：``ast`` 遍历全仓 ``.py``，**顶层与函数内 import 都算**
（``qt_web/main.py`` 就有函数内的 ``import PySide6.QtWebChannel``）。
注释和文档字符串里提到模块名不算——这是刻意的，``qt_qml/main.py`` 的
docstring 里就写了「不导入 QtWebEngine」。
构建产物目录（``dist/`` ``build/`` ``.cache/`` ``__pycache__/``）与
``prototype/`` 不在扫描范围。

运行：py -3.14 -m unittest tests.test_ui_isolation -v
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: 不参与扫描的目录（构建产物 / 运行时缓存 / 探索性原型）。
EXCLUDED_DIRS = {
    "prototype", "dist", "build", ".cache", "__pycache__",
    "logs", "models", "模型", ".git", "node_modules",
}

#: 顶层包/目录 → 该目录禁止导入的模块。
#: 匹配规则：模块名完全相等，或以 ``<禁止项>.`` 开头。
RULES = {
    "core": (
        "PySide6", "PyQt5", "PyQt6",
    ),
    "controllers": (
        "PySide6", "PyQt5", "PyQt6",
    ),
    "qt_qml": (
        "PySide6.QtWebEngine",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineQuick",
        "PySide6.QtWebChannel",
    ),
    "qt_web": (
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtQuickControls2",
    ),
}

#: 规则目录必须真实存在并扫到文件，否则断言等于没测。
MIN_FILES_PER_RULE = 2


def _iter_sources():
    """产出 ``(相对路径, 源码)``；跳过构建产物与 prototype/。"""
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT)
        if any(part in EXCLUDED_DIRS for part in rel.parts[:-1]):
            continue
        yield rel, path.read_text(encoding="utf-8")


def _imported_modules(source):
    """``ast`` 提取所有 import 目标（顶层 + 函数内），返回 ``[(模块名, 行号)]``。"""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((alias.name, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            # 相对导入（level > 0）只保留模块尾巴：包名由调用方上下文决定，
            # 这里只需要判断是否碰到第三方 Qt 模块。
            found.append((node.module or "", node.lineno))
    return found


def _forbidden_for(rel):
    """按顶层目录取禁止清单；不在规则内返回 ``None``。"""
    top = rel.parts[0] if len(rel.parts) > 1 else ""
    return RULES.get(top)


def _is_forbidden(module, forbidden):
    return any(module == bad or module.startswith(bad + ".") for bad in forbidden)


def scan_sources(sources):
    """扫一个 ``{相对路径字符串: 源码}`` 映射，返回违规描述列表。"""
    violations = []
    for rel_str, source in sources.items():
        rel = Path(rel_str)
        forbidden = _forbidden_for(rel)
        if not forbidden:
            continue
        for module, lineno in _imported_modules(source):
            if module and _is_forbidden(module, forbidden):
                violations.append(
                    "{0}:{1} 导入了 {2}（该目录禁止 {3}）".format(
                        rel_str.replace("\\", "/"), lineno, module,
                        "/".join(forbidden),
                    )
                )
    return violations


class ImportIsolationTest(unittest.TestCase):
    """守门：按目录硬隔离两套 UI 栈。"""

    @classmethod
    def setUpClass(cls):
        cls.sources = {str(rel): src for rel, src in _iter_sources()}

    def test_repository_has_no_cross_stack_imports(self):
        violations = scan_sources(self.sources)
        self.assertEqual(violations, [], "\n".join(violations))

    def test_rules_cover_real_files(self):
        """规则目录必须扫到足够多的文件，防止路径改名后静默失效。"""
        counts = {top: 0 for top in RULES}
        for rel_str in self.sources:
            top = Path(rel_str).parts[0]
            if top in counts:
                counts[top] += 1
        for top, count in counts.items():
            self.assertGreaterEqual(
                count, MIN_FILES_PER_RULE,
                f"{top}/ 只扫到 {count} 个 .py，规则可能已失效",
            )

    def test_prototype_is_not_scanned(self):
        for rel_str in self.sources:
            self.assertNotIn("prototype", Path(rel_str).parts)

    def test_detects_core_qt_import(self):
        violations = scan_sources({
            "core/fake.py": "def f():\n    from PySide6.QtCore import QTimer\n",
        })
        self.assertEqual(len(violations), 1)
        self.assertIn("PySide6.QtCore", violations[0])

    def test_detects_qml_webengine_import(self):
        violations = scan_sources({
            "qt_qml/fake.py": "import PySide6.QtWebEngineWidgets\n",
        })
        self.assertEqual(len(violations), 1)
        self.assertIn("QtWebEngineWidgets", violations[0])

    def test_detects_web_qml_import(self):
        violations = scan_sources({
            "qt_web/fake.py": "def f():\n    from PySide6.QtQuickControls2 import QQuickStyle\n",
        })
        self.assertEqual(len(violations), 1)
        self.assertIn("QtQuickControls2", violations[0])

    def test_ignores_mentions_in_comments_and_docstrings(self):
        source = '"""不导入 PySide6.QtQml，避免混淆。"""\n# import PySide6.QtWebChannel\nX = 1\n'
        self.assertEqual(scan_sources({"qt_qml/fake.py": source}), [])

    def test_ignores_files_outside_rule_directories(self):
        self.assertEqual(
            scan_sources({"tools/fake.py": "import PySide6.QtWebEngineWidgets\n"}),
            [],
        )


if __name__ == "__main__":
    unittest.main()
