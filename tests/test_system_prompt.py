"""system_prompt 模块测试 — 单一数据源一致性"""

from pathlib import Path

from backend.system_prompt import (
    DEFAULT_PAREN,
    DEFAULT_STAGE,
    DEFAULT_SYSTEM_PROMPT_MODE,
    MODE_LABELS,
    PAREN_LABELS,
    PAREN_OPTIONS,
    PROMPT_FILE_BY_MODE,
    PROMPT_MODULES_FILE,
    PROMPT_STAGES,
    STAGE_LABELS,
    SYSTEM_PROMPT_MODES,
    assemble_system_prompt,
    get_prompt_file,
    is_valid_mode,
    is_valid_paren,
    is_valid_stage,
)


def test_default_mode_is_valid():
    """默认模式必须存在于模式列表"""
    assert DEFAULT_SYSTEM_PROMPT_MODE in SYSTEM_PROMPT_MODES


def test_every_mode_has_label():
    """每个模式都有展示名（前端渲染依赖 labels）"""
    for mode in SYSTEM_PROMPT_MODES:
        assert mode in MODE_LABELS, f"模式 {mode} 缺少展示名"


def test_is_valid_mode():
    assert is_valid_mode("zh")
    assert is_valid_mode("ja")
    assert not is_valid_mode("custom")
    assert not is_valid_mode("fr")
    assert not is_valid_mode("")


def test_prompt_file_mapping():
    """受支持的模式应映射到提示词模板；无映射的模式返回 None"""
    assert get_prompt_file("zh") == "llm/template_zh.md"
    assert get_prompt_file("ja") == "llm/template_ja.md"
    assert get_prompt_file("en") is None
    assert get_prompt_file("unknown") is None


def test_prompt_files_exist():
    """映射的提示词文件必须真实存在（防止新增模式后提示词缺失）"""
    root = Path(__file__).resolve().parent.parent
    for mode, rel in PROMPT_FILE_BY_MODE.items():
        assert (root / "prompts" / rel).is_file(), f"提示词文件缺失: {rel}"


def test_default_paren_and_stage_valid():
    """默认括号描写与交往阶段必须存在于各自的选项列表"""
    assert DEFAULT_PAREN in PAREN_OPTIONS
    assert DEFAULT_STAGE in PROMPT_STAGES


def test_paren_stage_validators():
    assert is_valid_paren("on")
    assert is_valid_paren("off")
    assert not is_valid_paren("yes")
    assert not is_valid_paren("")
    for stage in PROMPT_STAGES:
        assert is_valid_stage(stage), f"阶段 {stage} 应有效"
    assert not is_valid_stage("bogus")
    assert not is_valid_stage("")


def test_stage_and_paren_labels_complete():
    """每个选项都有展示名（前端渲染依赖 labels）"""
    for opt in PAREN_OPTIONS:
        assert opt in PAREN_LABELS, f"括号选项 {opt} 缺少展示名"
    for stage in PROMPT_STAGES:
        assert stage in STAGE_LABELS, f"阶段 {stage} 缺少展示名"


def test_stages_ordered_by_relationship_progress():
    """阶段顺序 = 交往发展顺序（暗恋 → 刚成为恋人 → 热恋 → 长相厮守）"""
    assert PROMPT_STAGES == ("crush", "new_lovers", "dating", "long_term")


# ========== 组装器测试（fake reader，无文件系统、无 FastAPI） ==========


class FakeReader:
    """记录所有请求的文件名，并按构造提供的映射返回内容"""

    def __init__(self, files: dict[str, str]):
        self.files = dict(files)
        self.requested: list[str] = []

    def __call__(self, name: str) -> str:
        self.requested.append(name)
        return self.files.get(name, "")


def _make_registry_json() -> str:
    """构造一个与真实 prompt_modules.json 结构一致的注册表"""
    return """{
      "modules": {
        "paren": {
          "on": {"ja": "llm/modules/paren/on_ja.md", "zh": "llm/modules/paren/on_zh.md"},
          "off": {"ja": "llm/modules/paren/off_ja.md", "zh": "llm/modules/paren/off_zh.md"}
        },
        "stage": {
          "new_lovers": {"ja": "llm/modules/stage/new_lovers_ja.md", "zh": "llm/modules/stage/new_lovers_zh.md"},
          "dating": {"ja": "llm/modules/stage/dating_ja.md", "zh": "llm/modules/stage/dating_zh.md"},
          "long_term": {"ja": "llm/modules/stage/long_term_ja.md", "zh": "llm/modules/stage/long_term_zh.md"},
          "crush": {"ja": "llm/modules/stage/crush_ja.md", "zh": "llm/modules/stage/crush_zh.md"}
        },
        "relation": {
          "new_lovers": {"ja": "llm/modules/relation/new_lovers_ja.md", "zh": "llm/modules/relation/new_lovers_zh.md"},
          "dating": {"ja": "llm/modules/relation/dating_ja.md", "zh": "llm/modules/relation/dating_zh.md"},
          "long_term": {"ja": "llm/modules/relation/long_term_ja.md", "zh": "llm/modules/relation/long_term_zh.md"},
          "crush": {"ja": "llm/modules/relation/crush_ja.md", "zh": "llm/modules/relation/crush_zh.md"}
        }
      }
    }"""


TEMPLATE = "\n".join(
    [
        "## ３．口癖",
        "{{STAGE_SECTION}}",
        "## ７．振る舞い",
        "{{PAREN_SECTION}}",
        "{{RELATION_RULE}}",
        "## ９．禁忌",
    ]
)

# 用于标记各模块内容的假内容
_FILES = {
    "llm/template_zh.md": TEMPLATE,
    "llm/prompt_modules.json": _make_registry_json(),
    "llm/modules/stage/new_lovers_zh.md": "## 四、刚成为恋人的气氛",
    "llm/modules/stage/dating_zh.md": "## 四、热恋期的气氛",
    "llm/modules/stage/crush_zh.md": "## 四、暗恋的气氛",
    "llm/modules/paren/on_zh.md": "[括号描写-开]",
    "llm/modules/paren/off_zh.md": "[括号描写-关]",
    "llm/modules/relation/dating_zh.md": "## 八、关系铁律(dating)",
    "llm/modules/relation/crush_zh.md": "## 八、关系铁律(crush)",
}


def test_assemble_replaces_all_placeholders():
    reader = FakeReader(_FILES)
    result = assemble_system_prompt("zh", paren="on", stage="new_lovers", read_file=reader)
    assert "{{" not in result
    assert "## 四、刚成为恋人的气氛" in result
    assert "[括号描写-开]" in result
    # relation 镜像 stage=new_lovers：此测试 files 未提供 new_lovers 的 relation 内容 → 返回 ""，占位符被移除
    assert "{{RELATION_RULE}}" not in result


def test_assemble_relation_mirrors_stage():
    reader = FakeReader(_FILES)
    assemble_system_prompt("zh", paren="on", stage="dating", read_file=reader)
    assert "llm/modules/relation/dating_zh.md" in reader.requested
    assert "llm/modules/stage/dating_zh.md" in reader.requested
    assert "llm/modules/relation/crush_zh.md" not in reader.requested


def test_assemble_registry_paths_are_llm_relative():
    reader = FakeReader(_FILES)
    assemble_system_prompt("zh", paren="on", stage="new_lovers", read_file=reader)
    module_paths = [p for p in reader.requested if p.startswith("llm/modules/")]
    assert module_paths, "应请求至少一个模块文件"
    assert all(p.startswith("llm/modules/") for p in module_paths), f"模块路径必须以 llm/modules/ 开头: {module_paths}"


def test_assemble_missing_module_removes_placeholder():
    # 缺 stage 模块内容 → 对应占位符消失，其余正常
    files = dict(_FILES)
    files.pop("llm/modules/stage/new_lovers_zh.md", None)
    reader = FakeReader(files)
    result = assemble_system_prompt("zh", paren="on", stage="new_lovers", read_file=reader)
    assert "{{STAGE_SECTION}}" not in result
    assert "{{PAREN_SECTION}}" not in result


def test_assemble_invalid_option_falls_back_to_default():
    reader = FakeReader(_FILES)
    result = assemble_system_prompt("zh", paren="weird", stage="bogus", read_file=reader)
    # stage 回退到默认 new_lovers
    assert "## 四、刚成为恋人的气氛" in result
    # paren 回退到默认 on
    assert "[括号描写-开]" in result


def test_assemble_unknown_mode_returns_empty():
    reader = FakeReader(_FILES)
    assert assemble_system_prompt("en", read_file=reader) == ""
    assert assemble_system_prompt("fr", read_file=reader) == ""


def test_assemble_missing_template_returns_empty():
    reader = FakeReader({})
    assert assemble_system_prompt("zh", read_file=reader) == ""


def test_module_registry_files_exist():
    """注册表内所有模块文件必须真实存在（防止路径 bug 回归）"""
    import json

    root = Path(__file__).resolve().parent.parent
    registry_path = root / "prompts" / PROMPT_MODULES_FILE
    with open(registry_path, encoding="utf-8") as f:
        registry = json.load(f)

    paths = _collect_module_paths(registry)
    assert paths, "注册表应至少含一个模块路径"
    for rel in paths:
        assert (root / "prompts" / rel).is_file(), f"模块文件缺失: {rel}"


def _collect_module_paths(registry: dict) -> list[str]:
    """收集注册表里所有 {ja, zh} 叶子路径"""
    paths: list[str] = []
    for category in registry.get("modules", {}).values():
        for lang_map in category.values():
            for path in lang_map.values():
                if isinstance(path, str):
                    paths.append(path)
    return paths
