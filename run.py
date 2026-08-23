#!/usr/bin/env python3
"""AI Natsume — 一键启动脚本

用法:
    python run.py                      # 使用当前目录下的 config.yaml
    python run.py --config /path/to/config.yaml   # 指定配置文件
    python run.py --help               # 查看帮助

支持的环境变量:
    NATSUME_CONFIG_PATH                # 配置文件路径（优先级低于 --config）
    所有 NATSUME_* 环境变量             # 覆盖 config.yaml 中的对应字段
"""

import os
import sys

# 确保项目根目录在 Python 路径中（开发环境用）
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(PROJECT_ROOT)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def main():
    parser = __import__("backend.launcher", fromlist=["create_parser"]).create_parser(
        description="AI Natsume - 四季夏目，桌宠伴侣",
    )
    args = parser.parse_args()

    from backend.launcher import main as launch

    launch(args)


if __name__ == "__main__":
    main()
