import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.api.memory_api import router
from liteharness.config import ConfigError
from liteharness.embedding import EmbeddingConfig
from liteharness.memory_backend import MemoryLLM, MemoryUnavailable, close_backend, create_backend, memory_llm_config
from liteharness.memory_service import MemoryService
from liteharness.provider_adapter import build_openai_config, resolve_model_settings


class EmbeddingConfigTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.env_file = self.root / ".env"
        excluded = ("MODEL_", "MEMORY_LLM_", "EMBEDDING_", "OPENAI_", "OPENROUTER_", "DASHSCOPE_", "DEEPSEEK_")
        self.enterContext(patch.dict(os.environ, {key: value for key, value in os.environ.items()
                                                 if not key.startswith(excluded)}, clear=True))

    def configure(self, **values):
        self.env_file.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")

    def test_chat_keys_do_not_enable_embeddings_implicitly(self):
        self.configure(MODEL_PROVIDER="deepseek", DASHSCOPE_API_KEY="memory-old-key", OPENAI_API_KEY="openai-key")
        self.assertIsNone(EmbeddingConfig.load(self.env_file))
        os.environ["EMBEDDING_PROVIDER"] = "deepseek"
        with self.assertRaisesRegex(ConfigError, "DeepSeek"):
            EmbeddingConfig.load(self.env_file)

    def test_provider_defaults_and_local_endpoint(self):
        self.configure(EMBEDDING_PROVIDER="ollama", MODEL_PROVIDER="deepseek")
        self.assertEqual(EmbeddingConfig.load(self.env_file),
                         EmbeddingConfig("bge-m3", "http://127.0.0.1:11434/v1", 1024, "local"))
        self.configure(EMBEDDING_PROVIDER="dashscope", DASHSCOPE_API_KEY="dashscope-key", EMBEDDING_DIMS=512)
        self.assertEqual(EmbeddingConfig.load(self.env_file),
                         EmbeddingConfig("text-embedding-v4", "https://dashscope.aliyuncs.com/compatible-mode/v1",
                                         512, "dashscope-key", True))
        self.configure(EMBEDDING_PROVIDER="openai", OPENAI_API_KEY="openai-key")
        self.assertEqual(EmbeddingConfig.load(self.env_file),
                         EmbeddingConfig("text-embedding-3-small", "https://api.openai.com/v1", 1536, "openai-key"))

    def test_compatibility_request_only_sends_dimensions_when_supported(self):
        for provider in ("custom", "openai"):
            with self.subTest(provider=provider), patch("liteharness.embedding.OpenAI") as client:
                self.configure(EMBEDDING_PROVIDER=provider, EMBEDDING_MODEL="text-embedding-3-small",
                               EMBEDDING_BASE_URL="http://127.0.0.1:8001/v1", EMBEDDING_API_KEY="test",
                               EMBEDDING_DIMS=2)
                create = client.return_value.__enter__.return_value.embeddings.create
                create.return_value = SimpleNamespace(data=[SimpleNamespace(index=0, embedding=[1.0, 0.0])])
                self.assertEqual(EmbeddingConfig.load(self.env_file).embed(["query"]), [[1.0, 0.0]])
                self.assertEqual(create.call_args.kwargs.get("dimensions"), 2 if provider == "openai" else None)

    def test_explicit_dimension_option_controls_compatible_request(self):
        self.configure(EMBEDDING_PROVIDER="custom", EMBEDDING_MODEL="test",
                       EMBEDDING_BASE_URL="http://127.0.0.1:8001/v1", EMBEDDING_DIMS=2,
                       EMBEDDING_REQUEST_DIMENSIONS="true")
        self.assertTrue(EmbeddingConfig.load(self.env_file).request_dimensions)
        os.environ["EMBEDDING_REQUEST_DIMENSIONS"] = "false"
        self.assertFalse(EmbeddingConfig.load(self.env_file).request_dimensions)
        os.environ["EMBEDDING_REQUEST_DIMENSIONS"] = "invalid"
        with self.assertRaises(ConfigError):
            EmbeddingConfig.load(self.env_file)

    def test_memory_uses_same_llm_defaults_and_reasoning_payload(self):
        self.configure(MODEL_PROVIDER="deepseek", MODEL_API_KEY="test", MODEL_THINKING="none")
        config = memory_llm_config(self.root)
        self.assertEqual(config, build_openai_config(resolve_model_settings(self.env_file)))
        llm = MemoryLLM(config)
        self.addCleanup(llm.client.close)
        payload = llm.model._get_request_payload([("user", "Return JSON")], response_format={"type": "json_object"})
        self.assertEqual(payload["extra_body"]["thinking"], {"type": "disabled"})

    def test_mem0_uses_shared_embeddings_and_keeps_existing_store(self):
        self.configure(MODEL_PROVIDER="deepseek", MODEL_API_KEY="test")
        config = EmbeddingConfig("test", "http://127.0.0.1:11434/v1", 2, "local")
        manifest = self.root / "data" / "mem0" / "embedding.json"
        signature = {"model": config.model, "openai_base_url": config.base_url, "embedding_dims": 2}
        with patch.object(EmbeddingConfig, "embed", return_value=[[1.0, 0.0]]) as embed:
            backend = create_backend(self.root, config)
            try:
                backend.add("a preference", user_id="test", infer=False)
                embed.assert_called_with(["a preference"])
            finally:
                close_backend(backend)
            backend = create_backend(self.root, config)
            try:
                result = backend.search("preference", filters={"user_id": "test"})
                self.assertEqual(result["results"][0]["memory"], "a preference")
            finally:
                close_backend(backend)
        with self.assertRaisesRegex(MemoryUnavailable, "配置已改变"):
            create_backend(self.root, EmbeddingConfig("other", config.base_url, 2, "local"))
        self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), signature)

    def test_index_update_preserves_records_and_can_retry_after_partial_failure(self):
        self.configure(MODEL_PROVIDER="deepseek", MODEL_API_KEY="test")
        old = EmbeddingConfig("old-model", "http://127.0.0.1:11434/v1", 2, "local")
        new = EmbeddingConfig("new-model", old.base_url, 3, "local")
        manifest = self.root / "data" / "mem0" / "embedding.json"
        with patch.object(EmbeddingConfig, "embed", return_value=[[1.0, 0.0]]):
            source = MemoryService(self.root, embedding=old, start_worker=False)
            try:
                source.save("language", "Use Python")
                source.save("guide", "Project handbook", project_id="test-project")
                global_before = source.search(include_original=True)
                project_before = source.search(project_id="test-project", include_original=True)
                entity_id = str(uuid.uuid4())
                entity = {"data": "Python", "linked_memory_ids": [global_before[0]["id"]],
                          "user_id": source.namespace()}
                source.backend.entity_store.insert([[1.0, 0.0]], payloads=[entity], ids=[entity_id])
                old_name = source.backend.collection_name
            finally:
                source.close()
        memory = MemoryService(self.root, embedding=new, start_worker=False)
        app = FastAPI()
        app.state.runtime = SimpleNamespace(memory=memory)
        app.include_router(router)
        path = "/api/memory/reindex"
        try:
            with TestClient(app) as client:
                self.assertEqual(client.get(path).json()["model"], "new-model")
                with patch.object(EmbeddingConfig, "embed", side_effect=[[[1., 0., 0.], [1., 0., 0.]], RuntimeError("provider error")]):
                    self.assertEqual(client.post(path).status_code, 202)
                    memory.index_worker.join(10)
                failed = client.get(path).json()
                self.assertEqual((failed["state"], failed["completed"]), ("failed", 2))
                self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["model"], "old-model")
                old_backend = create_backend(self.root, old)
                close_backend(old_backend)
                with patch.object(EmbeddingConfig, "embed", side_effect=lambda texts: [[1., 0., 0.] for _ in texts]):
                    self.assertEqual(client.post(path).status_code, 202)
                    memory.index_worker.join(10)
                    status = client.get(path).json()
                    self.assertEqual((status["state"], status["completed"], status["total"]), ("done", 2, 2))
                    self.assertEqual(memory.search(include_original=True), global_before)
                    self.assertEqual(memory.search(project_id="test-project", include_original=True), project_before)
                    self.assertEqual(memory.search("Python")[0]["score"], 1.0)
                    client_db = memory.backend.vector_store.client
                    self.assertFalse(client_db.collection_exists(old_name))
                    self.assertFalse(client_db.collection_exists(old_name + "_entities"))
                    self.assertEqual(memory.backend.entity_store.get(entity_id).payload, entity)
        finally:
            memory.close()
