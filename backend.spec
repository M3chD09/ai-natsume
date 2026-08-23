# -*- mode: python ; coding: utf-8 -*-
"""AI Natsume — PyInstaller 打包规范

用法:
    uv run pyinstaller backend.spec

输出:
    dist/backend/ 目录（含 natsume-backend.exe 及所有依赖资源）

注意:
    - 打包前请确保已安装所有依赖: uv sync
    - 打包后运行: dist/backend/natsume-backend.exe
    - 用户可在首次启动后通过网页设置配置 API Key；敏感值由系统凭据存储管理
"""

import os
import sys
from pathlib import Path

# PyInstaller 执行 spec 时，工作目录为项目根目录
ROOT = Path.cwd()

# ========== 数据文件 ==========

# 前端静态文件（Vite 构建产物：HTML, JS, CSS, Live2D 模型；打包前需先 npm run build）
_frontend_files = []
for root, dirs, files in os.walk(str(ROOT / "dist" / "frontend")):
    for f in files:
        # 跳过 source map（pixi.min.js.map 4.5MB，仅 DevTools 调试用）
        if f.endswith(".map"):
            continue
        src = os.path.join(root, f)
        # PyInstaller datas 的 dest 是目录，不是文件路径
        rel_dir = os.path.relpath(root, str(ROOT))
        _frontend_files.append((src, rel_dir))

# 画图提示词模板
_prompt_files = []
for root, dirs, files in os.walk(str(ROOT / "prompts")):
    for f in files:
        src = os.path.join(root, f)
        # PyInstaller datas 的 dest 是目录，不是文件路径
        rel_dir = os.path.relpath(root, str(ROOT))
        _prompt_files.append((src, rel_dir))

# 所有数据文件
_datas = _frontend_files + _prompt_files

# ========== 隐式导入 ==========
# PyInstaller 无法自动检测动态导入的模块，需手动列出

_hidden_imports = [
    # 项目自身模块
    "backend",
    "backend.app_context",
    "backend.chat_service",
    "backend.config",
    "backend.database",
    "backend.main",
    "backend.launcher",
    "backend.prompts",
    "backend.routers",
    "backend.routers.chat",
    "backend.routers.image",
    "backend.routers.memory",
    "backend.routers.misc",
    "backend.routers.settings",
    "backend.security",
    "backend.settings",
    "backend.system_prompt",
    "backend.secrets",
    "keyring",
    "keyring.backends.Windows",
    "backend.tools",
    "backend.services",
    "backend.image",
    "backend.image.base",
    "backend.image.persist",
    "backend.image.trigger",
    "backend.image.storage",
    "backend.image.openai",
    "backend.llm",
    "backend.llm.base",
    "backend.llm.openai",
    "backend.llm.google",
    "backend.llm.tracker",
    "backend.memory",
    "backend.memory.store",
    "backend.memory.retriever",
    "backend.memory.extractor",
    "backend.memory.service",
    "backend.memory.protocol",
    "backend.tts",
    "backend.tts.base",
    "backend.tts.openai",
    # uvicorn 及其子模块（动态导入）
    "uvicorn",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.middleware",
    "uvicorn.middleware.asgi2",
    "uvicorn.middleware.wsgi",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    # httpx
    "httpx",
    # aiosqlite
    "aiosqlite",
    # openai
    "openai",
    "openai._base_client",
    # pydantic
    "pydantic",
]

# ========== 排除项 ==========
# 排除未使用的重型库，减少打包体积

_excludes = [
    "tkinter",
    "matplotlib",
    "numpy",
    "pandas",
    "PIL",
    "cv2",
    "scipy",
    "sympy",
    "notebook",
    "jupyter",
    "IPython",
    "setuptools",
    "pip",
    "wheel",
    "unittest",
    "pytest",
    "http.server",
    "xmlrpc",
    "tabnanny",
    "pdb",
    "profile",
    "pstats",
    "cProfile",
    "doctest",
    "test",
]

# ========== PyInstaller 配置 ==========

a = Analysis(
    [str(ROOT / "natsume_packaged.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=_datas,
    hiddenimports=_hidden_imports,
    hookspath=[],
    hooksconfig={},
    excludes=_excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    [],
    name="natsume-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,  # 开发调试保留控制台；如需发布隐藏窗口可改 False（由 Electron 以 windowsHide 拉起时不影响）
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    [],
    name="backend",
)