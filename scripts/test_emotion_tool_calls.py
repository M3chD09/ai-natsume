"""测试当前配置的 LLM 能否根据对话情境正确调用 set_expression 工具

测试 6 种表情各一个用例，验证 LLM 的工具调用能力。

用法:
    uv run python scripts/test_emotion_tool_calls.py
    uv run python scripts/test_emotion_tool_calls.py -v   # 详细模式（显示 LLM 回复文本）
    uv run python scripts/test_emotion_tool_calls.py -c config.yaml  # 指定配置文件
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
from backend.tools import SET_EXPRESSION_TOOL
from scripts.helpers import print_header, print_result
from scripts.helpers import truncate as _truncate

# ========== 测试用例 ==========
# (emotion, 用户消息, 场景描述, 系统提示词)
TEST_CASES = [
    (
        "heart-eyes",
        "我最喜欢你了！能遇见你真是太好了~",
        "表达爱意 / 仰慕",
        "你是一个可爱的 AI 助手，名叫夏目。请用中文回复，并自然地使用 set_expression 工具来表达情感。",
    ),
    (
        "star-eyes",
        "哇！！你看那边，是流星！！好漂亮啊，快许愿！",
        "表达惊喜 / 惊叹",
        "你是一个可爱的 AI 助手，名叫夏目。请用中文回复，并自然地使用 set_expression 工具来表达情感。",
    ),
    (
        "darkened",
        "有人偷了我的钱包！气死我了，别让我抓到那个混蛋！",
        "愤怒 / 生气",
        "你是一个可爱的 AI 助手，名叫夏目。请用中文回复，并自然地使用 set_expression 工具来表达情感。",
    ),
    (
        "loading",
        "嗯…这个问题有点难呢，让我好好想想该怎么回答你……",
        "思考 / 犹豫",
        "你是一个可爱的 AI 助手，名叫夏目。请用中文回复，并自然地使用 set_expression 工具来表达情感。",
    ),
    (
        "giggling",
        "哈哈哈你今天讲的那个笑话好好笑啊，笑到我肚子都疼了~",
        "开心 / 欢笑",
        "你是一个可爱的 AI 助手，名叫夏目。请用中文回复，并自然地使用 set_expression 工具来表达情感。",
    ),
    (
        "tongue",
        "来追我呀~你抓不到我的~嘿嘿嘿！来玩嘛来玩嘛！",
        "调皮 / 可爱",
        "你是一个可爱的 AI 助手，名叫夏目。请用中文回复，并自然地使用 set_expression 工具来表达情感。",
    ),
]

# ========== 测试单个用例 ==========


async def test_emotion(
    llm,
    expected_emotion: str,
    user_message: str,
    scenario: str,
    system_prompt: str,
    verbose: bool,
) -> bool:
    """测试 LLM 是否在给定情境下调用预期的 emotion"""

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message},
    ]

    tools = [SET_EXPRESSION_TOOL]
    text_chunks = []
    found_emotions = []
    start_time = time.monotonic()

    try:
        async for event in llm.chat_stream_with_tools(messages, tools, ""):
            if event["type"] == "text":
                text_chunks.append(event["content"])
            elif event["type"] == "tool_call":
                fn = event["tool_call"]["function"]
                if fn["name"] == "set_expression":
                    args = fn["arguments"]  # 已由 LLM 层解析为 dict
                    if isinstance(args, dict):
                        found_emotions.append(args.get("emotion", ""))
    except RuntimeError as e:
        # 模型不支持 function calling
        elapsed = time.monotonic() - start_time
        print_result(False, f"[{expected_emotion}] {scenario}")
        print(f"     ✗ 模型不支持 function calling: {e}")
        print(f"     耗时: {elapsed:.1f}s")
        return False
    except Exception as e:
        elapsed = time.monotonic() - start_time
        print_result(False, f"[{expected_emotion}] {scenario}")
        print(f"     ✗ 异常: {type(e).__name__}: {e}")
        print(f"     耗时: {elapsed:.1f}s")
        return False

    elapsed = time.monotonic() - start_time
    reply = "".join(text_chunks)

    # 判断结果
    passed = expected_emotion in found_emotions

    if passed:
        print_result(True, f"[{expected_emotion}] {scenario}")
        print(f'     ✓ 正确调用 set_expression("{expected_emotion}")')
        if verbose and reply:
            print(f"     💬 {_truncate(reply, 100)}")
    else:
        print_result(False, f"[{expected_emotion}] {scenario}")
        if found_emotions:
            print(f'     ✗ 期望: "{expected_emotion}"，实际调用: {found_emotions}')
        else:
            print("     ✗ 未调用 set_expression 工具")
            if reply:
                print(f"     💬 {_truncate(reply, 100)}")
        if verbose:
            print(f"     📝 完整回复: {reply}")

    print(f"     耗时: {elapsed:.1f}s")
    return passed


# ========== 主函数 ==========


async def main():
    parser = argparse.ArgumentParser(
        description="测试 LLM 能否根据对话情境正确调用 set_expression 工具",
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
    args = parser.parse_args()

    # 加载配置
    print()
    print("  🧪 LLM 表情工具调用测试")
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

    # 执行测试
    print_header("开始测试 6 种表情")

    # 使用更宽松的 system prompt 提高工具调用倾向
    results = []
    for expected_emotion, user_message, scenario, system_prompt in TEST_CASES:
        ok = await test_emotion(
            llm,
            expected_emotion,
            user_message,
            scenario,
            system_prompt,
            args.verbose,
        )
        results.append((expected_emotion, ok))

    # 汇总
    print_header("测试结果汇总")

    passed = sum(1 for _, ok in results if ok)
    total = len(results)

    for emotion, ok in results:
        icon = "✅" if ok else "❌"
        print(f"  {icon} {emotion}")

    print()
    if passed == total:
        print(f"  🎉 全部通过！{passed}/{total}")
    elif passed > 0:
        print(f"  ⚠️  部分通过 ({passed}/{total})")
        print()
        print("  提示:")
        print("  - 某些模型对特定情境的 tool calling 触发不够稳定")
        print("  - 可以尝试调整 system prompt 或运行多次测试")
        print("  - 使用 -v 参数查看详细回复，帮助理解模型行为")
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
