import contextlib
import io
import json
import threading
import unittest
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.errors import GraphRecursionError

from apps.cli.main import chat, stream_agent_reply
from apps.cli import main as cli
from liteharness.api_logger import LLMApiLogger
from liteharness.graph import create_agent_graph
from liteharness.model import CompatibleChatOpenAI, create_model
from liteharness.tools import add_numbers, get_current_time
from memory_fakes import FakeMem0, no_intent, intent_router


def tool_delta(name: str, args: dict, call_id: str) -> dict:
    return {"tool_calls": [{
        "index": 0, "id": call_id, "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }]}


@contextlib.contextmanager
def scripted_model(
    turns: list[list[dict] | httpx.Response | Exception], *, streaming: bool | None = True, memory_intents=None
) -> Iterator[tuple[CompatibleChatOpenAI, list[dict]]]:
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) > len(turns):
            raise AssertionError("模型调用次数超过预设轮数。")
        deltas = turns[len(requests) - 1]
        if isinstance(deltas, Exception):
            raise deltas
        if isinstance(deltas, httpx.Response):
            return deltas
        events = []
        for delta in deltas:
            event = {
                "id": f"reply-{len(requests)}", "object": "chat.completion.chunk",
                "created": 0, "model": "mock",
                "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
            }
            events.append("data: " + json.dumps(event))
        finish = "tool_calls" if any("tool_calls" in delta for delta in deltas) else "stop"
        events.append("data: " + json.dumps({
            "id": f"reply-{len(requests)}", "object": "chat.completion.chunk",
            "created": 0, "model": "mock",
            "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
        }))
        events.append("data: [DONE]")
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"},
            content="\n\n".join(events) + "\n\n",
        )

    from contextlib import ExitStack
    from liteharness.memory_service import MemoryService
    with ExitStack() as resources:
        client = resources.enter_context(httpx.Client(transport=httpx.MockTransport(respond)))
        router = intent_router(memory_intents) if memory_intents is not None else no_intent
        resources.enter_context(patch("liteharness.memory_service.create_backend", side_effect=FakeMem0))
        resources.enter_context(patch("liteharness.memory_service.create_router", return_value=router))
        def memory_client(root):
            service = MemoryService(root, backend=FakeMem0(root), router=router)
            resources.callback(service.close)
            return service
        resources.enter_context(patch("apps.cli.main.RemoteMemoryService", side_effect=memory_client))
        model = CompatibleChatOpenAI(
            model="mock", api_key="test", base_url="https://example.invalid/v1",
            http_client=client, max_retries=0,
            **({"streaming": streaming} if streaming is not None else {}),
        )
        yield model, requests


class AgentTests(unittest.TestCase):
    def test_full_context_is_sent_without_fixed_trimming(self):
        history = [SystemMessage(content="系统规则")]
        for index in range(15):
            history.extend([HumanMessage(content=f"问题{index}"), AIMessage(content=f"答案{index}")])
        images = [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,image{index}"}} for index in range(3)]
        history.append(HumanMessage(content=[{"type": "text", "text": "长输入" * 10000}, *images]))
        with scripted_model([[{"content": "完整接收"}]]) as (model, requests):
            create_agent_graph(model).invoke({"messages": history})
        sent = requests[0]["messages"]
        self.assertEqual(len(sent), len(history))
        self.assertEqual(sent[1]["content"], "问题0")
        self.assertEqual(sent[-1]["content"][0]["text"], "长输入" * 10000)
        self.assertEqual(sent[-1]["content"][1:], images)

    def test_tools(self):
        from datetime import datetime

        self.assertIsNotNone(datetime.fromisoformat(get_current_time.invoke({})).tzinfo)
        self.assertEqual(add_numbers.invoke({"a": 123, "b": 456}), 579)
        self.assertEqual(add_numbers.invoke({"a": -1.5, "b": 0.25}), -1.25)
        with self.assertRaises(ValueError):
            add_numbers.invoke({"a": float("inf"), "b": 1})

    def test_sequential_tools_and_reasoning_roundtrip(self):
        with scripted_model([
            [{"reasoning_content": "先查时间。"}, tool_delta("get_current_time", {}, "time")],
            [tool_delta("add_numbers", {"a": 123, "b": 456}, "add")],
            [{"content": "结果是 "}, {"content": "579。"}],
        ]) as (model, requests):
            agent = create_agent_graph(model)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                messages = stream_agent_reply(agent, [HumanMessage(content="现在几点？再算加法")], 20)
            results = [message for message in messages if isinstance(message, ToolMessage)]
            self.assertEqual([message.tool_call_id for message in results], ["time", "add"])
            self.assertEqual(results[-1].content, "579")
            self.assertEqual(messages[-1].text, "结果是 579。")
            self.assertEqual(len(requests), 3)
            assistant = next(message for message in requests[1]["messages"] if message["role"] == "assistant")
            self.assertEqual(assistant["reasoning_content"], "先查时间。")
            text = output.getvalue()
            self.assertIn("<thinking>\n先查时间。\n</thinking>\n", text)
            self.assertIn("[工具调用] get_current_time", text)
            self.assertIn("[工具结果] add_numbers", text)
            self.assertIn("结果是 579。", text)
            self.assertLess(text.index("[工具调用] get_current_time"), text.index("[工具结果] get_current_time"))

    def test_greeting_without_tools(self):
        with scripted_model([[{"content": "你好"}]]) as (model, requests):
            result = create_agent_graph(model).invoke({"messages": [HumanMessage(content="你好")]})
            self.assertEqual(result["messages"][-1].text, "你好")
            self.assertEqual(len(requests), 1)
            self.assertFalse(any(isinstance(message, ToolMessage) for message in result["messages"]))

    def test_invalid_arguments_return_to_model(self):
        with scripted_model([
            [tool_delta("add_numbers", {"a": "bad", "b": 2}, "bad")],
            [{"content": "参数无效，请提供数字。"}],
        ]) as (model, requests):
            result = create_agent_graph(model).invoke({"messages": [HumanMessage(content="算一下")]})
            error = next(message for message in result["messages"] if isinstance(message, ToolMessage))
            self.assertEqual(error.tool_call_id, "bad")
            self.assertEqual(error.status, "error")
            self.assertEqual(requests[-1]["messages"][-1]["role"], "tool")

    def test_tool_execution_error_returns_to_model(self):
        @tool
        def broken_tool() -> str:
            """抛出异常，用于验证工具错误的回传。"""
            raise RuntimeError("测试工具故障")

        with scripted_model([
            [tool_delta("broken_tool", {}, "broken")],
            [{"content": "工具执行失败。"}],
        ]) as (model, requests):
            result = create_agent_graph(model, [broken_tool]).invoke({"messages": [HumanMessage(content="运行工具")]})
            error = next(message for message in result["messages"] if isinstance(message, ToolMessage))
            self.assertEqual(error.status, "error")
            self.assertIn("测试工具故障", error.content)

    def test_recursion_limit(self):
        with scripted_model([
            [tool_delta("get_current_time", {}, f"time-{index}")] for index in range(10)
        ]) as (model, requests):
            with self.assertRaises(GraphRecursionError):
                create_agent_graph(model).invoke({"messages": [HumanMessage(content="一直查时间")]}, {"recursion_limit": 3})
            self.assertLessEqual(len(requests), 3)

    def test_cli_history_and_new_conversation(self):
        with scripted_model([
            [tool_delta("add_numbers", {"a": 1, "b": 2}, "add")],
            [{"content": "3"}], [{"content": "之前算的是 3。"}], [{"content": "新对话"}],
        ]) as (model, requests):
            with patch("builtins.input", side_effect=["算1加2", "刚才的结果", "/new", "你好", "/exit"]), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(chat(model), 0)
            self.assertTrue(any(message["role"] == "tool" for message in requests[2]["messages"]))
            self.assertEqual([message["role"] for message in requests[3]["messages"]], ["system", "user"])

    def test_parallel_tool_calls_in_one_model_response(self):
        calls = tool_delta("get_current_time", {}, "time")["tool_calls"]
        addition = tool_delta("add_numbers", {"a": 123, "b": 456}, "add")["tool_calls"][0]
        addition["index"] = 1
        calls.append(addition)
        with scripted_model([
            [{"tool_calls": calls}], [{"content": "已查询时间，计算结果是579。"}],
        ]) as (model, requests):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                messages = stream_agent_reply(create_agent_graph(model), [HumanMessage(content="查时间并算加法")], 20)
            results = [message for message in messages if isinstance(message, ToolMessage)]
            self.assertEqual({message.tool_call_id for message in results}, {"time", "add"})
            self.assertEqual(len(requests), 2)
            self.assertEqual([message["role"] for message in requests[1]["messages"]][-2:], ["tool", "tool"])

    def test_model_corrects_tool_arguments_after_error(self):
        with scripted_model([
            [tool_delta("add_numbers", {"a": "bad", "b": 2}, "bad")],
            [tool_delta("add_numbers", {"a": 1, "b": 2}, "fixed")],
            [{"content": "3"}],
        ]) as (model, requests):
            result = create_agent_graph(model).invoke({"messages": [HumanMessage(content="计算加法")]})
            tools = [message for message in result["messages"] if isinstance(message, ToolMessage)]
            self.assertEqual([message.status for message in tools], ["error", "success"])
            self.assertEqual(tools[-1].content, "3")
            self.assertEqual(result["messages"][-1].text, "3")

    def test_fragmented_tool_arguments_are_assembled(self):
        with scripted_model([
            [
                {"tool_calls": [{"index": 0, "id": "fragmented-add", "type": "function", "function": {"name": "add_numbers", "arguments": '{"a":123,'}}]},
                {"tool_calls": [{"index": 0, "function": {"arguments": '"b":456}'}}]},
            ],
            [{"content": "579"}],
        ]) as (model, requests):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                messages = stream_agent_reply(create_agent_graph(model), [HumanMessage(content="计算")], 20)
            results = [message for message in messages if isinstance(message, ToolMessage)]
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0].tool_call_id, "fragmented-add")
            self.assertEqual(results[0].content, "579")
            self.assertEqual(requests[-1]["messages"][-1]["tool_call_id"], "fragmented-add")
            self.assertEqual(output.getvalue().count("[工具调用] add_numbers"), 1)

    def test_unknown_tool_returns_error_and_allows_recovery(self):
        with scripted_model([
            [tool_delta("missing_tool", {}, "unknown")],
            [tool_delta("add_numbers", {"a": 1, "b": 2}, "known")],
            [{"content": "3"}],
        ]) as (model, requests):
            result = create_agent_graph(model).invoke({"messages": [HumanMessage(content="计算")]})
            results = [message for message in result["messages"] if isinstance(message, ToolMessage)]
            self.assertEqual([message.status for message in results], ["error", "success"])
            self.assertEqual(results[0].tool_call_id, "unknown")
            self.assertIn("missing_tool", results[0].content)
            self.assertEqual(result["messages"][-1].text, "3")

    def test_cli_recovers_from_http_and_connection_errors(self):
        failures = [
            (httpx.Response(400, json={"error": {"message": "invalid model", "type": "invalid_request_error"}}), "HTTP 400"),
            (httpx.ConnectError("offline"), "无法连接"),
        ]
        for failure, expected_error in failures:
            with self.subTest(error=expected_error), scripted_model([
                failure, [{"content": "下一轮成功"}],
            ]) as (model, requests):
                output, errors = io.StringIO(), io.StringIO()
                with patch("builtins.input", side_effect=["失败任务", "新任务", "/exit"]), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                    self.assertEqual(chat(model), 0)
                self.assertIn(expected_error, errors.getvalue())
                self.assertIn("下一轮成功", output.getvalue())
                self.assertEqual([message["role"] for message in requests[-1]["messages"]], ["system", "user"])
                self.assertEqual(requests[-1]["messages"][-1]["content"], "新任务")

    def test_thinking_and_answer_are_visible_before_stream_finishes(self):
        thinking_seen = threading.Event()
        answer_seen = threading.Event()

        class ObservedOutput(io.StringIO):
            def write(self, text):
                result = super().write(text)
                if "实时思考" in self.getvalue():
                    thinking_seen.set()
                if "实时回答" in self.getvalue():
                    answer_seen.set()
                return result

        class GatedStream(httpx.SyncByteStream):
            def __iter__(self):
                for delta, visible in [({"reasoning_content": "实时思考"}, thinking_seen), ({"content": "实时回答"}, answer_seen)]:
                    event = {"id": "live", "object": "chat.completion.chunk", "created": 0, "model": "mock", "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
                    yield ("data: " + json.dumps(event) + "\n\n").encode()
                    if not visible.wait(timeout=5):
                        raise AssertionError("流结束前，已收到的内容没有显示。")
                yield b"data: [DONE]\n\n"

        with httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=GatedStream())
        )) as client:
            model = CompatibleChatOpenAI(model="mock", api_key="test", base_url="https://example.invalid/v1", http_client=client, max_retries=0)
            output = ObservedOutput()
            with contextlib.redirect_stdout(output):
                messages = stream_agent_reply(create_agent_graph(model), [HumanMessage(content="思考")], 20)
            self.assertEqual(messages[-1].text, "实时回答")
            self.assertIn("<thinking>\n实时思考\n</thinking>\n实时回答\n", output.getvalue())

    def test_cli_recovers_from_stream_read_error(self):
        class BrokenStream(httpx.SyncByteStream):
            def __iter__(self):
                event = {"id": "broken", "object": "chat.completion.chunk", "created": 0, "model": "mock", "choices": [{"index": 0, "delta": {"reasoning_content": "部分思考"}, "finish_reason": None}]}
                yield ("data: " + json.dumps(event) + "\n\n").encode()
                raise httpx.ReadError("stream disconnected")

        response = httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=BrokenStream())
        with scripted_model([response, [{"content": "恢复成功"}]]) as (model, requests):
            output, errors = io.StringIO(), io.StringIO()
            with patch("builtins.input", side_effect=["失败任务", "重试任务", "/exit"]), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                self.assertEqual(chat(model), 0)
            self.assertIn("无法连接", errors.getvalue())
            self.assertIn("<thinking>\n部分思考\n</thinking>\n", output.getvalue())
            self.assertIn("恢复成功", output.getvalue())
            self.assertEqual([message["role"] for message in requests[-1]["messages"]], ["system", "user"])

    def test_cli_continues_after_step_limit_without_failed_history(self):
        with scripted_model([
            [tool_delta("get_current_time", {}, "time")], [{"content": "你好"}],
        ]) as (model, requests):
            output, errors = io.StringIO(), io.StringIO()
            with patch("builtins.input", side_effect=["一直查时间", "你好", "/exit"]), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                self.assertEqual(chat(model, max_steps=1), 0)
            self.assertIn("执行步数上限", errors.getvalue())
            self.assertIn("助手：你好", output.getvalue())
            self.assertEqual([message["role"] for message in requests[1]["messages"]], ["system", "user"])
            self.assertEqual(requests[1]["messages"][-1]["content"], "你好")

    def test_graph_streams_when_model_streaming_flag_is_default(self):
        with scripted_model([
            [{"reasoning_content": "分析"}, tool_delta("add_numbers", {"a": 1, "b": 2}, "add")],
            [{"content": "3"}],
        ], streaming=None) as (model, requests):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                messages = stream_agent_reply(create_agent_graph(model), [HumanMessage(content="计算")], 20)
            self.assertTrue(all(request["stream"] for request in requests))
            self.assertIn("<thinking>\n分析\n</thinking>", output.getvalue())
            self.assertEqual(messages[-1].text, "3")

    def test_ctrl_c_closes_thinking_tag_and_exits_cli(self):
        class InterruptingStream(httpx.SyncByteStream):
            def __iter__(self):
                event = {
                    "id": "thinking", "object": "chat.completion.chunk", "created": 0,
                    "model": "mock", "choices": [{"index": 0, "delta": {"reasoning_content": "部分思考"}, "finish_reason": None}],
                }
                yield ("data: " + json.dumps(event) + "\n\n").encode()
                raise KeyboardInterrupt

        with httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=InterruptingStream())
        )) as client:
            model = CompatibleChatOpenAI(model="mock", api_key="test", base_url="https://example.invalid/v1", http_client=client, max_retries=0)
            output = io.StringIO()
            with patch("builtins.input", return_value="思考"), contextlib.redirect_stdout(output):
                self.assertEqual(chat(model), 0)
            self.assertIn("<thinking>\n部分思考\n</thinking>\n", output.getvalue())

    def test_large_integer_addition_preserves_precision(self):
        for value in [2 ** 53 + 1, 10 ** 400]:
            with self.subTest(value_digits=len(str(value))):
                self.assertEqual(add_numbers.invoke({"a": value, "b": 1}), value + 1)

    def test_empty_reasoning_is_preserved_for_tool_followup(self):
        with scripted_model([
            [{"reasoning_content": ""}, tool_delta('add_numbers', {'a': 1, 'b': 2}, 'empty-reasoning')],
            [{"content": "3"}],
        ]) as (model, requests):
            result = create_agent_graph(model).invoke({"messages": [HumanMessage(content='计算1加2')]})
            self.assertEqual(result['messages'][-1].text, '3')
            assistant = next(message for message in requests[1]['messages'] if message['role'] == 'assistant')
            self.assertIn('reasoning_content', assistant)
            self.assertEqual(assistant['reasoning_content'], '')

    def test_nonstreaming_invoke_preserves_reasoning_and_tool_history(self):
        with TemporaryDirectory() as directory:
            env_file = Path(directory) / '.env'
            env_file.write_text(
                'MODEL_PROVIDER=deepseek\nMODEL_NAME=mock\nMODEL_API_KEY=fake\nMODEL_THINKING=low\n',
                encoding='utf-8',
            )
            requests = []

            def respond(request):
                body = json.loads(request.content)
                requests.append(body)
                self.assertFalse(body.get('stream', False))
                message = {'role': 'assistant', 'content': '3', 'reasoning_content': '计算完成'}
                finish = 'stop'
                if len(requests) == 1:
                    message = {
                        'role': 'assistant', 'content': None, 'reasoning_content': '',
                        'tool_calls': [{
                            'id': 'add', 'type': 'function',
                            'function': {'name': 'add_numbers', 'arguments': '{"a": 1, "b": 2}'},
                        }],
                    }
                    finish = 'tool_calls'
                return httpx.Response(200, json={
                    'id': 'nonstream', 'object': 'chat.completion', 'created': 0, 'model': 'mock',
                    'choices': [{'index': 0, 'message': message, 'finish_reason': finish}],
                })

            with patch.dict('os.environ', {}, clear=True), httpx.Client(transport=httpx.MockTransport(respond)) as client:
                model = create_model(env_file, http_client=client)
                result = create_agent_graph(model).invoke({'messages': [HumanMessage(content='计算1加2')]})
            self.assertEqual(result['messages'][-1].text, '3')
            self.assertEqual(result['messages'][-1].additional_kwargs['reasoning_content'], '计算完成')
            assistant = next(message for message in requests[1]['messages'] if message['role'] == 'assistant')
            self.assertEqual(assistant['reasoning_content'], '')
            self.assertEqual(requests[1]['messages'][-1]['role'], 'tool')

    def test_main_entrypoint_logs_tools_and_api_requests(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.env').write_text(
                'MODEL_PROVIDER=deepseek\nMODEL_NAME=mock\nMODEL_API_KEY=fake\nMODEL_THINKING=low\n',
                encoding='utf-8',
            )
            request_bodies = []

            def respond(request):
                body = json.loads(request.content)
                request_bodies.append(body)
                self.assertTrue(body['stream'])
                delta = tool_delta('add_numbers', {'a': 123, 'b': 456}, 'main-add') if len(request_bodies) == 1 else {'content': '579'}
                event = {'id': 'main', 'object': 'chat.completion.chunk', 'created': 0, 'model': 'mock', 'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]}
                done = {'id': 'main', 'object': 'chat.completion.chunk', 'created': 0, 'model': 'mock', 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'tool_calls' if len(request_bodies) == 1 else 'stop'}]}
                return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content='data: ' + json.dumps(event) + '\n\ndata: ' + json.dumps(done) + '\n\ndata: [DONE]\n\n')

            def create_logged_client(api_log):
                return httpx.Client(transport=httpx.MockTransport(respond), event_hooks={'request': [api_log.log_request], 'response': [api_log.log_response]})

            with patch.dict('os.environ', {}, clear=True), patch.object(cli, '__file__', str(root / 'apps' / 'cli' / 'main.py')), patch.object(LLMApiLogger, 'create_client', create_logged_client), patch('sys.argv', ['main.py', '--max-steps', '20']), patch('builtins.input', side_effect=['算123加456', '/exit']), contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(), 0)
            self.assertIn('579', output.getvalue())
            log_directory = next((root / 'api_logs').iterdir())
            agent_log = (log_directory / 'agent.log').read_text(encoding='utf-8')
            self.assertIn('工具调用 add_numbers', agent_log)
            self.assertIn('工具结果 add_numbers', agent_log)
            self.assertEqual(len(list(log_directory.glob('*_req.json'))), 2)
            self.assertEqual(len(list(log_directory.glob('*_res.json'))), 2)
            first_request = json.loads((log_directory / '001_req.json').read_text(encoding='utf-8'))
            self.assertEqual(first_request['reasoning_effort'], 'low')
            self.assertEqual(first_request['thinking'], {'type': 'enabled'})
            first_response = json.loads((log_directory / '002_res.json').read_text(encoding='utf-8'))
            tool_call = first_response['choices'][0]['message']['tool_calls'][0]
            self.assertEqual(tool_call['id'], 'main-add')
            self.assertEqual(json.loads(tool_call['function']['arguments']), {'a': 123, 'b': 456})
            final_response = json.loads((log_directory / '004_res.json').read_text(encoding='utf-8'))
            self.assertEqual(final_response['object'], 'chat.completion')
            self.assertEqual(final_response['choices'][0]['message']['content'], '579')


if __name__ == "__main__":
    unittest.main()
