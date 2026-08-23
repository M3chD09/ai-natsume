"""AI Natsume — 共享启动逻辑

合并 run.py 和 backend/__main__.py 的公共代码，避免重复。
两个入口点均可调用本模块的 run_app() 或 main() 来启动服务。
"""

import argparse
import logging
import os
import sys
import threading
import webbrowser
from datetime import datetime
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _get_config_filename() -> str:
    """获取配置文件名（避免模块级导入造成循环依赖）"""
    from backend.config import DEFAULT_CONFIG_FILENAME

    return DEFAULT_CONFIG_FILENAME


def find_config_path(cli_path: str | None = None) -> str | None:
    """按优先级查找 config.yaml 路径"""
    config_filename = _get_config_filename()

    # 1. CLI 参数
    if cli_path:
        resolved = Path(cli_path)
        if resolved.exists():
            return str(resolved)
        print(f"[Config] 指定的配置文件不存在: {cli_path}")

    # 2. 环境变量
    env_path = os.environ.get("NATSUME_CONFIG_PATH")
    if env_path:
        resolved = Path(env_path)
        if resolved.exists():
            return str(resolved)
        print(f"⚠️ NATSUME_CONFIG_PATH 指定的文件不存在: {env_path}")

    # 3. exe 所在目录（PyInstaller 打包场景）
    if getattr(sys, "frozen", False):
        exe_config = Path(sys.executable).parent / config_filename
        if exe_config.exists():
            return str(exe_config)

    # 4. 当前工作目录
    cwd_config = Path.cwd() / config_filename
    if cwd_config.exists():
        return str(cwd_config)

    return None


def _cleanup_old_logs(log_dir: str, keep: int = 10) -> None:
    """清理历史日志文件（每次启动新增一个 natsume_时间戳.log，需防无限堆积）。

    按修改时间保留最近 keep 个，其余删除；清理失败不影响启动。
    """
    try:
        logs = sorted(
            (p for p in Path(log_dir).glob("natsume_*.log") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in logs[keep:]:
            old.unlink(missing_ok=True)
    except OSError:
        pass


def setup_logging() -> None:
    """配置日志（stdout + 可选文件）"""
    from backend.config import config, get_data_dir

    log_handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]

    if config.logging.log_file:
        log_dir = os.path.join(get_data_dir(), "logs")
        os.makedirs(log_dir, exist_ok=True)
        _cleanup_old_logs(log_dir)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_path = os.path.join(log_dir, f"natsume_{timestamp}.log")
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        log_handlers.append(file_handler)
        print(f"[Config] 日志文件: {os.path.abspath(log_path)}")

    logging.basicConfig(
        level=getattr(logging, config.logging.level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        handlers=log_handlers,
        force=True,
    )


def load_configuration(cli_path: str | None = None) -> None:
    """查找并加载配置文件"""
    from backend.config import load_config_global

    config_path = find_config_path(cli_path)

    if config_path:
        load_config_global(config_path)
        print(f"[Config] 配置文件: {config_path}")
    else:
        load_config_global(None)  # 仅使用环境变量 + 默认值
        print("[Config] 未找到 config.yaml，使用默认配置 + 环境变量")
        print("[Config] 如需自定义配置，请通过网页设置页面或放置 config.yaml")

    # 加载运行时设置（settings.json 覆盖 config.yaml）
    try:
        from backend.settings import load_settings

        load_settings()  # 加载并应用到 config 对象
        print("[Config] 运行时设置已加载")
    except Exception as e:
        print(f"[Config] 运行时设置加载失败: {e}")


def ensure_data_dirs() -> None:
    """确保数据目录存在"""
    from backend.config import get_data_dir

    data_dir = get_data_dir()
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(os.path.join(data_dir, "images"), exist_ok=True)
    os.makedirs(os.path.join(data_dir, "logs"), exist_ok=True)


def print_banner() -> None:
    """打印启动信息"""
    from backend.config import config

    print("=" * 50)
    print("  AI Natsume - 启动中...")
    print("=" * 50)
    print(f"  LLM:    {config.llm.model_name} @ {config.llm.base_url}")
    print(f"  TTS:    {config.tts.type}")
    print(f"  图片:   {config.image.type}")
    print(f"  端口:   {config.server.host}:{config.server.port}")
    print("=" * 50)


def open_browser() -> None:
    """在浏览器中打开前端页面"""
    from backend.config import config

    url = f"http://{config.server.host}:{config.server.port}"
    webbrowser.open(url)


def run_server() -> None:
    """启动 FastAPI 服务器"""
    from backend.main import run

    run()


def main(args: argparse.Namespace | None = None) -> None:
    """完整的启动流程

    Args:
        args: 命令行参数（由 create_parser 解析），为 None 时自动解析
    """
    if args is None:
        parser = create_parser()
        args = parser.parse_args()

    load_configuration(args.config)
    setup_logging()
    ensure_data_dirs()

    # 应用 CLI 覆盖参数（在加载配置后）
    if args.port:
        from backend.config import config

        config.server.port = args.port

    print_banner()
    # 延迟 2 秒打开浏览器，等待服务器就绪
    if not args.no_browser:
        threading.Timer(2.0, open_browser).start()
    run_server()


def create_parser(description: str = "AI Natsume - 四季夏目，桌宠伴侣") -> argparse.ArgumentParser:
    """创建标准 CLI 参数解析器"""
    parser = argparse.ArgumentParser(
        description=description,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""支持的环境变量:
  所有 NATSUME_* 环境变量可覆盖 config.yaml 中的配置
  NATSUME_CONFIG_PATH 指定配置文件路径
        """,
    )
    parser.add_argument(
        "--config",
        "-c",
        type=str,
        default=None,
        help="配置文件路径（默认: 自动搜索 config.yaml）",
    )
    parser.add_argument(
        "--port",
        "-p",
        type=int,
        default=None,
        help="服务端口（覆盖 config.yaml 中的 server.port）",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="不自动打开浏览器（Electron 使用）",
    )
    return parser
