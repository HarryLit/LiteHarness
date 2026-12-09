import base64
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.usage_ledger import UsageLedger
from apps.api.history import HistoryStore
from liteharness.api_logger import LLMApiLogger
from liteharness.model import CompatibleChatOpenAI
from liteharness.model_calls import ModelCallRunner, RunCancelled
from langchain_core.messages import AIMessage


class LedgerTests(unittest.TestCase):
    def test_streaming_compression_preserves_wire_bytes_and_live_state(self):
        import gzip
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = UsageLedger(root / 'ledger.sqlite')
            logger = LLMApiLogger(root / 'logs')
            body = b'data: {"id":"x","object":"chat.completion.chunk","created":0,"model":"mock","choices":[{"index":0,"delta":{"role":"assistant","content":"ok"},"finish_reason":null}]}\n\n'
            body += b'data: {"id":"x","object":"chat.completion.chunk","created":0,"model":"mock","choices":[],"usage":{"prompt_tokens":100,"completion_tokens":1,"total_tokens":101,"prompt_cache_hit_tokens":50}}\n\ndata: [DONE]\n\n'
            compressed = gzip.compress(body)
            class Stream(httpx.SyncByteStream):
                def __iter__(self):
                    yield compressed[:20]
                    self_state = store.summary('stream')
                    assert self_state['request_count'] == 1
                    assert self_state['pending_requests'] == 1
                    yield compressed[20:]
            def respond(request):
                return httpx.Response(200, headers={'content-type': 'text/event-stream', 'content-encoding': 'gzip'}, stream=Stream())
            with httpx.Client(transport=httpx.MockTransport(respond), event_hooks={'request': [logger.log_request], 'response': [logger.log_response]}) as client:
                def call():
                    with client.stream('POST', 'https://model.invalid/chat', json={'model': 'mock', 'messages': [], 'tools': []}) as response:
                        self.assertEqual(b''.join(response.iter_bytes()), body)
                    return AIMessage(content='ok')
                store.invoke(call, thread_id='stream')
            row = store.connection.execute('SELECT response_body,decoded_response_body,cache_status FROM model_requests').fetchone()
            self.assertEqual(row['response_body'], compressed)
            self.assertEqual(row['decoded_response_body'], body)
            self.assertEqual(row['cache_status'], 'reported')
            self.assertEqual(store.summary('stream')['cached_tokens'], 50)
            self.assertEqual(store.summary('stream')['pending_requests'], 0)
            store.close()

    def test_atomic_delta_unknown_zero_idempotence_and_no_detail_scan(self):
        with TemporaryDirectory() as directory:
            store = UsageLedger(Path(directory) / 'ledger.sqlite')
            for identifier in ['a', 'b']:
                store.begin(identifier, call_id=identifier, thread_id='session', purpose='chat')
            store.usage('a', {'input_tokens': 100, 'output_tokens': 10, 'cached_tokens': 60}, 'test')
            store.usage('b', {'input_tokens': 200, 'output_tokens': 20, 'cached_tokens': None}, 'test')
            store.usage('a', {'input_tokens': 100, 'output_tokens': 10, 'cached_tokens': 60}, 'test')
            statements = []
            store.connection.set_trace_callback(statements.append)
            totals = store.summary('session')
            store.connection.set_trace_callback(None)
            self.assertFalse(any('model_requests' in sql for sql in statements))
            self.assertEqual(totals['input_tokens'], 300)
            self.assertEqual(totals['cached_tokens'], 60)
            self.assertEqual(totals['uncached_tokens'], 240)
            self.assertEqual(totals['cache_hit_rate'], .2)
            self.assertEqual(totals['cache_unknown_requests'], 1)
            store.usage('b', {'input_tokens': 250, 'output_tokens': 25, 'cached_tokens': 0}, 'test')
            self.assertEqual(store.summary('session')['input_tokens'], 350)
            self.assertEqual(store.summary('session')['cache_unknown_requests'], 0)
            store.close()

    def test_concurrent_updates_restart_and_deletion_tombstone(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'ledger.sqlite'
            store = UsageLedger(path)
            def add(index):
                identifier = str(index)
                store.begin(identifier, call_id=identifier, thread_id='a', purpose='chat')
                store.usage(identifier, {'input_tokens': 10, 'output_tokens': 2, 'cached_tokens': 5}, 'test')
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(add, range(40)))
            self.assertEqual(store.summary('a')['input_tokens'], 400)
            store.close()
            store = UsageLedger(path)
            self.assertEqual(store.summary('a')['pending_requests'], 0)
            self.assertEqual(store.summary('a')['request_count'], 40)
            self.assertEqual(store.summary('b')['request_count'], 0)
            store.delete('a')
            add(99)
            self.assertEqual(store.summary('a')['request_count'], 0)
            store.close()

    def test_history_migration_is_idempotent_and_marks_missing_originals(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            history = HistoryStore(root / 'history.sqlite')
            history.append('a', [{'id': 'm', 'request_usage': {'input_tokens': 50, 'output_tokens': 5, 'cached_tokens': None}}])
            store = UsageLedger(root / 'ledger.sqlite')
            store.migrate(history)
            store.migrate(history)
            self.assertEqual(store.summary('a')['request_count'], 1)
            self.assertTrue(store.summary('a')['historical_incomplete'])
            self.assertIsNone(store.connection.execute('SELECT request_body FROM model_requests').fetchone()[0])
            store.close()
            history.close()

    def test_cancelled_wait_late_response_still_updates_owning_session(self):
        with TemporaryDirectory() as directory:
            store = UsageLedger(Path(directory) / 'ledger.sqlite')
            runner = ModelCallRunner()
            started, release, stop = threading.Event(), threading.Event(), threading.Event()
            def model():
                started.set()
                release.wait(3)
                return AIMessage(content='done', usage_metadata={'input_tokens': 100, 'output_tokens': 1, 'total_tokens': 101})
            def wait():
                with self.assertRaises(RunCancelled):
                    runner.invoke(lambda: store.invoke(model, thread_id='late', purpose='summary'), stop.is_set)
            worker = threading.Thread(target=wait)
            worker.start()
            self.assertTrue(started.wait(2))
            stop.set()
            worker.join(2)
            release.set()
            runner.close()
            self.assertEqual(store.summary('late')['input_tokens'], 100)
            self.assertEqual(store.summary('late')['cache_unknown_requests'], 1)
            store.close()

    def test_raw_http_retry_and_session_api(self):
        calls = []
        responses = []
        def respond(request):
            calls.append(request.content)
            if len(calls) == 1:
                raise httpx.ConnectError('simulated', request=request)
            index = len(calls)
            usage = {'prompt_tokens': 100 if index == 2 else 200, 'completion_tokens': 5, 'total_tokens': 105 if index == 2 else 205}
            if index == 2:
                usage['prompt_cache_hit_tokens'] = 60
            base = {'id': f'r{index}', 'object': 'chat.completion.chunk', 'created': 0, 'model': 'mock'}
            events = [{**base, 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': 'ok'}, 'finish_reason': None}]},
                      {**base, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]},
                      {**base, 'choices': [], 'usage': usage}]
            body = ''.join('data: ' + json.dumps(event) + '\n\n' for event in events) + 'data: [DONE]\n\n'
            responses.append(body.encode())
            return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=body)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            logger = LLMApiLogger(root / 'logs')
            with httpx.Client(transport=httpx.MockTransport(respond), event_hooks={'request': [logger.log_request], 'response': [logger.log_response]}) as transport:
                model = CompatibleChatOpenAI(model='mock', api_key='do-not-save-key', streaming=True, stream_usage=True, http_client=transport, max_retries=1)
                with TestClient(create_app(root, model=model)) as client:
                    thread = client.post('/api/threads').json()['id']
                    for text in ['first', 'second']:
                        response = client.post('/api/chat', data={'thread_id': thread, 'message': text})
                        self.assertIn('"type": "done"', response.text)
                    summary = client.get(f'/api/threads/{thread}/usage').json()
                    self.assertEqual(summary['request_count'], 3)
                    self.assertEqual(summary['input_tokens'], 300)
                    self.assertEqual(summary['cache_hit_rate'], .2)
                    self.assertEqual(summary['cache_unknown_requests'], 2)
                    records = client.get(f'/api/threads/{thread}/model-requests').json()['items']
                    self.assertEqual(len(records), 3)
                    successful = next(row for row in records if row['cached_tokens'] == 60)
                    detail = client.get(f'/api/threads/{thread}/model-requests/{successful["id"]}').json()
                    self.assertEqual(base64.b64decode(detail['request_body_base64']), calls[1])
                    self.assertEqual(base64.b64decode(detail['response_body_base64']), responses[0])
                    self.assertNotIn('do-not-save-key', json.dumps(detail))
                    unknown = next(row for row in records if row['input_tokens'] == 200)
                    self.assertEqual(unknown['cache_status'], 'unknown')
                    other = client.post('/api/threads').json()['id']
                    self.assertEqual(client.get(f'/api/threads/{other}/model-requests/{successful["id"]}').status_code, 404)
                with TestClient(create_app(root, model=model)) as client:
                    self.assertEqual(client.get(f'/api/threads/{thread}/usage').json()['input_tokens'], 300)
