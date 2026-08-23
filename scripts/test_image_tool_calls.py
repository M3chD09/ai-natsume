"""测试当前 LLM 配置能否正确调用 generate_image 工具

验证 LLM 对画图工具调用的两个能力：
1. 根据对话情境选择正确的场景类型（school / cafe）
2. 在用户指定细节时，正确使用 custom_prompt 参数

用法:
    uv run python scripts/test_image_tool_calls.py
    uv run python scripts/test_image_tool_calls.py -v   # 详细模式（显示 LLM 回复文本）
    uv run python scripts/test_image_tool_calls.py -c config.yaml  # 指定配置文件
"""

import argparse
import asyncio
import sys
import time
from pathlib import Path

# 确保项目根目录在 Python 路径中
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import config, load_config_global
from backend.llm import create_llm
from backend.tools import GENERATE_IMAGE_TOOL
from scripts.helpers import print_header, print_result
from scripts.helpers import truncate as _truncate

# ========== 测试用例 ==========
# (expected_scene, user_message, scenario, 期望有 custom_prompt, system_prompt)
TEST_CASES = [
    (
        None,  # 不验证具体场景，只要触发了就算通过
        "给我拍张照片看看",
        "通用拍照请求",
        False,
        'You are Shiki Natsume, a university student who works part-time at a café called "Kissa Stella". '
        "You have long black hair and purple eyes, and appear cool but are actually a bit shy. "
        "Reply in Chinese naturally. Use the generate_image tool to share photos when appropriate.",
    ),
    (
        "school",
        "你今天在学校过得怎么样？",
        "主动询问学校生活 - 应触发 school",
        False,
        'You are Shiki Natsume, a university student who works part-time at a café called "Kissa Stella". '
        "You have long black hair and purple eyes. Reply in Chinese naturally. "
        "Use the generate_image tool to share photos when appropriate.",
    ),
    (
        "cafe",
        "给我看看你工作的咖啡馆吧",
        "询问咖啡馆 - 应触发 cafe",
        False,
        'You are Shiki Natsume, a university student who works part-time at a café called "Kissa Stella". '
        "You have long black hair and purple eyes. Reply in Chinese naturally. "
        "Use the generate_image tool to share photos when appropriate.",
    ),
    (
        "school",
        "放学后你在做什么呢？",
        "询问放学后 - 应触发 school",
        False,
        'You are Shiki Natsume, a university student who works part-time at a café called "Kissa Stella". '
        "You have long black hair and purple eyes. Reply in Chinese naturally. "
        "Use the generate_image tool to share photos when appropriate.",
    ),
    (
        "school",
        "拍张你在樱花树下的照片，微风拂过你的发梢",
        "指定了场景细节 - 应触发 school + custom_prompt 含樱花描述",
        True,
        'You are Shiki Natsume, a university student who works part-time at a café called "Kissa Stella". '
        "You have long black hair and purple eyes. Reply in Chinese naturally. "
        "Use the generate_image tool to share photos when appropriate.",
    ),
    (
        "cafe",
        "给我看看你穿围裙在吧台后面冲咖啡的样子",
        "指定了着装和工作细节 - 应触发 cafe + custom_prompt 含围裙/吧台描述",
        True,
        'You are Shiki Natsume, a university student who works part-time at a café called "Kissa Stella". '
        "You have long black hair and purple eyes. Reply in Chinese naturally. "
        "Use the generate_image tool to share photos when appropriate.",
    ),
    (
        "",
        "穿和服的样子",
        "无固定场景 - 应触发纯自定义，不传 scene_type，custom_prompt 包含和服描述",
        True,
        "You are Shiki Natsume, a university student. Reply in Chinese naturally. "
        "Use the generate_image tool to share photos when appropriate.",
    ),
    (
        "",
        "拍一张你在海边的照片，穿着白色连衣裙",
        "无固定场景 - 应触发纯自定义，custom_prompt 包含海边和连衣裙描述",
        True,
        "You are Shiki Natsume, a university student. Reply in Chinese naturally. "
        "Use the generate_image tool to share photos when appropriate.",
    ),
]


# ========== 测试单个用例 ==========


async def test_image_generation(
    llm,
    expected_scene: str,
    user_message: str,
    scenario: str,
    expect_custom_prompt: bool,
    system_prompt: str,
    verbose: bool,
) -> bool:
    """测试 LLM 是否在给定情境下正确调用 generate_image 工具"""

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message},
    ]

    tools = [GENERATE_IMAGE_TOOL]
    text_chunks = []
    found_calls = []  # (scene_type, custom_prompt)
    start_time = time.monotonic()

    try:
        async for event in llm.chat_stream_with_tools(messages, tools, ""):
            if event["type"] == "text":
                text_chunks.append(event["content"])
            elif event["type"] == "tool_call":
                fn = event["tool_call"]["function"]
                if fn["name"] == "generate_image":
                    args = fn["arguments"]  # 已由 LLM 层解析为 dict
                    if isinstance(args, dict):
                        found_calls.append(
                            (
                                args.get("scene_type", ""),
                                args.get("custom_prompt", ""),
                            )
                        )
    except RuntimeError as e:
        elapsed = time.monotonic() - start_time
        print_result(False, f"[{scenario}]")
        print(f"     ✗ 模型不支持 function calling: {e}")
        print(f"     耗时: {elapsed:.1f}s")
        return False
    except Exception as e:
        elapsed = time.monotonic() - start_time
        print_result(False, f"[{scenario}]")
        print(f"     ✗ 异常: {type(e).__name__}: {e}")
        print(f"     耗时: {elapsed:.1f}s")
        return False

    elapsed = time.monotonic() - start_time
    reply = "".join(text_chunks)

    # 判断结果
    if not found_calls:
        print_result(False, f"[{scenario}]")
        print("     ✗ 未调用 generate_image 工具")
        if reply:
            print(f"     💬 {_truncate(reply, 100)}")
        print(f"     耗时: {elapsed:.1f}s")
        return False

    scene_type, custom_prompt = found_calls[0]
    # 有效场景从 prompts YAML 动态获取（空字符串 = 纯自定义），避免硬编码
    from backend.image.trigger import load_image_prompts

    prompt_data = load_image_prompts(config.image.prompt_file)
    valid_scenes = set(prompt_data.triggers.keys()) | {""}

    # 检查 scene_type 是否有效
    if scene_type not in valid_scenes:
        print_result(False, f"[{scenario}]")
        print(f'     ✗ scene_type 无效: "{scene_type}"（有效值: {", ".join(sorted(valid_scenes - {""}))}, 空字符串）')
        print(f"     耗时: {elapsed:.1f}s")
        return False

    # 检查场景是否匹配预期
    scene_ok = expected_scene is None or scene_type == expected_scene
    # 检查 custom_prompt
    custom_ok = True
    if expect_custom_prompt:
        custom_ok = bool(custom_prompt and len(custom_prompt) > 5)
        if not custom_ok:
            custom_ok = False  # 期待有 custom_prompt 但实际没有或太短

    passed = scene_ok and custom_ok

    if passed:
        print_result(True, f"[{scenario}]")
        print(f"     ✓ 场景: {scene_type}", end="")
        if expected_scene:
            print(f"（期望: {expected_scene}）", end="")
        print()
        if custom_prompt:
            print(f'     📝 custom_prompt: "{custom_prompt[:80]}"')
        elif expect_custom_prompt:
            print("     ⚠  期望有 custom_prompt，但实际为空")
        if verbose and reply:
            print(f"     💬 {_truncate(reply, 100)}")
    else:
        print_result(False, f"[{scenario}]")
        if not scene_ok:
            print(f'     ✗ 场景不匹配: 实际="{scene_type}"，期望="{expected_scene}"')
        if not custom_ok and expect_custom_prompt:
            print("     ✗ 期望有 custom_prompt 但实际为空或太短")
            if custom_prompt:
                print(f'       custom_prompt="{custom_prompt}"')
        if verbose:
            print(f"     📝 完整回复: {reply}")

    print(f"     耗时: {elapsed:.1f}s")
    return passed


# ========== 主函数 ==========


async def main():
    parser = argparse.ArgumentParser(
        description="测试 LLM 能否正确调用 generate_image 工具",
    )
    parser.add_argument(
        "-c",
        "--config",
        default="config.yaml",
        help="配置文件路径 (默认: config.yaml)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="详细模式（显示 LLM 回复文本）",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="运行所有测试用例（默认只运行前 4 个基础用例）",
    )
    args = parser.parse_args()

    # 加载配置
    print()
    print("  🧪 画图工具调用测试")
    print(f"  {'=' * 40}")

    try:
        load_config_global(args.config)
        print(f"  ✓ 配置文件: {args.config}")
        print(f"  ✓ 模型: {config.llm.model_name} @ {config.llm.base_url}")
    except Exception as e:
        print(f"  ❌ 配置加载失败: {e}")
        sys.exit(1)

    # 检查 API Key
    if not config.llm.api_key:
        print("  ❌ API Key 未设置")
        sys.exit(1)

    # 创建 LLM 实例
    try:
        llm = create_llm(config.llm)
        print("  ✓ LLM 实例创建成功")
    except Exception as e:
        print(f"  ❌ LLM 实例创建失败: {e}")
        sys.exit(1)

    # 选择测试用例
    cases = TEST_CASES if args.all else TEST_CASES[:4]

    # 执行测试
    print_header(f"开始测试 {len(cases)} 个场景")

    results = []
    for expected_scene, user_message, scenario, expect_custom, system_prompt in cases:
        ok = await test_image_generation(
            llm,
            expected_scene,
            user_message,
            scenario,
            expect_custom,
            system_prompt,
            args.verbose,
        )
        results.append((scenario, ok))

    # 汇总
    print_header("测试结果汇总")

    passed = sum(1 for _, ok in results if ok)
    total = len(results)

    for scenario, ok in results:
        icon = "✅" if ok else "❌"
        print(f"  {icon} {scenario}")

    print()
    if passed == total:
        print(f"  🎉 全部通过！{passed}/{total}")
        print()
        print("  ✨ 画图工具调用功能正常，可以启动服务使用。")
    elif passed > 0:
        print(f"  ⚠️  部分通过 ({passed}/{total})")
        print()
        print("  提示:")
        print("  - 某些模型对特定场景的 tool calling 触发不够稳定")
        print("  - 可以尝试调整 system prompt 或运行多次测试")
        print("  - 使用 -v 参数查看详细回复，帮助理解模型行为")
        print("  - 使用 --all 参数运行包含 custom_prompt 的完整测试")
    else:
        print(f"  ❌ 全部未通过 ({passed}/{total})")
        print()
        print("  可能原因:")
        print("  - 当前模型不支持 function calling")
        print("  - 模型配置不正确")
        print("  - 网络连接问题")
        print()
        print("  建议运行 scripts/check_tool_support.py 进行基础兼容性检查")

    return passed == total


if __name__ == "__main__":
    success = asyncio.run(main())
    sys.exit(0 if success else 1)
