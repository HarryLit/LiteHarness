"""允许取消等待模型响应；后台调用不执行工具或写入图状态。"""

import contextvars
import queue
import threading
from collections.abc import Callable


class RunCancelled(Exception):
    """当前执行已收到停止请求。"""


class ModelBusyError(RuntimeError):
    """在途模型请求占满名额，包含已取消等待但尚未返回的请求。"""


class ModelCallRunner:
    def __init__(self, max_calls: int = 4):
        if max_calls < 1:
            raise ValueError("模型请求并发数必须大于 0。")
        self.max_calls = max_calls
        self.slots = threading.BoundedSemaphore(max_calls)
        self.lock = threading.Lock()
        self.workers: set[threading.Thread] = set()

    def invoke(self, call: Callable, should_stop: Callable[[], bool], *, wait_for_slot=False):
        if should_stop():
            raise RunCancelled()
        if wait_for_slot:
            while not self.slots.acquire(timeout=0.05):
                if should_stop():
                    raise RunCancelled()
        elif not self.slots.acquire(blocking=False):
            raise ModelBusyError(f"模型请求并发已达上限（{self.max_calls}），可能仍有已停止的请求等待服务商返回，请稍后重试或调整 MODEL_MAX_CONCURRENT_REQUESTS。")
        if should_stop():
            self.slots.release()
            raise RunCancelled()
        result = queue.Queue(maxsize=1)
        context = contextvars.copy_context()

        def work():
            try:
                try:
                    outcome = (True, context.run(call))
                except BaseException as error:
                    outcome = (False, error)
                self.slots.release()
                result.put(outcome)
            finally:
                with self.lock:
                    self.workers.discard(threading.current_thread())

        worker = threading.Thread(target=work, name="model-request", daemon=True)
        with self.lock:
            self.workers.add(worker)
        try:
            worker.start()
        except BaseException:
            with self.lock:
                self.workers.discard(worker)
            self.slots.release()
            raise
        while True:
            if should_stop():
                raise RunCancelled()
            try:
                success, value = result.get(timeout=0.05)
            except queue.Empty:
                continue
            if should_stop():
                raise RunCancelled()
            if success:
                return value
            raise value

    def close(self):
        # HTTP 客户端须等在途请求退出后关闭，避免被取消的请求访问已关闭资源。
        with self.lock:
            workers = list(self.workers)
        for worker in workers:
            worker.join()
