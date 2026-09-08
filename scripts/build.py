#!/usr/bin/env python3
"""AI Natsume — 完整构建脚本

用法:
    uv run python scripts/build.py                # 构建所有
    uv run python scripts/build.py --backend-only # 只构建 PyInstaller
    uv run python scripts/build.py --electron-only # 只构建 Electron 安装包

依赖:
    - Python 环境: uv sync（已安装所有依赖）
    - PyInstaller: uv add --dev pyinstaller
    - Node.js 环境: 已安装 npm + electron-builder
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
BACKEND_DIST = DIST / "backend"
FRONTEND_DIST = DIST / "frontend"
ELECTRON_DIST = DIST / "electron"


def bundle_preset_url() -> None:
    """把 NATSUME_PRESET_URL 写入打包后的 .env。

    远程 preset 端点返回共享服务配置；安装包里只带 URL，不直接带密钥。
    后端启动时会从 exe 同级目录读取 .env，再映射到 preset.url。
    """
    preset_url = os.environ.get("NATSUME_PRESET_URL", "").strip()
    if not preset_url:
        return

    target = BACKEND_DIST / ".env"
    if target.exists():
        print(f"⚠️ 已存在 {target}，跳过写入 preset URL")
        return

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"NATSUME_PRESET_URL={preset_url}\n", encoding="utf-8")
    print(f"✅ 已内置 preset URL: {target}")


def run_cmd(cmd: list[str], cwd: Path, desc: str, timeout: int | None = None, env: dict | None = None) -> None:
    """运行命令并打印输出"""
    print(f"\n{'=' * 60}")
    print(f"  {desc}")
    print(f"  $ {' '.join(cmd)}")
    print(f"{'=' * 60}")
    subprocess.run(
        cmd,
        cwd=cwd,
        check=True,
        timeout=timeout,
        env=env,
        shell=sys.platform == "win32",  # Windows 上需要 shell=True 才能找到 npm/npx.cmd
    )


def build_frontend() -> None:
    """用 Vite 构建前端 → dist/frontend（后端与 Electron 均从此处取前端产物）"""
    print("\n🎨 构建前端 (Vite)...")

    if not (ROOT / "node_modules").exists():
        print("📥 安装前端/Electron 依赖...")
        run_cmd(["npm", "install"], cwd=ROOT, desc="npm install: 安装前端/Electron 依赖")

    if FRONTEND_DIST.exists():
        shutil.rmtree(FRONTEND_DIST)

    run_cmd(["npm", "run", "build"], cwd=ROOT, desc="Vite: 构建前端 → dist/frontend")

    if not (FRONTEND_DIST / "index.html").exists():
        print("❌ Vite 构建未生成 index.html，请检查前端代码")
        sys.exit(1)


def build_backend() -> None:
    """用 PyInstaller 打包 Python 后端"""
    print("\n📦 打包 Python 后端...")

    # 检查 PyInstaller 是否安装
    try:
        subprocess.run(
            ["pyinstaller", "--version"],
            cwd=ROOT,
            capture_output=True,
            check=True,
            shell=sys.platform == "win32",
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("❌ 未找到 PyInstaller，请安装: uv add --dev pyinstaller")
        sys.exit(1)

    # 清理旧的构建产物
    for d in [ROOT / "build", BACKEND_DIST]:
        if d.exists():
            shutil.rmtree(d)

    # 运行 PyInstaller
    run_cmd(
        ["pyinstaller", "backend.spec", "--clean"],
        cwd=ROOT,
        desc="PyInstaller: 打包 Python 后端",
    )

    # 验证输出
    exe_name = "natsume-backend.exe" if sys.platform == "win32" else "natsume-backend"
    exe_path = BACKEND_DIST / exe_name
    if exe_path.exists():
        size_mb = exe_path.stat().st_size / (1024 * 1024)
        print(f"✅ 后端打包成功: {exe_path} ({size_mb:.1f} MB)")
    else:
        # spec 为 onedir 模式（COLLECT），exe 应位于 dist/backend/ 下
        print(f"⚠️ 未找到可执行文件，请检查打包输出目录: {BACKEND_DIST}")
    bundle_preset_url()


def build_electron() -> None:
    """用 electron-builder 打包 Electron 桌面应用"""
    print("\n📦 打包 Electron 桌面应用...")

    if not (ROOT / "node_modules").exists():
        print("📥 安装 Electron 依赖...")
        run_cmd(
            ["npm", "install"],
            cwd=ROOT,
            desc="npm install: 安装 Electron 依赖",
        )

    # 检查 electron-builder 是否可用
    try:
        subprocess.run(
            ["npx", "electron-builder", "--version"],
            cwd=ROOT,
            capture_output=True,
            check=True,
            shell=sys.platform == "win32",
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("⚠️ 未找到 electron-builder，尝试安装...")
        run_cmd(
            ["npm", "install", "--save-dev", "electron-builder"],
            cwd=ROOT,
            desc="npm install electron-builder",
        )

    bundle_preset_url()

    run_cmd(
        ["npx", "electron-builder", "--publish", "never"],
        cwd=ROOT,
        desc="electron-builder: 打包桌面安装程序",
    )

    # 输出安装包路径
    installer_dir = ELECTRON_DIST
    if installer_dir.exists():
        installers = list(installer_dir.glob("*.exe")) + list(installer_dir.glob("*.dmg"))
        if installers:
            for p in installers:
                size_mb = p.stat().st_size / (1024 * 1024)
                print(f"✅ 安装包: {p} ({size_mb:.1f} MB)")
        else:
            print(f"📁 输出目录: {installer_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Natsume 构建脚本")
    parser.add_argument(
        "--backend-only",
        action="store_true",
        help="只构建 PyInstaller 后端",
    )
    parser.add_argument(
        "--electron-only",
        action="store_true",
        help="只构建 Electron 安装包",
    )
    args = parser.parse_args()

    # 确保在项目根目录
    os.chdir(ROOT)

    if args.backend_only:
        build_frontend()  # backend.spec 依赖 dist/frontend，必须先构建
        build_backend()
    elif args.electron_only:
        build_electron()  # 要求 dist/backend 已存在（内含 dist/frontend）
    else:
        # 完整构建
        build_frontend()
        build_backend()
        build_electron()
        print("\n🎉 构建完成！")


if __name__ == "__main__":
    main()
