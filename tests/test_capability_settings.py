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
            with TestClient(create_app(root, model=model)) as client:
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
