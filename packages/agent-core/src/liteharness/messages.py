"""读取模型返回的思考内容，统一终端与 Web 的展示字段。"""

from langchain_core.messages import BaseMessage


def thinking_text(message: BaseMessage) -> str:
    reasoning = message.additional_kwargs.get("reasoning_content")
    if isinstance(reasoning, str) and reasoning:
        return reasoning
    if not isinstance(message.content, list):
        return ""
    parts = []
    for block in message.content:
        if not isinstance(block, dict) or block.get("type") != "reasoning":
            continue
        text = block.get("reasoning")
        if isinstance(text, str):
            parts.append(text)
        for summary in block.get("summary", []):
            if isinstance(summary, dict) and isinstance(summary.get("text"), str):
                parts.append(summary["text"])
    return "".join(parts)
