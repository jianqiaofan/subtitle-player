"""参数解析：把 argv 映射成 (module_key, files)。"""

from __future__ import annotations

from pathlib import Path

HOME_KEY = "home"

_LEGACY_FLAGS = {
    "--player": "player",
    "--transcribe": "transcribe",
    "--download": "download",
}


def parse_request(argv: list[str], known_keys: list[str] | None = None) -> tuple[str, list[Path]]:
    """返回 (module_key, files)。key 可为 "home"。

    支持的写法：
      (无参数)                      -> home
      --module <key> [files...]     -> <key>
      --player [files...]          -> player
      --transcribe [files...]      -> transcribe
      --download                   -> download
      --module listening            -> listening
    """
    known = set(known_keys or ["player", "download", "transcribe", "capture", "listening"])
    files: list[Path] = []
    module_args: list[str] = []
    for arg in argv:
        if arg.startswith("-"):
            module_args.append(arg)
            continue
        path = Path(arg)
        if path.is_file():
            files.append(path)
        else:
            module_args.append(arg)

    if "--module" in module_args:
        index = module_args.index("--module")
        if index + 1 >= len(module_args):
            raise ValueError("--module 缺少模块名")
        key = module_args[index + 1]
        if key not in known:
            raise ValueError(f"未知模块：{key}")
        return key, files

    for flag, key in _LEGACY_FLAGS.items():
        if flag in module_args:
            return key, files

    return HOME_KEY, files
