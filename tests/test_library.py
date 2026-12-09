import sqlite3
import json
import tempfile
import time
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from liteharness.knowledge.library import DocumentLibrary, LibraryError
from liteharness.knowledge.retrieval import EmbeddingConfig
from liteharness.knowledge.tool import library_search_tool


class LibraryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name)
        self.store = DocumentLibrary(self.data)
        self.addCleanup(lambda: self.store.close())

    def wait_for(self, status):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            items = self.store.documents()
            if items and items[0]["status"] == status:
                return items[0]
            time.sleep(.01)
        self.fail(f"未进入 {status} 状态")

    def test_interrupted_parse_can_be_retried_without_reupload(self):
        document = self.store.upload("说明.md", "# 部署\n请备份。".encode())["id"]
        self.wait_for("available")
        self.store.close()
        with closing(sqlite3.connect(self.data / "library.sqlite")) as db, db:
            db.execute("UPDATE documents SET status='parsing', body=NULL WHERE id=?", (document,))
        self.store = DocumentLibrary(self.data)
        self.assertIn("中断", self.wait_for("failed")["error"])
        self.store.retry(document)
        self.wait_for("available")
        self.assertEqual(self.store.document_text(document)["text"], "# 部署\n请备份。")

    def test_duplicate_and_cleanup_retry(self):
        document = self.store.upload("../guide.txt", b"backup")["id"]
        self.wait_for("available")
        with self.assertRaisesRegex(LibraryError, "重复"):
            self.store.upload("copy.md", b"backup")

        with patch("liteharness.knowledge.library.shutil.rmtree", side_effect=PermissionError):
            with self.assertRaisesRegex(LibraryError, "重试"):
                self.store.delete_document(document)
        self.assertEqual(self.store.documents()[0]["status"], "deleting")
        with self.assertRaisesRegex(LibraryError, "暂不可查看"):
            self.store.document_text(document)
        self.store.delete_document(document)
        self.assertEqual(self.store.documents(), [])
        self.assertFalse((self.data / "library_files" / document).exists())

    def test_project_search_move_and_replacement_are_immediate(self):
        global_id = self.store.upload('global.txt', b'NEEDLE global')['id']
        first = self.store.upload('first.txt', b'NEEDLE first', project_id='first')['id']
        second = self.store.upload('second.txt', b'NEEDLE second', project_id='second')['id']
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and any(row['status'] != 'available' for row in self.store.documents()):
            time.sleep(.01)
        def ids(**kwargs):
            return {hit['document_id'] for hit in self.store.search('NEEDLE', **kwargs)}
        self.assertEqual(ids(project_id='first'), {global_id, first})
        self.assertEqual(ids(project_id='first', include_global=False), {first})
        self.assertEqual(ids(global_only=True), {global_id})
        self.assertEqual(ids(), {global_id, first, second})
        self.store.set_project(first, 'second')
        self.assertEqual(ids(project_id='first', include_global=False), set())
        self.assertEqual(ids(project_id='second', include_global=False), {first, second})
        replacement = self.store.upload('updated.txt', b'NEEDLE updated', replaces=first)
        self.assertEqual(replacement['project_id'], 'second')
        self.store.set_project(second, None)
        self.assertIn(second, ids(global_only=True))
        self.store.close()
        self.store = DocumentLibrary(self.data)
        self.assertIsNone(next(row for row in self.store.documents() if row['id'] == second)['project_id'])

    def test_duplicate_is_per_owner_and_conflicting_move_is_rejected(self):
        global_id = self.store.upload('global.txt', b'same')['id']
        project_id = self.store.upload('project.txt', b'same', project_id='first')['id']
        with self.assertRaisesRegex(LibraryError, '重复'):
            self.store.upload('duplicate.txt', b'same', project_id='first')
        with self.assertRaisesRegex(LibraryError, '已有相同'):
            self.store.set_project(project_id, None)
        self.assertEqual({row['id'] for row in self.store.documents()}, {global_id, project_id})

    def test_default_project_is_global_and_legacy_default_ownership_migrates(self):
        document = self.store.upload('default.txt', b'DEFAULTTOKEN', project_id='default')
        self.assertIsNone(document['project_id'])
        self.wait_for('available')
        self.assertEqual(self.store.search('DEFAULTTOKEN', project_id='default')[0]['project_id'], None)
        self.store.set_project(document['id'], 'first')
        self.store.set_project(document['id'], 'default')
        self.assertIsNone(self.store.documents()[0]['project_id'])
        self.store.close()
        with closing(sqlite3.connect(self.data / 'library.sqlite')) as db, db:
            db.execute("UPDATE documents SET project_id='default' WHERE id=?", (document['id'],))
        self.store = DocumentLibrary(self.data)
        self.assertIsNone(self.store.documents()[0]['project_id'])
        self.assertEqual(self.store.search('DEFAULTTOKEN', global_only=True)[0]['document_id'], document['id'])

    def test_notes_persist_edit_clear_and_survive_replacement(self):
        document = self.store.upload('noted.md', b'NOTETOKEN', note='  original note  ')
        self.assertEqual(document['note'], 'original note')
        self.wait_for('available')
        self.assertEqual(self.store.search('NOTETOKEN')[0]['note'], 'original note')
        self.store.set_note(document['id'], 'updated note')
        self.assertEqual(self.store.document_text(document['id'])['note'], 'updated note')
        replacement = self.store.upload('updated.md', b'UPDATEDTOKEN', replaces=document['id'])
        self.assertEqual(replacement['note'], 'updated note')
        self.wait_for('available')
        self.store.close()
        self.store = DocumentLibrary(self.data)
        self.assertEqual(self.store.documents()[0]['note'], 'updated note')
        self.store.set_note(replacement['id'], '')
        self.assertEqual(self.store.search('UPDATEDTOKEN')[0]['note'], '')
        with self.assertRaisesRegex(LibraryError, '最多'):
            self.store.set_note(replacement['id'], 'x' * 2001)

    def test_tool_scope_defaults_and_explicit_project(self):
        tool = library_search_tool(self.store, project_id='first', projects=lambda: [
            {'id': 'first', 'name': '第一项目'}, {'id': 'second', 'name': '第二项目'}])
        self.assertIn('第二项目', tool.description)
        with patch.object(self.store, 'search', return_value=[]) as search:
            self.assertEqual(json.loads(tool.invoke({'query': 'test'})), [])
            self.assertEqual(search.call_args.kwargs['project_id'], 'first')
            tool.invoke({'query': 'test', 'project_id': 'second', 'include_global': False})
            self.assertEqual(search.call_args.kwargs['project_id'], 'second')
            self.assertFalse(search.call_args.kwargs['include_global'])
            tool.invoke({'query': 'test', 'scope': 'global'})
            self.assertTrue(search.call_args.kwargs['global_only'])
            tool.invoke({'query': 'test', 'scope': 'all'})
            self.assertIsNone(search.call_args.kwargs['project_id'])
            with self.assertRaisesRegex(LibraryError, '不存在'):
                tool.invoke({'query': 'test', 'project_id': 'missing'})
            with self.assertRaisesRegex(LibraryError, '仅 project'):
                tool.invoke({'query': 'test', 'scope': 'all', 'project_id': 'first'})

    def test_existing_documents_migrate_to_global_without_losing_body_or_index(self):
        document = self.store.upload('legacy.txt', b'LEGACYTOKEN')['id']
        self.wait_for('available')
        self.store.close()
        with closing(sqlite3.connect(self.data / 'library.sqlite')) as db, db:
            db.executescript('''
                ALTER TABLE documents RENAME TO documents_new;
                CREATE TABLE documents (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, digest TEXT NOT NULL UNIQUE,
                    size INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                    error TEXT, body TEXT, index_version TEXT);
                INSERT INTO documents SELECT id,name,digest,size,status,error,body,index_version FROM documents_new;
                DROP TABLE documents_new;
            ''')
        self.store = DocumentLibrary(self.data)
        self.assertIsNone(self.store.documents()[0]['project_id'])
        self.assertEqual(self.store.document_text(document)['text'], 'LEGACYTOKEN')
        self.assertEqual(self.store.search('LEGACYTOKEN', global_only=True)[0]['document_id'], document)
        self.store.upload('copy.txt', b'LEGACYTOKEN', project_id='first')

    def test_keyword_vector_and_hybrid_search_shared_documents(self):
        self.store.close()
        embedding = EmbeddingConfig("test", "http://127.0.0.1/unused", 3, "test")

        def embed(_config, texts, stopped=lambda: False):
            return [[1., 0., 0.] if "备份" in text or "保留副本" in text
                    else [0., 1., 0.] if "日志" in text else [0., 0., 1.] for text in texts]

        with patch.object(EmbeddingConfig, "embed", embed):
            self.store = DocumentLibrary(self.data, embedding)
            first = self.store.upload("安装.md", "部署前备份数据库，代码 OPS42。".encode(), project_id='first')["id"]
            second = self.store.upload("日志.md", "日志保存在另外的目录。".encode(), project_id='second')["id"]
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and any(row["status"] != "available" for row in self.store.documents()):
                time.sleep(.01)
            self.assertEqual([item["document_id"] for item in self.store.search("OPS42", "keyword")], [first])
            self.assertEqual([item["document_id"] for item in self.store.search("保留副本", "vector")], [first])
            self.assertEqual([item["document_id"] for item in self.store.search("日志", "hybrid")], [second])
            self.assertIsNone(self.store.search('OPS42', 'keyword')[0]['similarity'])
            self.assertAlmostEqual(self.store.search('保留副本', 'vector')[0]['similarity'], 1.0)
            self.assertAlmostEqual(self.store.search('日志', 'hybrid')[0]['similarity'], 1.0)
            self.assertEqual(self.store.search("无关", "vector"), [])
            for mode in ('keyword', 'vector', 'hybrid'):
                self.assertEqual(self.store.search('备份', mode, project_id='second', include_global=False), [])
                self.assertEqual(self.store.search('备份', mode, global_only=True), [])
                self.assertEqual(self.store.search('备份', mode, project_id='first')[0]['document_id'], first)
            self.store.delete_document(first)
            self.assertEqual(self.store.search("备份", "hybrid"), [])

    def test_tool_caps_each_retriever_before_fusion(self):
        self.store.close()
        embedding = EmbeddingConfig('test', 'http://127.0.0.1/unused', 2, 'test')
        with patch.object(EmbeddingConfig, 'embed', side_effect=lambda texts, *_: [[1.0, 0.0]] * len(texts)):
            self.store = DocumentLibrary(self.data, embedding)
            self.store.upload('notes.txt', b'RECALLTOKEN test paragraph\n\n' * 500)
            self.wait_for('available')
            for mode in ('keyword', 'vector'):
                with self.subTest(mode=mode):
                    self.assertGreater(len(self.store.search('RECALLTOKEN', mode, limit=None)), 10)
                    hits = self.store.search('RECALLTOKEN', mode, limit=None, recall_limit=10)
                    self.assertEqual(len(hits), 10)
            with patch.object(self.store.index, 'search', wraps=self.store.index.search) as search:
                tool = library_search_tool(self.store)
                hits = json.loads(tool.invoke({'query': 'RECALLTOKEN'}))
                self.assertEqual(search.call_args.kwargs['recall_limit'], 10)
                self.assertEqual(len(hits), 4)

    def test_docx_and_pdf_extract_and_replacement_keeps_source_status(self):
        word = Document()
        word.add_heading("安装手册")
        word.add_paragraph("部署前完成密码轮换。")
        buffer = BytesIO()
        word.save(buffer)
        document = self.store.upload("手册.docx", buffer.getvalue())["id"]
        self.wait_for("available")
        self.assertIn("密码轮换", self.store.document_text(document)["text"])

        pdf = PdfWriter()
        pdf.add_blank_page(width=200, height=200)
        page = pdf.add_blank_page(width=200, height=200)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        content = DecodedStreamObject()
        content.set_data(b"BT /F1 12 Tf 10 100 Td (CHECKPOINT) Tj ET")
        page.replace_contents(content)
        buffer = BytesIO()
        pdf.write(buffer)
        replacement = self.store.upload("手册.pdf", buffer.getvalue(), replaces=document)["id"]
        self.wait_for("available")
        self.assertEqual(self.store.source_status(document), "updated")
        self.assertEqual(self.store.search("密码轮换"), [])
        hit, = self.store.search("CHECKPOINT")
        self.assertEqual((hit["document_id"], hit["page"]), (replacement, 2))
        self.store.delete_document(replacement)
        self.assertEqual(self.store.source_status(replacement), "deleted")

    def test_embedding_configuration_change_requires_reindex(self):
        document = self.store.upload("说明.md", "数据库备份".encode())["id"]
        self.wait_for("available")
        self.store.close()
        self.store = DocumentLibrary(self.data, EmbeddingConfig("version-two", "http://127.0.0.1/unused", 2, "test"))
        self.assertEqual(self.wait_for("stale")["id"], document)
        self.assertEqual(self.store.document_text(document)["text"], "数据库备份")
        with self.assertRaisesRegex(LibraryError, "暂无可检索"):
            self.store.search("备份", "keyword")
        with patch.object(EmbeddingConfig, "embed", return_value=[[1., 0.]]):
            self.assertEqual(self.store.reindex(only_stale=True), 1)
            self.wait_for("available")
            self.assertEqual(self.store.search("备份", "vector")[0]["document_id"], document)


    def test_removes_empty_legacy_schema(self):
        self.store.close()
        with closing(sqlite3.connect(self.data / "library.sqlite")) as db, db:
            db.executescript("""
                DROP TABLE documents;
                CREATE TABLE libraries (id TEXT PRIMARY KEY);
                INSERT INTO libraries VALUES ('legacy');
                CREATE TABLE documents (id TEXT PRIMARY KEY, library_id TEXT REFERENCES libraries(id));
            """)
        self.store = DocumentLibrary(self.data)
        self.assertEqual(self.store.documents(), [])
        with closing(sqlite3.connect(self.data / "library.sqlite")) as db:
            self.assertNotIn("library_id", {row[1] for row in db.execute("PRAGMA table_info(documents)")})
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='libraries'").fetchone())
