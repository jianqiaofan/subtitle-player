"""报告 pywhispercpp 的推理后端（CUDA / CPU）。

供「安装依赖.bat」调用，避免在 .bat 里处理多层引号转义。
退出码：0=CUDA, 1=CPU, 2=未安装。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def main() -> int:
    if importlib.util.find_spec("pywhispercpp") is None:
        print("NOT_INSTALLED")
        return 2

    import site

    roots = site.getsitepackages() + [site.getusersitepackages()]
    dlls = [f.name for r in roots for f in Path(r).glob("ggml*.dll")]
    backend = "CUDA" if any("cuda" in n.lower() for n in dlls) else "CPU"
    print(backend)
    return 0 if backend == "CUDA" else 1


if __name__ == "__main__":
    sys.exit(main())
