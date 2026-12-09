import contextlib
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage

from apps.api.main import create_app
from apps.api.model_selection import ModelChoice, ModelRegistry
from liteharness.config import ConfigError, ModelSettings
from liteharness.graph import create_agent_graph
from liteharness.model import create_model_from_settings
from liteharness.provider_adapter import build_openai_config, resolve_model_settings
from apps.cli.main import stream_agent_reply
from test_agent import scripted_model


class ModelSelectionTests(unittest.TestCase):
    def test_named_provider_key_in_env_is_available_to_default_model(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {}, clear=True):
            env = Path(directory) / ".env"
            env.write_text("MODEL_PROVIDER=deepseek\nDEEPSEEK_API_KEY=file-key\n", encoding="utf-8")
            self.assertEqual(resolve_model_settings(env).api_key, "file-key")
            with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "system-key"}):
                self.assertEqual(resolve_model_settings(env).api_key, "system-key")
            registry = ModelRegistry(env, "fallback")
            self.assertTrue(next(item for item in registry.catalog()["providers"] if item["id"] == "deepseek")["available"])
    def test_native_thinking_levels_and_parameter_mapping(self):
        cases = [
            ("deepseek", "deepseek-flash", "max", "max"),
            ("dashscope", "qwen3.8-max", "medium", "medium"),
            ("dashscope", "qwen4-max", "medium", "high"),
            ("openai", "gpt-6.1-terra", "none", "none"),
        ]
        for provider, model, thinking, expected in cases:
            with self.subTest(model=model):
                config = build_openai_config(ModelSettings(model, "test", provider=provider, thinking=thinking))
                self.assertEqual(config["reasoning_effort"], expected)
        with self.assertRaises(ConfigError):
            build_openai_config(ModelSettings("gpt-6.2-sol", "test", provider="openai", thinking="none"))
        no_thinking = build_openai_config(ModelSettings("gpt-4.1", "test", provider="openai"))
        self.assertNotIn("reasoning_effort", no_thinking)
        budget = build_openai_config(ModelSettings("qwen-plus", "test", provider="dashscope", thinking="high"))
        self.assertEqual(budget["extra_body"]["thinking_budget"], 8192)
        self.assertNotIn("reasoning_effort", budget)

    def test_catalog_exposes_native_effort_and_budget_per_model(self):
        openai_levels = ["low", "medium", "high", "xhigh", "max"]
        deepseek_levels = ["none", "low", "high", "max"]
        qwen38_levels = ["none", "low", "medium", "xhigh"]
        expected = {
            "gpt-6.2-sol": (openai_levels, None),
            "gpt-6.2-astra": (openai_levels, None),
            "gpt-6.1-terra": (["none", *openai_levels], None),
            "gpt-4.1": ([], None),
            "deepseek-flash": (deepseek_levels, None),
            "deepseek-v4-pro": (deepseek_levels, None),
            "qwen4-max": (["none", "low", "high", "xhigh"], {"min": 1, "max": 262144}),
            "qwen3.8-max": (qwen38_levels, {"min": 0, "max": 262144}),
            "qwen3.8-flash": (qwen38_levels, {"min": 0, "max": 262144}),
            "qwen-plus": (["none", "enabled"], {"min": 1, "max": 81920}),
            "qwen-flash": (["none", "enabled"], {"min": 1}),
            "qwen3-vl-plus": (["none", "enabled"], {"min": 1, "max": 81920}),
            "qwen-max": ([], None),
        }
        with TemporaryDirectory() as directory, patch.dict("os.environ", {}, clear=True):
            env = Path(directory) / ".env"
            env.write_text("MODEL_PROVIDER=dashscope\nDASHSCOPE_API_KEY=test\n", encoding="utf-8")
            registry = ModelRegistry(env, "fallback")
            models = {
                model["id"]: model
                for provider in registry.catalog()["providers"]
                for model in provider["models"]
            }
            self.assertEqual(models.keys(), expected.keys())
            for name, (levels, budget) in expected.items():
                with self.subTest(model=name):
                    self.assertEqual(models[name]["thinking"], levels or ["auto"])
                    self.assertEqual(models[name]["thinking_budget"], budget)
                    self.assertTrue(models[name]["thinking_source"].startswith("https://"))
            defaults = {
                "gpt-6.2-sol":"medium", "gpt-6.2-astra":"medium", "gpt-6.1-terra":"medium",
                "deepseek-flash":"high", "deepseek-v4-pro":"high", "qwen4-max":"high",
                "qwen3.8-max":"xhigh", "qwen3.8-flash":"xhigh", "qwen-plus":"none",
                "qwen-flash":"none", "qwen3-vl-plus":"none", "gpt-4.1":"auto", "qwen-max":"auto",
            }
            for name, default in defaults.items():
                self.assertEqual(models[name]["thinking_default"], default)
                self.assertIn(default, models[name]["thinking"])
            self.assertEqual(registry.default.thinking, "none")
            self.assertEqual(registry.settings(ModelChoice("deepseek", "deepseek-flash")).thinking, "high")
            settings = registry.settings(ModelChoice("dashscope", "qwen-plus", "budget:4096"))
            with self.assertRaises(ConfigError):
                registry.settings(ModelChoice("dashscope", "qwen-plus", "budget:81921"))
            with self.assertRaises(ConfigError):
                registry.settings(ModelChoice("openai", "gpt-6.2-sol", "budget:4096"))
            self.assertEqual(models["qwen-plus"]["thinking_legacy"]["high"], "budget:8192")
        body = build_openai_config(settings)
        self.assertEqual(body["extra_body"], {"enable_thinking": True, "thinking_budget": 4096})
        self.assertNotIn("reasoning_effort", body)

    def test_model_specific_disable_and_deepseek_default(self):
        for provider, name, effort, extra in [
            ("deepseek", "deepseek-flash", "none", {"thinking": {"type": "disabled"}}),
            ("dashscope", "qwen4-max", "none", {"enable_thinking": False}),
            ("dashscope", "qwen3.8-flash", "none", {"enable_thinking": False}),
            ("dashscope", "qwen-plus", None, {"enable_thinking": False}),
        ]:
            with self.subTest(model=name):
                config = build_openai_config(ModelSettings(name, "test", provider=provider, thinking="none"))
                self.assertEqual(config.get("reasoning_effort"), effort)
                self.assertEqual(config["extra_body"], extra)
        default = build_openai_config(ModelSettings("deepseek-flash", "test", provider="deepseek"))
        self.assertNotIn("reasoning_effort", default)
        self.assertNotIn("extra_body", default)

    def test_catalog_keys_are_isolated_and_invalid_options_are_rejected(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {}, clear=True):
            env = Path(directory) / ".env"
            env.write_text("MODEL_PROVIDER=deepseek\nMODEL_API_KEY=private-deepseek\nMODEL_BASE_URL=https://private.invalid/v1\nOPENAI_API_KEY=private-openai\n", encoding="utf-8")
            registry = ModelRegistry(env, "fallback")
            settings = registry.settings(ModelChoice("openai", "gpt-6.2-sol", "high"))
            self.assertEqual(settings.api_key, "private-openai")
            self.assertIsNone(settings.base_url)
            payload = json.dumps(registry.catalog())
            self.assertNotIn("private-", payload)
            availability = {item["id"]: item["available"] for item in registry.catalog()["providers"]}
            self.assertTrue(availability["openai"])
            self.assertFalse(availability["dashscope"])
            for invalid in [ModelChoice("unknown", "anything"), ModelChoice("deepseek", "gpt-6.2-sol"), ModelChoice("deepseek", "deepseek-flash", "medium")]:
                with self.subTest(invalid=invalid), self.assertRaises(ConfigError):
                    registry.settings(invalid)

    def test_api_uses_selection_for_one_run_without_changing_default(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {}, clear=True), scripted_model([[{"content": "所选模型"}], [{"content": "默认模型"}]]) as (model, requests):
            root = Path(directory)
            (root / ".env").write_text("MODEL_PROVIDER=deepseek\nMODEL_API_KEY=default-secret\nOPENAI_API_KEY=openai-secret\n", encoding="utf-8")
            with TestClient(create_app(root, model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                with patch("apps.api.runtime.create_model_from_settings", return_value=model) as factory:
                    response = client.post("/api/chat", data={"thread_id": identifier, "message": "选择", "model_provider": "openai", "model_name": "gpt-6.2-sol", "model_thinking": "high"})
                    self.assertIn('"type": "done"', response.text)
                    self.assertEqual(factory.call_args.args[0].api_key, "openai-secret")
                    self.assertEqual(factory.call_args.args[0].thinking, "high")
                response = client.post("/api/chat", data={"thread_id": identifier, "message": "默认"})
                self.assertIn('"type": "done"', response.text)
                self.assertEqual(client.get("/api/models").json()["default"]["provider"], "deepseek")
                invalid = client.post("/api/chat", data={"thread_id": identifier, "message": "错误", "model_provider": "openai", "model_name": "gpt-6.2-sol", "model_thinking": "none"})
                self.assertEqual(invalid.status_code, 422)
                self.assertEqual(len(requests), 2)

    def test_openai_responses_tool_roundtrip(self):
        requests = []
        def respond(request):
            self.assertEqual(request.url.path, "/v1/responses")
            body = json.loads(request.content)
            requests.append(body)
            output = [{"type": "function_call", "id": "fc_sum", "call_id": "sum", "name": "add_numbers", "arguments": '{"a":1,"b":2}', "status": "completed"}] if len(requests) == 1 else [{"type": "message", "id": "msg_answer", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": "3", "annotations": []}]}]
            return httpx.Response(200, json={"id": f"resp_{len(requests)}", "object": "response", "created_at": 0, "status": "completed", "model": "gpt-6.1-terra", "output": output, "parallel_tool_calls": True, "tools": [], "tool_choice": "auto"})
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            model = create_model_from_settings(ModelSettings("gpt-6.1-terra", "test", provider="openai", thinking="high"), http_client=client)
            result = create_agent_graph(model).invoke({"messages": [HumanMessage(content="计算1加2")]})
        self.assertEqual(result["messages"][-1].text, "3")
        self.assertEqual(requests[0]["reasoning"]["effort"], "high")
        self.assertTrue(any(item["type"] == "function_call_output" and item["output"] == "3" for item in requests[1]["input"]))

    def test_openai_responses_streaming_text(self):
        final = {"id": "resp_stream", "object": "response", "created_at": 0, "status": "completed", "model": "gpt-6.1-terra", "output": [{"type": "message", "id": "msg_text", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": "完成", "annotations": []}]}], "tools": [], "tool_choice": "auto", "parallel_tool_calls": True}
        events = [
            {"type": "response.created", "response": {**final, "status": "in_progress", "output": []}},
            {"type": "response.output_item.added", "output_index": 0, "item": {**final["output"][0], "content": [], "status": "in_progress"}},
            {"type": "response.output_text.delta", "output_index": 0, "content_index": 0, "item_id": "msg_text", "delta": "完成"},
            {"type": "response.output_item.done", "output_index": 0, "item": final["output"][0]},
            {"type": "response.completed", "response": final},
        ]
        def respond(request):
            self.assertTrue(json.loads(request.content)["stream"])
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content="\n\n".join("data: " + json.dumps({**event, "sequence_number": index}) for index, event in enumerate(events)) + "\n\n")
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            model = create_model_from_settings(ModelSettings("gpt-6.1-terra", "test", provider="openai"), http_client=client)
            with contextlib.redirect_stdout(io.StringIO()) as output:
                messages = stream_agent_reply(create_agent_graph(model), [HumanMessage(content="你好")], 20)
        self.assertEqual(messages[-1].text, "完成")
        self.assertIn("完成", output.getvalue())
