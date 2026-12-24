"""用系统 WebView2 在窗口里显示本地试题 HTML。"""

from __future__ import annotations

import ctypes
from ctypes import HRESULT, POINTER, c_void_p, wintypes
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QWidget

from core.app_paths import app_dir, bundle_dir

_KEEP: list[object] = []


def _sdk_file(name: str) -> Path | None:
    for root in (bundle_dir(), app_dir()):
        path = root / "third_party" / "webview2" / name
        if path.is_file():
            return path
    return None


class ExamBrowser(QWidget):
    """把本地 HTML 嵌进当前控件。页面里的样式和按钮都会保留。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self._pending: Path | None = None
        self._controller = None
        self._webview = None
        self._starting = False
        self._handlers: list[object] = []

    def load_file(self, path: Path) -> None:
        self._pending = path
        if self._webview is not None:
            self._navigate(path)
            return
        if self.isVisible():
            self._ensure()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._ensure()
        self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def closeEvent(self, event) -> None:
        self._close_view()
        super().closeEvent(event)

    def _ensure(self) -> None:
        if self._starting or self._controller is not None:
            return
        loader_path = _sdk_file("WebView2Loader.dll")
        tlb_path = _sdk_file("WebView2.tlb")
        if loader_path is None or tlb_path is None:
            return
        self._starting = True
        try:
            import comtypes.client
        except ImportError:
            self._starting = False
            return

        comtypes.client.GetModule(str(tlb_path))
        import comtypes.gen.WebView2 as wv2

        loader = ctypes.WinDLL(str(loader_path))
        create_env = loader.CreateCoreWebView2EnvironmentWithOptions
        create_env.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            c_void_p,
            POINTER(wv2.ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler),
        ]
        create_env.restype = HRESULT
        browser = self

        class EnvironmentHandler(comtypes.COMObject):
            _com_interfaces_ = [wv2.ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler]

            def Invoke(self, errorCode, result):
                if errorCode or result is None:
                    browser._starting = False
                    return 0
                handler = ControllerHandler()
                browser._handlers.append(handler)
                _KEEP.append(handler)
                result.CreateCoreWebView2Controller(int(browser.winId()), handler)
                return 0

        class ControllerHandler(comtypes.COMObject):
            _com_interfaces_ = [wv2.ICoreWebView2CreateCoreWebView2ControllerCompletedHandler]

            def Invoke(self, errorCode, result):
                browser._starting = False
                if errorCode or result is None:
                    return 0
                browser._controller = result
                browser._controller.IsVisible = True
                browser._webview = result.CoreWebView2
                browser._fit()
                if browser._pending is not None:
                    browser._navigate(browser._pending)
                return 0

        handler = EnvironmentHandler()
        self._handlers.append(handler)
        _KEEP.append(handler)
        user_data = Path.home() / "AppData" / "Local" / "subtitle-player" / "webview2"
        user_data.mkdir(parents=True, exist_ok=True)
        create_env(None, str(user_data), None, handler)

    def _navigate(self, path: Path) -> None:
        if self._webview is None:
            return
        self._webview.Navigate(path.resolve().as_uri())

    def _fit(self) -> None:
        if self._controller is None:
            return
        scale = self.devicePixelRatioF()
        width = max(1, int(self.width() * scale))
        height = max(1, int(self.height() * scale))
        self._controller.Bounds = wintypes.RECT(0, 0, width, height)

    def _close_view(self) -> None:
        if self._controller is not None:
            self._controller.Close()
        self._controller = None
        self._webview = None
