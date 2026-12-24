"""问AI：组装提示、调用大模型，并估算本次费用。"""

from __future__ import annotations

from core.ai_notes import call_deepseek_chat_with_usage, estimate_deepseek_cost
from core.config import AppConfig, load_config

DEFAULT_SYSTEM_PROMPT = (
    "你是学习助手。请根据用户选中的内容，结合提示词作答。回答简洁清楚。"
)
LISTENING_SYSTEM_PROMPT = (
    "你是英语听力学习助手。请根据用户选中的单词、短语或句子，结合提示词作答。回答简洁清楚。"
)


def build_ask_messages(
    selected: str,
    context: str,
    prompt: str,
    *,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
) -> list[dict[str, str]]:
    """把选中内容、上下文和提示词合成发给大模型的消息。"""
    parts = [f"选中内容：\n{selected.strip()}"]
    full = context.strip()
    if full and full != selected.strip():
        parts.append(f"所在句子：\n{full}")
    parts.append(f"提示词：\n{prompt.strip()}")
    return [
        {"role": "system", "content": system_prompt.strip() or DEFAULT_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(parts)},
    ]


def ask_model(
    messages: list[dict[str, str]],
    config: AppConfig | None = None,
) -> tuple[str, str]:
    """调用已配置的大模型，返回答案和本次费用说明。"""
    current = config or load_config()
    answer, usage = call_deepseek_chat_with_usage(current, messages)
    _cost, cost_text = estimate_deepseek_cost(current.deepseek_model, usage)
    return answer.strip(), cost_text
