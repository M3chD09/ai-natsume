"""AI Natsume — CLI 入口点

支持:
    python -m backend          # 启动服务
    python -m backend --help   # 查看帮助
    natsume                    # 安装后通过 CLI 命令启动
"""

import os
import sys
from pathlib import Path


def main():
    """CLI 主入口"""
    # 确保项目根目录在 Python 路径中
    project_root = Path(__file__).resolve().parent.parent
    os.chdir(str(project_root))
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    from backend.launcher import create_parser
    from backend.launcher import main as launch

    parser = create_parser()
    args = parser.parse_args()
    launch(args)


if __name__ == "__main__":
    main()
