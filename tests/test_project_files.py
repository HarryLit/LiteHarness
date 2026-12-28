import unittest
import base64
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from fastapi import FastAPI
from starlette.requests import Request

from apps.api.client_environment import DESKTOP_IDENTITY, is_local_request
from apps.api.host_file_picker import host_file_picker_router
from apps.api.main import create_app
from apps.api.runtime import Run
from apps.api.write_approvals import PendingApproval, WriteApprovals
from liteharness.workspaces import OutsideWorkspace
from test_agent import scripted_model


class ProjectFilesTests(unittest.TestCase):
    def test_permission_updates_tools_already_bound_to_child_run(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            root = Path(directory).resolve()
            workspace = root / "workspace"
            workspace.mkdir(exist_ok=True)
            outside = root / "outside.txt"
            outside.write_text("permission test", encoding="utf-8")
            app = create_app(root, model=model)
            with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
                runtime = app.state.runtime
                run = Run("test", model, runtime.registry.default, local_client=True)
                child = Run("child", model, run.choice, parent=run)
                runtime.runs[run.id] = run
                tools = runtime.scoped_tools([str(workspace)], full_access=child.current_full_access, approve=child.approve)
                read_file = next(tool for tool in tools if tool.name == "read_file")
                endpoint = f"/api/runs/{run.id}/permission"
                arguments = {"path": str(outside)}
                try:
                    with self.assertRaises(OutsideWorkspace):
                        read_file.invoke(arguments)
                    self.assertEqual(client.patch(endpoint, json={"permission_mode": "full_access"},
                                                  headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
                    self.assertEqual(client.patch(endpoint, json={"permission_mode": "full_access"}).status_code, 200)
                    self.assertIn("permission test", str(read_file.invoke(arguments)))
                    self.assertEqual(run.events.read(None)[1][0]["permission_mode"], "full_access")
                    self.assertEqual(client.patch(endpoint, json={"permission_mode": "workspace"}).status_code, 200)
                    with self.assertRaises(OutsideWorkspace):
                        read_file.invoke(arguments)
                finally:
                    runtime.runs.pop(run.id)

    def test_desktop_chat_respects_selected_permission_mode(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            app = create_app(Path(directory), model=model)

            @app.middleware("http")
            async def desktop_identity(request, call_next):
                request.scope["liteharness.desktop_identity"] = DESKTOP_IDENTITY
                return await call_next(request)

            with TestClient(app) as client, \
                    patch.object(app.state.runtime.store, "get", return_value=object()), \
                    patch.object(app.state.runtime, "start", return_value=None) as start:
                for requested, expected in ((None, False), ("workspace", False), ("full_access", True)):
                    data = {"thread_id": "test", "message": "hello"}
                    if requested is not None:
                        data["permission_mode"] = requested
                    self.assertEqual(client.post("/api/chat", data=data).status_code, 409)
                    self.assertEqual(start.call_args.kwargs["full_access"], expected)
                    self.assertTrue(start.call_args.kwargs["local_client"])

    def test_host_picker_folder_changes_are_confined_to_workspace(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            workspace, outside = root / "workspace", root / "outside"
            workspace.mkdir(); outside.mkdir()
            (outside / "keep.txt").write_text("keep")
            app = FastAPI()
            with patch.dict("os.environ", {"HOST_FILE_PICKER_ROOTS": f'["{outside.as_posix()}"]'}):
                app.include_router(host_file_picker_router(root))
            with TestClient(app) as client:
                endpoint = "/api/host-file-picker/folders"
                def send(method, **values):
                    return client.request(method, endpoint, json={"root_id": 0, "path": "", **values})
                self.assertEqual(send("POST", name="新文件夹").status_code, 200)
                self.assertEqual(send("POST", name="新文件夹").status_code, 409)
                self.assertEqual(send("POST", name="../outside").status_code, 400)
                self.assertEqual(send("POST", root_id=1, name="bad").status_code, 403)
                self.assertEqual(send("POST", path="../outside", name="bad").status_code, 403)
                self.assertEqual(send("PATCH", path="新文件夹", name="改名").status_code, 200)
                (workspace / "改名" / "child.txt").write_text("content")
                self.assertEqual(send("DELETE", path="").status_code, 403)
                self.assertEqual(send("DELETE", root_id=1, path=".").status_code, 403)
                self.assertEqual(send("DELETE", path="改名").status_code, 200)
                self.assertFalse((workspace / "改名").exists())
                self.assertEqual((outside / "keep.txt").read_text(), "keep")
                try:
                    (workspace / "link").symlink_to(outside, target_is_directory=True)
                except OSError:
                    return
                self.assertEqual(send("POST", path="link", name="bad").status_code, 403)
                self.assertEqual(send("DELETE", path="link").status_code, 403)

    def test_remote_approval_test_mode_allows_http_approval_without_full_access(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            root = Path(directory).resolve()
            with patch.dict("os.environ", {"LITEHARNESS_REMOTE_APPROVAL_TEST_MODE": "1",
                                           "LITEHARNESS_REMOTE_PASSWORD": "test-password"}):
                app = create_app(root, model=model)
            with TestClient(app, base_url="http://liteharness.test", client=("203.0.113.20", 50000)) as client:
                health = client.get("/api/health").json()
                self.assertTrue(health["write_approvals_allowed"])
                self.assertFalse(health["full_access_allowed"])
                self.assertEqual(client.post("/api/chat", data={
                    "thread_id": "unused", "message": "test", "permission_mode": "full_access",
                }).status_code, 403)
                pending = PendingApproval("创建文件", root / "test.txt", False, None)
                approvals = WriteApprovals()
                approvals.pending[pending.id] = pending
                app.state.runtime.runs["test"] = SimpleNamespace(
                    parent=None, local_client=False, approval_enabled=True, stopped=lambda: False, approvals=approvals,
                )
                try:
                    endpoint = "/api/runs/test/write-approvals"
                    self.assertEqual(client.get(endpoint).json(), [pending.public()])
                    decision = endpoint + "/" + pending.id
                    self.assertEqual(client.post(decision, headers={"Sec-Fetch-Site": "cross-site"},
                                                 json={"decision": "once"}).status_code, 403)
                    self.assertEqual(client.post(decision, json={"decision": "once"}).status_code, 200)
                    self.assertEqual(pending.decision, "once")
                finally:
                    app.state.runtime.runs.pop("test")

    def test_remote_operator_can_review_and_approve_a_run_over_https(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            root = Path(directory).resolve()
            with patch.dict("os.environ", {"LITEHARNESS_REMOTE_PASSWORD": "test-password"}):
                app = create_app(root, model=model)
            auth = {"Authorization": "Basic " + base64.b64encode(b"operator:test-password").decode()}
            with TestClient(app, base_url="https://liteharness.test", client=("203.0.113.20", 50000)) as client:
                pending = PendingApproval("创建文件", root / "test.txt", False, None)
                approvals = WriteApprovals()
                approvals.pending[pending.id] = pending
                app.state.runtime.runs["test"] = SimpleNamespace(
                    parent=None, local_client=False, approval_enabled=True, stopped=lambda: False, approvals=approvals,
                )
                endpoint = "/api/runs/test/write-approvals"
                decision = endpoint + "/" + pending.id
                self.assertEqual(client.get(endpoint).status_code, 401)
                self.assertEqual(client.post(decision, json={"decision": "once"}).status_code, 401)
                self.assertEqual(client.get("http://liteharness.test" + endpoint, headers=auth).status_code, 403)
                self.assertTrue(client.get("/api/health", headers=auth).json()["full_access_allowed"])
                self.assertEqual(client.get(endpoint, headers=auth).json(), [pending.public()])
                self.assertEqual(client.post(decision, headers={**auth, "Sec-Fetch-Site": "cross-site"},
                                             json={"decision": "once"}).status_code, 403)
                self.assertEqual(client.post(decision, headers=auth, json={"decision": "once"}).status_code, 200)
                self.assertEqual(pending.decision, "once")
                app.state.runtime.runs.pop("test")

    def test_host_picker_lists_only_allowed_paths_and_returns_no_file_content(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            workspace, shared = root / "workspace", root / "shared"
            (workspace / "文档").mkdir(parents=True)
            shared.mkdir()
            (workspace / "readme.txt").write_text("private text", encoding="utf-8")
            (root / ".env").write_text(f"HOST_FILE_PICKER_ROOTS='[\"{shared.as_posix()}\"]'\n", encoding="utf-8")
            app = FastAPI()
            with patch.dict("os.environ", {"HOST_FILE_PICKER_ROOTS": ""}):
                app.include_router(host_file_picker_router(root))
            self.assertEqual(TestClient(app).get("/api/host-file-picker/roots").json(),
                             [{"id": 0, "name": "workspace", "path": str(workspace)}])
            app = FastAPI()
            with patch.dict("os.environ", {}, clear=True):
                app.include_router(host_file_picker_router(root))
            with TestClient(app, client=("203.0.113.20", 50000)) as client:
                endpoint = "/api/host-file-picker"
                self.assertEqual([item["path"] for item in client.get(endpoint + "/roots").json()],
                                 [str(workspace), str(shared)])
                listing = endpoint + "/directory"
                params = {"root_id": 0}
                self.assertEqual([entry["name"] for entry in client.get(listing, params=params).json()["entries"]], ["文档"])
                result = client.get(listing, params={**params, "mode": "file", "query": "README"}).json()
                self.assertEqual(result["entries"], [
                    {"name": "readme.txt", "path": "readme.txt", "absolute_path": str(workspace / "readme.txt"), "kind": "file"},
                ])
                for path in ("../shared", str(shared)):
                    self.assertEqual(client.get(listing, params={**params, "path": path}).status_code, 403)
                self.assertEqual(client.get(listing, params={"root_id": 42}).status_code, 404)
                try:
                    (workspace / "outside").symlink_to(shared, target_is_directory=True)
                except OSError:
                    return
                self.assertEqual(client.get(listing, params={**params, "path": "outside"}).status_code, 403)
                self.assertEqual([entry["name"] for entry in client.get(listing, params=params).json()["entries"]], ["文档"])

    def test_local_remote_and_forwarded_detection(self):
        def check(peer, host="localhost:8000", **headers):
            values = {"host": host, **headers}
            request = Request({"type": "http", "client": (peer, 1234), "headers": [(k.encode(), v.encode()) for k, v in values.items()]})
            return is_local_request(request)
        self.assertTrue(check("127.0.0.1"))
        self.assertTrue(check("127.0.0.1", "127.0.0.1:8000"))
        self.assertTrue(check("::1"))
        for host in ("", "[::1]:8000", "127.0.0.2:8000", "192.168.1.2:8000", "liteharness.test", "[invalid"):
            with self.subTest(host=host):
                self.assertFalse(check("127.0.0.1", host))
        self.assertFalse(check("192.168.1.2", "localhost:8000"))
        self.assertFalse(check("127.0.0.1", **{"x-forwarded-for": "192.168.1.3, 127.0.0.1"}))
        self.assertFalse(check("127.0.0.1", **{"forwarded": "for=192.168.1.3;proto=http"}))
        self.assertFalse(check("127.0.0.1", **{"forwarded": "for=127.0.0.1;host=remote.example.com"}))
        self.assertFalse(check("127.0.0.1", **{"x-forwarded-host": "remote.example.com"}))
        self.assertFalse(check("127.0.0.1", origin="https://other.example.com"))
        self.assertFalse(check("127.0.0.1", **{"sec-fetch-site": "cross-site"}))

    def test_primary_folder_order_controls_native_open_and_rename_preserves_folders(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            root = Path(directory).resolve()
            a, b = root / "a", root / "b"
            a.mkdir(); b.mkdir()
            with TestClient(create_app(root, model=model), base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
                self.assertTrue(client.get("/api/files/environment").json()["native_open"])
                project = client.post("/api/projects", json={"name": "test", "folders": [str(a), str(b)]}).json()
                endpoint = f"/api/files/projects/{project['id']}"
                with patch("apps.api.project_files.open_native") as launch:
                    self.assertEqual(client.post(endpoint + "/open").status_code, 200)
                    launch.assert_called_once_with(a)
                changed = client.patch(f"/api/projects/{project['id']}", json={"name": "test", "folders": [str(b), str(a)]}).json()
                self.assertEqual(changed["effective_folders"], [str(b), str(a)])
                with patch("apps.api.project_files.open_native") as launch:
                    client.post(endpoint + "/open")
                    launch.assert_called_once_with(b)
                renamed = client.patch(f"/api/projects/{project['id']}", json={"name": "renamed"}).json()
                self.assertEqual(renamed["folders"], [str(b), str(a)])
                with patch("apps.api.project_files.open_native", side_effect=OSError("unavailable")):
                    self.assertEqual(client.post(endpoint + "/open").status_code, 503)

    def test_remote_native_actions_denied_but_directory_and_download_work(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            root = Path(directory).resolve()
            files = root / "source"
            files.mkdir(); (files / "docs").mkdir(); (files / "docs" / "readme.txt").write_text("你好，项目文件。", encoding="utf-8")
            with TestClient(create_app(root, model=model), client=("203.0.113.20", 50000)) as client:
                self.assertEqual(client.get("/api/files/environment").json()["access"], "remote")
                project = client.post("/api/projects", json={"name": "remote", "folders": [str(files)]}).json()
                endpoint = f"/api/files/projects/{project['id']}"
                with patch("apps.api.project_files.open_native") as native, patch("apps.api.folder_picker.subprocess.run") as picker:
                    self.assertEqual(client.post(endpoint + "/open").status_code, 403)
                    self.assertEqual(client.post("/api/folders/pick").status_code, 403)
                    native.assert_not_called(); picker.assert_not_called()
                listing = client.get(endpoint).json()
                self.assertEqual(listing["entries"][0]["name"], "docs")
                self.assertEqual(client.get(endpoint, params={"path": "docs"}).json()["entries"][0]["name"], "readme.txt")
                preview = client.get(endpoint + "/content", params={"path": "docs/readme.txt"}).json()
                self.assertEqual(preview["text"], "你好，项目文件。")
                self.assertFalse(preview["binary"])
                self.assertEqual(client.get(endpoint + "/download", params={"path": "docs/readme.txt"}).content.decode(), "你好，项目文件。")

    def test_path_root_and_symlink_escape_rejected(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            root = Path(directory).resolve()
            a, b = root / "a", root / "b"
            a.mkdir(); b.mkdir(); (b / "private.txt").write_text("private")
            with TestClient(create_app(root, model=model)) as client:
                project = client.post("/api/projects", json={"name": "bounded", "folders": [str(a), str(b)]}).json()
                endpoint = f"/api/files/projects/{project['id']}"
                for path in ("../b/private.txt", str(b / "private.txt")):
                    for suffix in ("", "/content", "/download"):
                        self.assertEqual(client.get(endpoint + suffix, params={"path": path}).status_code, 403)
                self.assertEqual(client.get(endpoint + "/content", params={"path": "private.txt", "root_index": 1}).status_code, 200)
                self.assertEqual(client.get(endpoint, params={"root_index": 2}).status_code, 404)
                self.assertEqual(client.get(endpoint, params={"root_index": -1}).status_code, 422)
                self.assertEqual(client.get("/api/files/projects/missing").status_code, 404)
                try:
                    (a / "outside").symlink_to(b, target_is_directory=True)
                except OSError:
                    return
                self.assertTrue(client.get(endpoint).json()["entries"][0]["blocked"])
                self.assertEqual(client.get(endpoint + "/content", params={"path": "outside/private.txt"}).status_code, 403)

    def test_large_utf8_preview_and_binary_file(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            root = Path(directory).resolve()
            files = root / "files"
            files.mkdir(); (files / "large.txt").write_text("中文" * 50000, encoding="utf-8"); (files / "binary.dat").write_bytes(b"abc\0xyz")
            with TestClient(create_app(root, model=model)) as client:
                project = client.post("/api/projects", json={"name": "previews", "folders": [str(files)]}).json()
                endpoint = f"/api/files/projects/{project['id']}/content"
                large = client.get(endpoint, params={"path": "large.txt"}).json()
                self.assertTrue(large["truncated"]); self.assertFalse(large["binary"])
                self.assertTrue(large["text"].startswith("中文"))
                self.assertTrue(client.get(endpoint, params={"path": "binary.dat"}).json()["binary"])
