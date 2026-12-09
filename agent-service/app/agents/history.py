"""从持久化工具消息关联引用，兼容 Day09 的已有会话。"""
import json
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage


def collect_references(messages):
    catalog, current_sources, by_message = {}, {}, {}
    for message in messages:
        if isinstance(message, HumanMessage):
            current_sources = {}
        elif isinstance(message, ToolMessage) and isinstance(message.content, str):
            try:
                data = json.loads(message.content)
            except (ValueError, TypeError):
                continue
            if isinstance(data, dict):
                sources = {key: value for key, value in data.items()
                           if key.startswith("ref-") and isinstance(value, dict) and "content" in value}
                catalog.update(sources)
                current_sources.update(sources)
        elif isinstance(message, AIMessage) and not message.tool_calls and message.id:
            # 保留本轮检索到的所有资料，前端自行按实际引用筛选展示。
            # 同时支持后续回答再次引用前文原文，不依赖模型恰好使用单独方括号。
            used = {**current_sources,
                    **{key: value for key, value in catalog.items() if key in message.text}}
            if used:
                by_message[message.id] = used
    return by_message


def pending_interrupts(snapshot):
    interrupts = list(getattr(snapshot, "interrupts", ()) or ())
    if not interrupts:
        for task in getattr(snapshot, "tasks", ()) or ():
            interrupts.extend(getattr(task, "interrupts", ()) or ())
    return interrupts
