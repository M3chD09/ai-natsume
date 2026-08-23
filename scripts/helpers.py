"""测试脚本共享辅助函数"""


def print_header(text: str) -> None:
    """打印带分隔线的标题"""
    width = 60
    print()
    print("=" * width)
    print(f"  {text}")
    print("=" * width)


def print_result(ok: bool, label: str) -> None:
    """打印测试结果"""
    icon = "✅" if ok else "❌"
    status = "通过" if ok else "失败"
    print(f"  {icon} [{status}] {label}")


def truncate(text: str, max_len: int = 60) -> str:
    """截断字符串到指定长度"""
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."
