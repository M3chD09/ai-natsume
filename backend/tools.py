"""共享常量定义（工具定义、默认值等）"""

from typing import Any

# 支持的表情列表（单一数据源）
# 前端（live2d.js / settings.js / index.html）与桌面端（desktop/main.js）
# 通过 GET /api/expressions 获取，避免在多个地方重复维护。
EXPRESSIONS: list[dict[str, str]] = [
    {"id": "heart-eyes", "label": "💕 爱心眼"},
    {"id": "star-eyes", "label": "✨ 星星眼"},
    {"id": "darkened", "label": "😈 黑化"},
    {"id": "loading", "label": "🔄 加载中"},
    {"id": "giggling", "label": "😆 激动"},
    {"id": "tongue", "label": "😝 吐舌"},
]

EMOTIONS: list[str] = [e["id"] for e in EXPRESSIONS]

# 支持的自发图场景（启动时由 services.py 从 prompts.yaml 动态填充）
SCENE_TYPES: list[str] = []

SET_EXPRESSION_TOOL = {
    "type": "function",
    "function": {
        "name": "set_expression",
        "description": (
            "Set the character's facial expression. "
            "Use this when the character's emotional state changes in conversation:\n"
            "- heart-eyes: when expressing love, affection, adoration, or being sweet\n"
            "- star-eyes: when expressing surprise, amazement, wonder, or excitement\n"
            "- darkened: when angry, irritated, jealous, or acting dark and sinister\n"
            "- loading: when thinking, hesitating, or processing information\n"
            "- giggling: when laughing, being cheerful, playful, or excitedly happy\n"
            "- tongue: when being playful, silly, making a joke, or acting cute\n"
            "Call this naturally to make the character more expressive."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "emotion": {
                    "type": "string",
                    "enum": EMOTIONS,
                    "description": "The emotion/expression to show",
                },
            },
            "required": ["emotion"],
        },
    },
}

GENERATE_IMAGE_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "generate_image",
        "description": (
            "Generate an image of the character (Shiki Natsume) to share in chat. "
            "Use this when the user asks for a photo, or when naturally "
            "sharing a picture fits the conversation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "scene_type": {
                    "type": "string",
                    "enum": SCENE_TYPES,
                    "description": (
                        "Optional predefined scene. Will be populated at startup "
                        "with the exact tags each scene already includes."
                    ),
                },
                "custom_prompt": {
                    "type": "string",
                    "description": (
                        "English comma-separated tags for visual details. "
                        "Will be populated at startup with the global fixed tags "
                        "that are already included automatically. "
                        "When scene_type is set: add ONLY details NOT already in the scene "
                        "(expression, pose, weather, lighting — but NOT clothing/background "
                        "that the scene already covers). "
                        "When scene_type is empty: describe the full scene including "
                        "clothing, background, pose, lighting, etc."
                    ),
                },
            },
            "required": [],
        },
    },
}

REMEMBER_TOOL = {
    "type": "function",
    "function": {
        "name": "remember",
        "description": (
            "Save an important long-term memory about the user or your relationship. "
            "Use this when the user shares something worth remembering long-term: "
            "their name, preferences, likes/dislikes, plans, important life events, "
            "or meaningful moments between you. Write concise, self-contained facts "
            "in the language of the conversation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "content": {
                    "type": "string",
                    "description": ("The memory to save, as a concise self-contained statement."),
                },
                "kind": {
                    "type": "string",
                    "enum": ["fact", "episode"],
                    "description": (
                        "'fact' for stable personal info/preferences; "
                        "'episode' for a one-off event or moment worth recalling."
                    ),
                },
                "importance": {
                    "type": "number",
                    "description": "How important this memory is, 0.0 (trivial) to 1.0 (very important). Default 0.5.",
                },
            },
            "required": ["content"],
        },
    },
}
