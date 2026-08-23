"""系统提示词辅助 — 读取 prompts/ 模板文件（带缓存）与组装有效系统提示词"""

import logging
import os

from backend.app_context import AppContext

logger = logging.getLogger(__name__)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROMPTS_DIR = os.path.join(PROJECT_ROOT, "prompts")

# 提示文件缓存，启动时按需加载，运行时不变
_prompt_cache: dict[str, str] = {}


def read_prompt_file(filename: str) -> str:
    """从 prompts/ 目录读取提示词文件（带缓存）"""
    if filename not in _prompt_cache:
        path = os.path.join(PROMPTS_DIR, filename)
        try:
            with open(path, encoding="utf-8") as f:
                _prompt_cache[filename] = f.read()
        except FileNotFoundError:
            logger.warning("提示词文件未找到: %s", path)
            _prompt_cache[filename] = ""
    return _prompt_cache[filename]


async def get_active_personality(ctx: AppContext) -> str:
    """根据当前模式与用户设置组装有效系统提示词"""
    from backend.system_prompt import (
        DEFAULT_PAREN,
        DEFAULT_STAGE,
        DEFAULT_SYSTEM_PROMPT_MODE,
        SETTING_KEY_MODE,
        SETTING_KEY_PAREN,
        SETTING_KEY_STAGE,
        assemble_system_prompt,
        get_prompt_file,
    )

    mode = await ctx.db.get_setting(SETTING_KEY_MODE, DEFAULT_SYSTEM_PROMPT_MODE)
    if get_prompt_file(mode) is None:
        return ""
    paren = await ctx.db.get_setting(SETTING_KEY_PAREN, DEFAULT_PAREN)
    stage = await ctx.db.get_setting(SETTING_KEY_STAGE, DEFAULT_STAGE)
    return assemble_system_prompt(mode, paren=paren, stage=stage, read_file=read_prompt_file)
