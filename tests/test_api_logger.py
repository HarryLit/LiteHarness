import json
import tempfile
import unittest
from pathlib import Path

import httpx
from openai import OpenAI

from liteharness.api_logger import LLMApiLogger, _merge_sse_response


def event(value):
    return 'data: ' + json.dumps(value) + '\n\n'


class LoggerMergeTests(unittest.TestCase):
    def test_unknown_events_keep_raw_without_claiming_model_error(self):
        body = event({'type': 'vendor.custom', 'text': 'answer'}) + 'data: [DONE]\n\n'
        result = _merge_sse_response(body, complete=True)
        self.assertTrue(result['complete'])
        self.assertFalse(result['merged'])
        self.assertEqual(result['body'], body)
        self.assertEqual(result['event_count'], 1)
        self.assertNotIn('error', result)

    def test_empty_or_interrupted_stream_is_distinguished(self):
        result = _merge_sse_response('', complete=False)
        self.assertFalse(result['complete'])
        self.assertEqual(result['event_count'], 0)
        self.assertEqual(result['body'], '')

    def test_invalid_chunk_keeps_diagnostics_and_original(self):
        body = event({'choices': None})
        result = _merge_sse_response(body, complete=True)
        self.assertTrue(result['parse_errors'])
        self.assertEqual(result['body'], body)
        self.assertTrue(result['complete'])

    def test_valid_response_and_usage_still_merge(self):
        base = {'id': 'test', 'object': 'chat.completion.chunk', 'created': 0, 'model': 'test'}
        body = event({**base, 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': 'hello'}, 'finish_reason': None}]})
        body += event({**base, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 100, 'completion_tokens': 1, 'total_tokens': 101, 'prompt_cache_hit_tokens': 64}})
        result = _merge_sse_response(body, complete=True)
        self.assertEqual(result['choices'][0]['message']['content'], 'hello')
        self.assertEqual(result['usage']['prompt_cache_hit_tokens'], 64)
        self.assertNotIn('log_diagnostics', result)

    def test_zstd_stream_logs_completion_before_compressed_frame_ends(self):
        try:
            import zstandard
        except ImportError:
            self.skipTest('需要 HTTPX 的可选 zstd 解码依赖')

        chunk = {
            'id': 'test', 'object': 'chat.completion.chunk', 'created': 0, 'model': 'test',
            'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': '你好'},
                         'finish_reason': 'stop'}],
        }
        sse = event(chunk) + 'data: [DONE]\n\n'
        frame = zstandard.ZstdCompressor(write_checksum=True).compress(sse.encode())

        class ResponseStream(httpx.SyncByteStream):
            def __iter__(self):
                yield frame[:-4]
                raise AssertionError('读到 [DONE] 后不应继续读取压缩帧校验和')

        for log_sse in (False, True):
            with self.subTest(log_sse=log_sse), tempfile.TemporaryDirectory() as directory:
                logger = LLMApiLogger(Path(directory), log_sse=log_sse)
                transport = httpx.MockTransport(lambda _: httpx.Response(
                    200, headers={'content-type': 'text/event-stream', 'content-encoding': 'zstd'},
                    stream=ResponseStream(),
                ))
                with httpx.Client(transport=transport, event_hooks={
                    'request': [logger.log_request], 'response': [logger.log_response],
                }) as http_client:
                    client = OpenAI(api_key='test', base_url='https://example.test', http_client=http_client)
                    with client.chat.completions.create(model='test', messages=[], stream=True) as stream:
                        self.assertEqual(list(stream)[0].choices[0].delta.content, '你好')

                result = json.loads((logger.directory / '002_res.json').read_bytes())
                if log_sse:
                    self.assertTrue(result['complete'])
                    self.assertEqual(result['body'], sse)
                else:
                    self.assertEqual(result['choices'][0]['message']['content'], '你好')
                    self.assertNotIn('complete', result)
