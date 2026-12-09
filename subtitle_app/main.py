import os
import sys
from pathlib import Path

# Must be set before importing QtMultimedia: FFmpeg + HW decode (D3D11VA on Windows).
os.environ.setdefault("QT_MEDIA_BACKEND", "ffmpeg")

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from core.app_paths import app_dir, bundle_dir, is_frozen

ROOT = bundle_dir() if is_frozen() else _SCRIPT_DIR
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.console_window import install_console_host, reveal_console_and_wait
from core.launch_args import HOME_KEY, parse_request
from modules import REGISTRY, launch_context


def _console_title(key: str) -> str:
    if key == HOME_KEY:
        return "字幕播放器 - 后台"
    return REGISTRY.get(key).info.console_title


def _configure_qt():
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtWidgets import QApplication

    # Prefer exact device-pixel sizing to reduce soft scaling of video frames.
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("字幕播放器")
    return app


def main() -> int:
    try:
        key, files = parse_request(sys.argv[1:], REGISTRY.keys())
    except ValueError as exc:
        install_console_host(title="字幕播放器 - 后台")
        print(f"{exc}", file=sys.stderr)
        print("可用模块：" + ", ".join(REGISTRY.keys()), file=sys.stderr)
        reveal_console_and_wait()
        return 2

    install_console_host(title=_console_title(key))

    ctx = launch_context(files)
    if key != HOME_KEY:
        result = REGISTRY.get(key).run_standalone(ctx)
        if result is not None:
            return result

    try:
        app = _configure_qt()
    except ModuleNotFoundError as exc:
        if exc.name == "PyQt6":
            print(
                "未找到 PyQt6。升级 Python 后需要为当前版本重新安装依赖。\n"
                "请在本目录运行「安装依赖.bat」，或执行：\n"
                "  py -3 -m pip install -r requirements.txt\n"
                f"当前解释器：{sys.executable} ({sys.version.split()[0]})",
                file=sys.stderr,
            )
            reveal_console_and_wait()
            raise SystemExit(1) from exc
        reveal_console_and_wait()
        raise

    if key == HOME_KEY:
        from gui.home_window import HomeWindow

        window = HomeWindow()
    else:
        window = REGISTRY.get(key).create_window(ctx)

    window.show()
    return app.exec()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:
        import traceback

        traceback.print_exc()
        reveal_console_and_wait()
        raise SystemExit(1)
