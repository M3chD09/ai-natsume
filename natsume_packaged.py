#!/usr/bin/env python3
"""AI Natsume — PyInstaller 打包专用入口

在 PyInstaller 打包环境中，资源文件解压到 sys._MEIPASS 目录。
本脚本确保工作目录正确切换，相对路径（./dist/frontend、./data/ 等）正常解析。

用法（开发环境测试）:
    python natsume_packaged.py
    python natsume_packaged.py --config /path/to/config.yaml

用法（PyInstaller 打包后）:
    natsume-backend.exe
    natsume-backend.exe --config config.yaml
"""

import os
import sys


def main():
    """PyInstaller 打包入口"""
    # 在 PyInstaller 打包环境中，资源文件在 sys._MEIPASS 下
    # 在开发环境中，以脚本所在目录为基准
    if getattr(sys, "frozen", False):
        base_dir = sys._MEIPASS
    else:
        base_dir = os.path.dirname(os.path.abspath(__file__))

    # 切换工作目录，确保相对路径（./dist/frontend、./data/、./config.yaml）正确解析
    os.chdir(base_dir)

    # 确保项目根目录在 Python 路径中
    if base_dir not in sys.path:
        sys.path.insert(0, base_dir)

    # 导入启动逻辑
    from backend.launcher import create_parser
    from backend.launcher import main as launch

    parser = create_parser()
    args = parser.parse_args()
    launch(args)


if __name__ == "__main__":
    main()
