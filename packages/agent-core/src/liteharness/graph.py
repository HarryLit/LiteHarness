"""使用 LangGraph 构建模型与工具之间的执行循环。"""

from collections.abc import Callable, Sequence
from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.tools import BaseTool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.checkpoint.base import BaseCheckpointSaver

from liteharness.tools import format_tool_error, get_tools
from liteharness.model_calls import ModelCallRunner, RunCancelled
from liteharness.prompts import merge_system_messages


def route_after_model(state: MessagesState) -> Literal["tools", "__end__"]:
    message = state["messages"][-1]
    if isinstance(message, AIMessage) and message.tool_calls:
        return "tools"
    return END


def create_agent_graph(
    model: BaseChatModel,
    tools: Sequence[BaseTool] | None = None,
    *,
    checkpointer: BaseCheckpointSaver | None = None,
    should_stop: Callable[[], bool] | None = None,
    prepare_messages: Callable[[list[BaseMessage]], list[BaseMessage]] | None = None,
    model_calls: ModelCallRunner | None = None,
    process_tools: Callable[[list[BaseMessage]], list[BaseMessage]] | None = None,
    model_identity: dict[str, str] | None = None,
    record_call: Callable | None = None,
    wait_for_model_slot: bool = False,
) -> CompiledStateGraph:
    available_tools = get_tools() if tools is None else list(tools)
    model_with_tools = model.bind_tools(available_tools)
    tool_node = ToolNode(available_tools, handle_tool_errors=format_tool_error)

    def check_cancelled() -> None:
        if should_stop is not None and should_stop():
            raise RunCancelled()

    def call_model(state: MessagesState) -> dict[str, list[AIMessage]]:
        check_cancelled()
        messages = state["messages"]
        if prepare_messages is not None:
            messages = prepare_messages(messages)
        messages = merge_system_messages(messages)
        def invoke():
            call = lambda: model_with_tools.invoke(messages)
            return record_call(call, messages) if record_call else call()
        response = model_calls.invoke(invoke, should_stop or (lambda: False), wait_for_slot=wait_for_model_slot) if model_calls else invoke()
        check_cancelled()
        if model_identity is not None:
            response.response_metadata["liteharness_model"] = model_identity
        return {"messages": [response]}

    def call_tools(state: MessagesState):
        check_cancelled()
        result = tool_node.invoke(state)
        if process_tools is not None:
            result = {**result, "messages": process_tools(result["messages"])}
        return result

    graph = StateGraph(MessagesState)
    graph.add_node("model", call_model)
    graph.add_node("tools", call_tools)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", route_after_model)
    graph.add_edge("tools", "model")
    return graph.compile(checkpointer=checkpointer)
