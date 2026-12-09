import tempfile
import time
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.api.library_api import router, library_error
from apps.api.storage import ThreadStore
from liteharness.knowledge.library import DocumentLibrary, LibraryError
from liteharness.knowledge.retrieval import EmbeddingConfig
from liteharness.knowledge.tool import library_search_tool


class LibraryApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.library = DocumentLibrary(root)
        self.addCleanup(self.library.close)
        self.store = ThreadStore(root / 'threads.sqlite')
        self.addCleanup(self.store.close)
        self.project = self.store.create_project('测试项目')['id']
        app = FastAPI()
        app.state.runtime = SimpleNamespace(library=self.library, store=self.store, library_configuration_error=None)
        app.add_exception_handler(LibraryError, library_error)
        app.include_router(router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_upload_move_validate_and_preserve_scope_on_replacement(self):
        response = self.client.post('/api/library/documents', files={'files': ('global.txt', b'global')})
        self.assertEqual(response.status_code, 200)
        document = response.json()[0]
        self.assertIsNone(document['project_id'])
        response = self.client.post('/api/library/documents', data={'project_id': self.project},
                                    files={'files': ('project.txt', b'project')})
        self.assertEqual(response.json()[0]['project_id'], self.project)
        response = self.client.post('/api/library/documents', data={'project_id': 'default'},
                                    files={'files': ('default.txt', b'default')})
        self.assertIsNone(response.json()[0]['project_id'])
        url = f"/api/library/documents/{document['id']}/project"
        self.assertEqual(self.client.patch(url, json={'project_id': 'missing'}).status_code, 404)
        self.assertEqual(self.client.patch(url, json={'project_id': self.project}).status_code, 200)
        response = self.client.put(f"/api/library/documents/{document['id']}", files={'file': ('new.txt', b'new')})
        self.assertEqual(response.json()['project_id'], self.project)
        new_id = response.json()['id']
        self.assertEqual(self.client.patch(f'/api/library/documents/{new_id}/project', json={'project_id': None}).status_code, 200)
        items = self.client.get('/api/library/documents').json()
        self.assertIsNone(next(row for row in items if row['id'] == new_id)['project_id'])
        self.assertEqual(self.client.post('/api/library/documents', data={'project_id': 'missing'},
            files={'files': ('bad.txt', b'bad')}).status_code, 404)
        self.assertEqual(self.client.get('/api/library/search', params={'q': 'x', 'project_id': 'missing'}).status_code, 404)
        self.assertEqual(self.client.get('/api/library/search', params={
            'q': 'x', 'project_id': self.project, 'global_only': True}).status_code, 422)

    def test_search_forwards_exact_scope(self):
        with patch.object(self.library, 'search', return_value=[]) as search:
            response = self.client.get('/api/library/search', params={
                'q': 'x', 'project_id': self.project, 'include_global': False})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(search.call_args.kwargs['project_id'], self.project)
            self.assertFalse(search.call_args.kwargs['include_global'])
            self.assertIsNone(search.call_args.kwargs['recall_limit'])
            self.assertIsNone(search.call_args.kwargs['limit'])
            self.client.get('/api/library/search', params={'q': 'x', 'global_only': True})
            self.assertTrue(search.call_args.kwargs['global_only'])

    def test_upload_notes_match_file_order_and_validate_before_writing(self):
        import json
        response = self.client.post('/api/library/documents',
            data={'notes': json.dumps(['first note', 'second note'])},
            files=[('files', ('same.txt', b'first')), ('files', ('same.txt', b'second'))])
        self.assertEqual(response.status_code, 200)
        first, second = response.json()
        self.assertEqual(first['note'], 'first note')
        self.assertEqual(second['note'], 'second note')
        url = f"/api/library/documents/{first['id']}/note"
        self.assertEqual(self.client.patch(url, json={'note': 'edited'}).json()['note'], 'edited')
        self.assertEqual(self.client.patch(url, json={'note': 'x' * 2001}).status_code, 422)
        self.assertEqual(self.client.patch(url, json={'note': ''}).json()['note'], '')
        for notes in ('not-json', '{}', '[]', '[null]', json.dumps(['x' * 2001])):
            self.assertEqual(self.client.post('/api/library/documents', data={'notes': notes},
                files={'files': ('invalid.txt', b'new-content')}).status_code, 422)
        self.assertEqual(len(self.library.documents()), 2)
        response = self.client.post('/api/library/documents', data={'notes': json.dumps(['duplicate', 'new note'])},
            files=[('files', ('copy.txt', b'first')), ('files', ('new.txt', b'third'))])
        self.assertIn('error', response.json()[0])
        self.assertEqual(response.json()[1]['note'], 'new note')

    def test_page_and_model_tool_share_ranking_with_separate_output_limits(self):
        other = self.store.create_project('其他项目')['id']
        for owner, name in [(None, 'global'), (self.project, 'project'), (other, 'other')]:
            self.library.upload(name + '.txt', (f'PARITYTOKEN {name}\n\n' * 80).encode(), project_id=owner)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and any(row['status'] != 'available' for row in self.library.documents()):
            time.sleep(.01)
        tool = library_search_tool(self.library, project_id=self.project, projects=self.store.projects)
        for options in ({}, {'include_global': False}, {'scope': 'global'}, {'scope': 'all'}, {'project_id': other}):
            expected = json.loads(tool.invoke({'query': 'PARITYTOKEN', **options}))
            response = self.client.get('/api/library/search', params={
                'q': 'PARITYTOKEN', 'scope': 'project', 'current_project_id': self.project, **options})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()[:len(expected)], expected)
            self.assertLessEqual(len(expected), 4)
        default_tool = library_search_tool(self.library, projects=self.store.projects)
        all_results = self.client.get('/api/library/search', params={'q': 'PARITYTOKEN'}).json()
        self.assertGreater(len(all_results), 4)
        self.assertEqual(all_results[:4], json.loads(default_tool.invoke({'query': 'PARITYTOKEN', 'scope': 'all'})))
        config = self.client.get('/api/library/retrieval').json()
        self.assertEqual((config['default_mode'], config['limit']), ('keyword', None))
        self.assertTrue(all(hit['similarity'] is None and hit['fusion_score'] is None for hit in all_results))

    def test_hybrid_scores_reach_both_page_and_model_tool(self):
        config = EmbeddingConfig('test', 'http://127.0.0.1/unused', 2, 'test')

        def embed(_config, texts, stopped=None):
            return [[0.8, 0.6] if text == '备份 SOURCE' else [0.28, 0.96] if text == '备份 OTHER'
                    else [1.0, 0.0] for text in texts]

        with tempfile.TemporaryDirectory() as directory, patch.object(EmbeddingConfig, 'embed', embed):
            library = DocumentLibrary(Path(directory), config)
            try:
                with patch.object(self.client.app.state.runtime, 'library', library):
                    self.assertEqual(self.client.get('/api/library/retrieval').json()['default_mode'], 'hybrid')
                    library.upload('backup.txt', '备份 SOURCE'.encode())
                    library.upload('other.txt', '备份 OTHER'.encode())
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline and any(row['status'] != 'available' for row in library.documents()):
                        time.sleep(.01)
                    self.assertTrue(all(row['status'] == 'available' for row in library.documents()))

                    response = self.client.get('/api/library/search', params={'q': '备份'})
                    self.assertEqual(response.status_code, 200)
                    hits = response.json()
                    self.assertEqual([hit['name'] for hit in hits], ['backup.txt', 'other.txt'])
                    self.assertGreater(hits[0]['bm25_score'], 0)
                    self.assertAlmostEqual(hits[0]['similarity'], 0.8, places=6)
                    self.assertAlmostEqual(hits[1]['similarity'], 0.28, places=6)
                    self.assertIn(hits[1]['fusion_score'], (1 / 61, 1 / 62))
                    self.assertEqual([hit['name'] for hit in library.search('备份', mode='vector')], ['backup.txt'])
                    tool = library_search_tool(library)
                    self.assertEqual(json.loads(tool.invoke({'query': '备份'})), hits)
            finally:
                library.close()
