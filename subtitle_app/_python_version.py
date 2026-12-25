"""打印当前 Python 版本号，供 .bat 脚本读取。

放在独立文件里是因为 `for /f` 的命令用单引号定界，
而 Python 代码里的单引号会提前闭合定界符，导致 for/f 解析失败。
"""
from __future__ import annotations

import sys


if __name__ == "__main__":
    v = sys.version_info
    print(f"{v.major}.{v.minor}.{v.micro}")
