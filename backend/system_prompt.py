"""系统提示词模式 — 单一数据源

模式列表、默认模式、模式→提示词文件映射集中于此。
以后修改默认提示词语言，只需改 DEFAULT_SYSTEM_PROMPT_MODE 一处；
新增模式需在 SYSTEM_PROMPT_MODES、PROMPT_FILE_BY_MODE、MODE_LABELS 各加一项（并放置提示词文件）。

提示词为「模板 + 模块拼接」体系：
- template_*.md 含占位符 {{STAGE_SECTION}} / {{PAREN_SECTION}} / {{RELATION_RULE}}；
- prompt_modules.json 描述各模块文件路径（相对 prompts/ 目录）；
- assemble_system_prompt() 按用户设置（括号描写、交往阶段）替换占位符，拼出完整提示词。
"""

import json
import logging
from collections.abc import Callable

logger = logging.getLogger(__name__)

# 支持的提示词模式
SYSTEM_PROMPT_MODES: tuple[str, ...] = ("ja", "zh")

# 默认模式（决定全新用户首次对话使用哪种语言）
DEFAULT_SYSTEM_PROMPT_MODE: str = "zh"

# 模式 → 提示词文件名（相对 prompts/ 目录）
PROMPT_FILE_BY_MODE: dict[str, str] = {
    "ja": "llm/template_ja.md",
    "zh": "llm/template_zh.md",
}

# 模式 → 展示名（前端渲染 radio 按钮与确认消息使用）
MODE_LABELS: dict[str, str] = {
    "ja": "日本語",
    "zh": "中文",
}

# 括号描写（动作/心理用（）补写）选项
PAREN_OPTIONS: tuple[str, ...] = ("on", "off")
DEFAULT_PAREN: str = "on"
PAREN_LABELS: dict[str, str] = {
    "on": "开启",
    "off": "关闭",
}

# 交往阶段（顺序即前端渲染顺序 = 交往发展顺序：暗恋 → 刚成为恋人 → 热恋 → 长相厮守）
# 单个阶段同时驱动模板的 {{STAGE_SECTION}}（气氛）与 {{RELATION_RULE}}（关系铁律）
PROMPT_STAGES: tuple[str, ...] = ("crush", "new_lovers", "dating", "long_term")
DEFAULT_STAGE: str = "new_lovers"
STAGE_LABELS: dict[str, str] = {
    "crush": "暗恋期",
    "new_lovers": "刚成为恋人",
    "dating": "热恋期",
    "long_term": "长相厮守",
}

# 模块注册表文件（相对 prompts/ 目录）与模板占位符
PROMPT_MODULES_FILE: str = "llm/prompt_modules.json"
PLACEHOLDER_STAGE: str = "{{STAGE_SECTION}}"
PLACEHOLDER_PAREN: str = "{{PAREN_SECTION}}"
PLACEHOLDER_RELATION: str = "{{RELATION_RULE}}"

# 设置键名（存储于数据库 settings 表）
SETTING_KEY_MODE: str = "system_prompt_mode"
SETTING_KEY_PAREN: str = "system_prompt_paren"
SETTING_KEY_STAGE: str = "system_prompt_stage"


def is_valid_mode(mode: str) -> bool:
    """判断是否为受支持的模式"""
    return mode in SYSTEM_PROMPT_MODES


def is_valid_paren(paren: str) -> bool:
    """判断是否为受支持的括号描写选项"""
    return paren in PAREN_OPTIONS


def is_valid_stage(stage: str) -> bool:
    """判断是否为受支持的交往阶段"""
    return stage in PROMPT_STAGES


def get_prompt_file(mode: str) -> str | None:
    """返回模式对应的提示词文件名；无映射时返回 None"""
    return PROMPT_FILE_BY_MODE.get(mode)


def assemble_system_prompt(
    mode: str,
    *,
    paren: str = DEFAULT_PAREN,
    stage: str = DEFAULT_STAGE,
    read_file: Callable[[str], str],
) -> str:
    """组装完整系统提示词：模板 + 按用户选项替换模块。

    read_file 接收相对 prompts/ 的文件名并返回内容（缺失时返回 ""）。
    单个交往阶段同时驱动 {{STAGE_SECTION}} 与 {{RELATION_RULE}}；
    模块缺失或无效选项时回退默认 / 移除占位符，模板编号保持连续。
    """
    template_path = get_prompt_file(mode)
    if template_path is None:
        return ""
    template = read_file(template_path)
    if not template:
        return ""
    if not is_valid_paren(paren):
        paren = DEFAULT_PAREN
    if not is_valid_stage(stage):
        stage = DEFAULT_STAGE
    registry = _load_module_registry(read_file)
    content_by_placeholder = {
        PLACEHOLDER_STAGE: _resolve_module(registry, "stage", stage, mode, read_file),
        PLACEHOLDER_PAREN: _resolve_module(registry, "paren", paren, mode, read_file),
        PLACEHOLDER_RELATION: _resolve_module(registry, "relation", stage, mode, read_file),
    }
    for placeholder, content in content_by_placeholder.items():
        template = template.replace(placeholder, content)
    return template


def _load_module_registry(read_file: Callable[[str], str]) -> dict:
    """加载模块注册表 JSON；解析失败时返回空 dict"""
    raw = read_file(PROMPT_MODULES_FILE)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("提示词模块注册表解析失败: %s", PROMPT_MODULES_FILE)
        return {}
    return data if isinstance(data, dict) else {}


def _resolve_module(
    registry: dict,
    category: str,
    key: str,
    lang: str,
    read_file: Callable[[str], str],
) -> str:
    """从注册表解析模块文件并读取内容；缺失时返回 ""（占位符被移除）"""
    try:
        path = registry["modules"][category][key][lang]
    except (KeyError, TypeError):
        logger.warning("提示词模块缺失: %s / %s / %s", category, key, lang)
        return ""
    return read_file(path)
