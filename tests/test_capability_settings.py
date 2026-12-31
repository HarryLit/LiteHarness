import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from apps.api.main import create_app
from liteharness.skills import SkillCatalog
from test_agent import scripted_model


class CapabilitySettingsTests(unittest.TestCase):
    def test_skill_crud_disable_and_restart(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            root = Path(directory)
            body = {"name": "测试---方法", "description": "处理测试任务", "content": "## 步骤\n检查结果", "enabled": True}
            with TestClient(create_app(root, model=model)) as client:
                self.assertEqual(client.get('/api/settings/skills').json()['items'], [])
                self.assertEqual(client.put('/api/settings/skills/demo', json=body).status_code, 200)
                result = client.get('/api/settings/skills').json()
                self.assertTrue(result['restart_required'])
                self.assertEqual(result['items'][0]['content'], body['content'])
                self.assertEqual(client.get('/api/capabilities').json()['skills'], [])
                self.assertEqual(client.put('/api/settings/skills/demo', json={**body, 'enabled': False}).status_code, 200)
                self.assertEqual(SkillCatalog(root / 'skills').catalog(), [])
                self.assertEqual(client.put('/api/settings/skills/demo', json={**body, 'name': ' '}).status_code, 422)
                self.assertEqual(client.put('/api/settings/skills/Bad', json=body).status_code, 422)
                self.assertEqual(client.put('/api/settings/skills/demo', json={**body, 'content': '中' * 20000}).status_code, 422)
            with TestClient(create_app(root, model=model)) as client:
                self.assertFalse(client.get('/api/settings/skills').json()['restart_required'])
                self.assertFalse(client.get('/api/settings/skills').json()['items'][0]['enabled'])
                client.put('/api/settings/skills/demo', json=body)
            with TestClient(create_app(root, model=model)) as client:
                self.assertEqual(client.get('/api/capabilities').json()['skills'][0]['id'], 'demo')
                (root / 'skills/demo/notes.txt').write_text('keep', encoding='utf-8')
                self.assertEqual(client.delete('/api/settings/skills/demo').status_code, 200)
                self.assertEqual((root / 'skills/demo/notes.txt').read_text(), 'keep')

    def test_mcp_crud_validation_and_no_launch_on_save(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            root = Path(directory)
            body = {'command': 'does-not-exist-capability-test', 'args': ['one', 'two'], 'cwd': '.', 'enabled': True, 'timeout_seconds': 10, 'env': {'DEMO': 'value'}, 'env_from': ['DEMO_TOKEN']}
            with TestClient(create_app(root, model=model), base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
                self.assertEqual(client.get('/api/settings/mcp').json()['servers'], {})
                self.assertEqual(client.put('/api/settings/mcp/demo', json=body).status_code, 200)
                result = client.get('/api/settings/mcp').json()
                self.assertEqual(result['servers']['demo'], body)
                self.assertTrue(result['restart_required'])
                self.assertEqual(result['statuses'], [])
                self.assertEqual(client.put('/api/settings/mcp/demo', json={**body, 'timeout_seconds': 121}).status_code, 422)
                self.assertEqual(client.put('/api/settings/mcp/demo', json={**body, 'env': {'X': 2}}).status_code, 422)
                self.assertEqual(client.put('/api/settings/mcp/Bad', json=body).status_code, 422)
                self.assertEqual(client.delete('/api/settings/mcp/demo').status_code, 200)
                self.assertEqual(json.loads((root / 'mcp.json').read_text())['servers'], {})
                (root / 'mcp.json').write_text('{bad', encoding='utf-8')
                self.assertEqual(client.get('/api/settings/mcp').status_code, 422)
                self.assertEqual(client.put('/api/settings/mcp/demo', json=body).status_code, 422)
                self.assertEqual((root / 'mcp.json').read_text(), '{bad')

    def test_import_skill_bundle_and_keep_metadata_on_edit(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            root = Path(directory)
            app = create_app(root, model=model)
            document = b"---\nname: imported-skill\ndescription: Read a guide\nlicense: MIT\n---\nUse the guide."
            with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
                def upload(paths):
                    return client.post("/api/settings/skills/import", data={"paths": json.dumps(paths)}, files=[
                        ("files", ("SKILL.md", document)), ("files", ("guide.md", b"Guide text")),
                    ])
                self.assertEqual(upload(["SKILL.md", "../guide.md"]).status_code, 422)
                self.assertEqual(upload(["SKILL.md", "references/guide.md"]).json()["id"], "imported-skill")
                self.assertEqual(upload(["SKILL.md", "references/guide.md"]).status_code, 409)
                folder = root / "skills" / "imported-skill"
                self.assertEqual((folder / "SKILL.md").read_bytes(), document)
                item = client.get("/api/settings/skills").json()["items"][0]
                self.assertEqual(client.put("/api/settings/skills/imported-skill", json={**item, "enabled": False}).status_code, 200)
                self.assertIn("license: MIT", (folder / "SKILL.md").read_text())
                client.put("/api/settings/skills/imported-skill", json=item)
                read_skill = SkillCatalog(root / "skills").tool()
                self.assertEqual(read_skill.invoke({"skill_id": "imported-skill", "resource": "references/guide.md"}), "Guide text")
                with self.assertRaises(ValueError):
                    read_skill.invoke({"skill_id": "imported-skill", "resource": "../guide.md"})

    def test_http_config_can_be_saved_and_requires_a_valid_url(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            app = create_app(Path(directory), model=model)
            endpoint = "/api/settings/mcp/remote"
            body = {"transport": "http", "url": "https://example.test/mcp",
                    "headers": {"Authorization": "Bearer ${TEST_TOKEN}"}}
            with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
                self.assertEqual(client.put(endpoint, json=body).status_code, 200)
                stored = client.get("/api/settings/mcp").json()
                self.assertEqual(stored["servers"]["remote"]["headers"], body["headers"])
                self.assertEqual(stored["statuses"], [])
                self.assertEqual(client.put(endpoint, json={**body, "url": "file:///tmp/service"}).status_code, 422)
                self.assertEqual(client.put(endpoint, json={**body, "headers": {"X-Test": "broken\nvalue"}}).status_code, 422)
            with TestClient(app, base_url="http://liteharness.test", client=("203.0.113.2", 50000)) as client:
                self.assertEqual(client.get("/api/settings/mcp").status_code, 403)
                self.assertEqual(client.put(endpoint, json=body).status_code, 403)
