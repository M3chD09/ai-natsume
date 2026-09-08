"""检查当前 LLM API 配置是否支持 Function Calling（工具调用）

用于验证智能画图功能所需的 LLM 工具调用能力。

用法:
    uv run python scripts/check_tool_support.py
    uv run python scripts/check_tool_support.py -c config.yaml
    uv run python scripts/check_tool_support.py -v   # 详细模式
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx

# 确保项目根目录在 Python 路径中
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import config, load_config_global
from backend.tools import GENERATE_IMAGE_TOOL

# ========== 测试工具定义 ==========

TEST_TOOL = GENERATE_IMAGE_TOOL

TEST_MESSAGES = [
    {"role": "user", "content": "拍张照片给我看看"},
]


def _print_header(text: str):
    print()
    print("=" * 60)
    print(f"  {text}")
    print("=" * 60)


def _print_step(ok: bool, label: str, detail: str = ""):
    icon = "✓" if ok else "✗"
    print(f"  [{icon}] {label}")
    if detail:
        for line in detail.strip().split("\n"):
            print(f"       {line}")


# ========== 检查步骤 ==========


async def check_config(cfg_path: str) -> bool:
    """步骤 1: 加载并验证配置"""
    _print_header("步骤 1 / 4：加载配置")

    try:
        load_config_global(cfg_path)
    except Exception as e:
        print(f"  ❌ 配置加载失败: {e}")
        return False

    print(f"  ✓ 配置文件: {cfg_path}")
    print(f"  ✓ LLM 类型: {config.llm.type}")
    print(f"  ✓ API 地址: {config.llm.base_url}")
    print(f"  ✓ 模型名称: {config.llm.model_name}")
    print(f"  ✓ API Key:  {'已设置' if config.llm.api_key else '未设置'}")
    print(f"  ✓ 最大 Token: {config.llm.max_tokens}")
    print(f"  ✓ 温度:      {config.llm.temperature}")

    return True


async def check_api_reachable() -> bool:
    """步骤 2: 检查 API 是否可达"""
    _print_header("步骤 2 / 4：检查 API 连通性")

    # 提取基础地址（去掉 /v1 等后缀）
    base = config.llm.base_url.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]

    endpoints = [
        f"{config.llm.base_url}/chat/completions",
        f"{base}/chat/completions",
        f"{base}/v1/chat/completions",
    ]

    headers = {
        "Authorization": f"Bearer {config.llm.api_key}",
        "Content-Type": "application/json",
    }

    for ep in endpoints:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    ep,
                    headers=headers,
                    json={
                        "model": config.llm.model_name,
                        "messages": [{"role": "user", "content": "hi"}],
                        "max_tokens": 5,
                    },
                )
                _print_step(True, f"API 端点可达: {ep}")
                _print_step(resp.status_code == 200, f"HTTP {resp.status_code}")
                return True
        except httpx.ConnectError:
            continue
        except httpx.TimeoutException:
            continue
        except Exception:
            continue

    # 所有端点都不可达
    print("  ❌ 无法连接到 LLM API")
    print("     请检查 base_url 配置和网络连接")
    return False


async def check_tool_api_nonstream() -> bool:
    """步骤 3: 非流式测试工具调用参数"""
    _print_header("步骤 3 / 4：非流式测试 — 检查 tools 参数支持")

    headers = {
        "Authorization": f"Bearer {config.llm.api_key}",
        "Content-Type": "application/json",
    }

    endpoint = f"{config.llm.base_url}/chat/completions"

    payload = {
        "model": config.llm.model_name,
        "messages": TEST_MESSAGES,
        "tools": [TEST_TOOL],
        "tool_choice": "auto",
        "max_tokens": 50,
        "temperature": 0.1,
        "stream": False,
    }

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)

            if resp.status_code == 200:
                data = resp.json()
                choice = data.get("choices", [{}])[0]
                message = choice.get("message", {})

                has_tool_calls = "tool_calls" in message and message["tool_calls"]
                finish_reason = choice.get("finish_reason", "")

                _print_step(True, "API 接受 tools 参数 (HTTP 200)")
                print(f"       finish_reason: {finish_reason}")
                if has_tool_calls:
                    tc = message["tool_calls"][0]
                    fn_name = tc["function"]["name"]
                    fn_args = tc["function"]["arguments"]
                    print(f"       模型主动调用了工具: {fn_name}")
                    print(f"       参数: {fn_args}")
                else:
                    print("       模型未触发工具调用 (tool_choice=auto 时正常)")
                    print(f"       模型回复: {message.get('content', '')[:80]}...")
                return True

            elif resp.status_code == 400:
                body = resp.text[:300]
                _print_step(False, "API 返回 400 — 可能不支持 tools 参数")
                print(f"       错误详情: {body}")
                return False

            else:
                _print_step(False, f"API 返回 HTTP {resp.status_code}")
                print(f"       响应: {resp.text[:300]}")
                return False

    except httpx.TimeoutException:
        _print_step(False, "请求超时")
        return False
    except Exception as e:
        _print_step(False, f"请求异常: {e}")
        return False


async def check_tool_api_stream() -> bool:
    """步骤 4: 流式测试工具调用"""
    _print_header("步骤 4 / 4：流式测试 — 验证工具调用的 SSE 流")

    headers = {
        "Authorization": f"Bearer {config.llm.api_key}",
        "Content-Type": "application/json",
    }

    endpoint = f"{config.llm.base_url}/chat/completions"

    payload = {
        "model": config.llm.model_name,
        "messages": TEST_MESSAGES,
        "tools": [TEST_TOOL],
        "tool_choice": "auto",
        "max_tokens": 50,
        "temperature": 0.1,
        "stream": True,
    }

    tool_call_buffers: dict[int, dict[str, Any]] = {}
    text_chunks: list[str] = []
    chunk_count = 0

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            async with client.stream("POST", endpoint, headers=headers, json=payload) as resp:
                if resp.status_code != 200:
                    _print_step(False, f"流式请求返回 HTTP {resp.status_code}")
                    return False

                _print_step(True, "SSE 流连接成功")

                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue

                    data_str = line[6:].strip()
                    if data_str == "[DONE]":
                        break

                    chunk_count += 1
                    try:
                        data = json.loads(data_str)
                        choices = data.get("choices", [])
                        if not choices:
                            continue

                        delta = choices[0].get("delta", {})

                        # 文本内容
                        content = delta.get("content", "")
                        if content:
                            text_chunks.append(content)

                        # 工具调用
                        tool_calls = delta.get("tool_calls", [])
                        if tool_calls:
                            for tc in tool_calls:
                                idx = tc.get("index", 0)
                                if idx not in tool_call_buffers:
                                    tool_call_buffers[idx] = {
                                        "id": "",
                                        "function": {"name": "", "arguments": ""},
                                    }
                                buf = tool_call_buffers[idx]
                                if tc.get("id"):
                                    buf["id"] = tc["id"]
                                if tc.get("function"):
                                    fn = tc["function"]
                                    if fn.get("name"):
                                        buf["function"]["name"] = fn["name"]
                                    if fn.get("arguments"):
                                        buf["function"]["arguments"] += fn["arguments"]

                    except json.JSONDecodeError:
                        continue

        # 总结结果
        print(f"       收到 {chunk_count} 个 SSE 数据块")
        if text_chunks:
            print(f"       文本内容: {''.join(text_chunks)[:80]}...")
        if tool_call_buffers:
            for idx, buf in tool_call_buffers.items():
                print(f"       工具调用 #{idx}:")
                print(f"          id:   {buf['id']}")
                print(f"          name: {buf['function']['name']}")
                args = buf["function"]["arguments"]
                try:
                    parsed = json.loads(args) if isinstance(args, str) else args
                    print(f"          args: {json.dumps(parsed, ensure_ascii=False)}")
                except (json.JSONDecodeError, TypeError):
                    print(f"          args: {args}")

        has_tool_stream = len(tool_call_buffers) > 0
        _print_step(
            has_tool_stream,
            "流式工具调用" + ("正常工作" if has_tool_stream else "未触发"),
            detail=("模型选择了不使用工具（tool_choice=auto 时正常）" if not has_tool_stream else ""),
        )
        return True

    except httpx.TimeoutException:
        _print_step(False, "流式请求超时")
        return False
    except Exception as e:
        _print_step(False, f"流式请求异常: {e}")
        return False


# ========== 主函数 ==========


async def main():
    parser = argparse.ArgumentParser(
        description="检查当前 LLM API 配置是否支持 Function Calling（工具调用）",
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
        help="显示详细输出",
    )
    args = parser.parse_args()

    print()
    print("  🧪 智能画图兼容性检查工具")
    print(f"  {'=' * 40}")

    # 步骤 1: 配置
    if not await check_config(args.config):
        sys.exit(1)

    # 步骤 2: 连通性
    if not await check_api_reachable():
        print()
        print("  ⚠️  API 连通性检查失败，跳过后续测试")
        print("  你可以通过以下方式调试:")
        print("    1. 检查 config.yaml 中的 base_url 是否正确")
        print("    2. 检查网络连接和代理设置")
        print("    3. 运行 curl 手动测试: curl <base_url>/chat/completions ...")
        sys.exit(1)

    # 步骤 3: 非流式 tools 测试
    nonstream_ok = await check_tool_api_nonstream()

    # 仅在非流式通过后测试流式
    stream_ok = False
    if nonstream_ok:
        stream_ok = await check_tool_api_stream()

    # ========== 汇总 ==========
    print()
    print("=" * 60)
    print("  📋 检查结果汇总")
    print("=" * 60)

    if not config.llm.api_key:
        print("  ❌ API Key 未设置 — 无法进行任何测试")
        print("     请设置 NATSUME_LLM_API_KEY 环境变量或 config.yaml 中的 api_key")
        sys.exit(1)

    if not nonstream_ok:
        print("  ❌ 不支持 Function Calling")
        print()
        print("  当前 LLM API 不支持 tools 参数，智能画图功能无法使用。")
        print("  建议更换为支持 Function Calling 的 API 或模型:")
        print("    - OpenAI 兼容: gpt-4o-mini / gpt-4o 等")
        print("    - Google Gemini: gemini-2.0-flash / gemini-2.5-pro")
        print()
        print("  非流式聊天仍可正常使用，只是不会自动生成图片。")
        sys.exit(1)

    if stream_ok:
        print("  ✅ 完整支持 — Function Calling + 流式")
        print()
        print("  ✨ 智能画图功能可以正常使用！")
        print(f"     模型: {config.llm.model_name}")
        print(f"     API:  {config.llm.base_url}")
        print()
        print("  提示:")
        print("    - 确保 config.yaml 中 image.auto_image.enabled = true")
        print("    - 确保 image.api_key 和 image.base_url 也已正确配置")
        print("    - 启动后可以在前端工具栏切换 📷 开关")
    else:
        print("  ⚠️  非流式工具调用可用，但流式测试失败")
        print()
        print("  function calling 可能不支持流式模式，智能画图功能可能不稳定。")
        print("  建议检查 API 的流式兼容性说明。")


if __name__ == "__main__":
    asyncio.run(main())
