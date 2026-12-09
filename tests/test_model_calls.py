import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from liteharness.config import ConfigError, load_model_max_concurrent_requests
from liteharness.model_calls import ModelBusyError, ModelCallRunner, RunCancelled


class ModelCallTests(unittest.TestCase):
    def test_cancelled_request_holds_slot_until_response_then_releases(self):
        runner = ModelCallRunner(max_calls=1)
        entered, release, stop = threading.Event(), threading.Event(), threading.Event()
        outcome = []

        def blocked():
            entered.set()
            if not release.wait(5):
                raise RuntimeError("未释放测试请求")
            return "迟到响应"

        def invoke():
            try:
                runner.invoke(blocked, stop.is_set)
            except RunCancelled:
                outcome.append("cancelled")

        worker = threading.Thread(target=invoke)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            stop.set()
            worker.join(1)
            self.assertEqual(outcome, ["cancelled"])
            with self.assertRaises(ModelBusyError):
                runner.invoke(lambda: "不应执行", lambda: False)
        finally:
            release.set()
            worker.join(2)
            runner.close()
        self.assertEqual(runner.invoke(lambda: "成功", lambda: False), "成功")
        runner.close()

    def test_concurrency_configuration_default_override_and_invalid(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {}, clear=True):
            env = Path(directory) / ".env"
            self.assertEqual(load_model_max_concurrent_requests(env), 4)
            env.write_text("MODEL_MAX_CONCURRENT_REQUESTS=8\n", encoding="utf-8")
            self.assertEqual(load_model_max_concurrent_requests(env), 8)
            with patch.dict("os.environ", {"MODEL_MAX_CONCURRENT_REQUESTS": "2"}):
                self.assertEqual(load_model_max_concurrent_requests(env), 2)
            for invalid in ["0", "-1", "abc"]:
                env.write_text(f"MODEL_MAX_CONCURRENT_REQUESTS={invalid}\n", encoding="utf-8")
                with self.subTest(invalid=invalid), self.assertRaises(ConfigError):
                    load_model_max_concurrent_requests(env)
