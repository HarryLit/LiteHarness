import json
import os
import threading
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import ToolException
from PIL import Image

from liteharness.tools.browser import BrowserSession
from liteharness.tools.desktop import DesktopSession


class FormHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"""<title>Test form</title><form><label>Name <input name=name></label>
        <button type=submit>Submit</button></form>
        <script>document.querySelector('form').onsubmit = e => {
          e.preventDefault(); document.body.innerText = 'Received ' + new FormData(e.target).get('name');
        }</script>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class BrowserTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("LITEHARNESS_TEST_BROWSER") == "1", "Requires a local Chromium browser")
    def test_real_browser_form_and_observation_ids(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), FormHandler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with patch.dict(os.environ, {"LITEHARNESS_BROWSER_HEADLESS": "1"}), closing(BrowserSession()) as browser:
                    tools = {item.name: item for item in browser.tools()}
                    opened = tools["browser_open"].invoke({"url": f"http://127.0.0.1:{server.server_port}"})
                    field, button = opened["elements"]
                    filled = tools["browser_fill"].invoke({"element_id": field["id"], "text": "测试姓名"})
                    with self.assertRaisesRegex(ToolException, "元素 ID 已失效"):
                        tools["browser_click"].invoke({"element_id": button["id"]})
                    submitted = tools["browser_click"].invoke({"element_id": filled["elements"][1]["id"]})
                    self.assertIn("Received 测试姓名", submitted["text"])
                    with self.assertRaisesRegex(ToolException, "HTTP"):
                        tools["browser_open"].invoke({"url": "file:///sample.txt"})
            finally:
                server.shutdown()
                worker.join(3)
        self.assertIsNone(browser.process)


@unittest.skipUnless(os.name == "nt", "Windows desktop tools")
class DesktopTests(unittest.TestCase):
    def test_observation_is_visual_input_and_input_requires_same_window(self):
        from contextlib import nullcontext

        desktop = DesktopSession()
        bounds = (100, 100, 260, 220)
        tools = {item.name: item for item in desktop.tools()}
        with (
            patch("liteharness.tools.desktop._window_coordinates", nullcontext),
            patch("win32gui.GetAncestor", return_value=10),
            patch("win32gui.GetWindowText", return_value="Test editor"),
            patch.object(desktop, "_check", return_value=(10, bounds)) as check,
            patch("PIL.ImageGrab.grab", return_value=Image.new("RGB", (160, 120))),
            patch("liteharness.tools.desktop._type_unicode") as write,
        ):
            observation = tools["desktop_observe"].invoke({})
            self.assertEqual((observation["width"], observation["height"]), (160, 120))
            result = ToolMessage(content=json.dumps(observation), name="desktop_observe", tool_call_id="observe")
            messages = [HumanMessage(content="Type in editor"), AIMessage(content=""), result]
            self.assertTrue(desktop.add_observation(messages)[-1].content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
            self.assertNotIn("base64", result.text)
            check.return_value = (11, bounds)
            with self.assertRaisesRegex(ToolException, "窗口已切换或移动"):
                tools["desktop_type_text"].invoke({"observation_id": observation["observation_id"], "text": "测试"})
            write.assert_not_called()
            check.return_value = (10, bounds)
            with patch("PIL.ImageGrab.grab", return_value=Image.new("RGB", (160, 120))):
                latest = tools["desktop_observe"].invoke({})
            tools["desktop_type_text"].invoke({"observation_id": latest["observation_id"], "text": "测试"})
            write.assert_called_once_with("测试")

    @unittest.skipUnless(os.environ.get("LITEHARNESS_TEST_DESKTOP") == "1", "Requires an interactive Windows desktop")
    def test_native_window_chinese_input_and_save(self):
        import tkinter as tk
        import time
        from pathlib import Path
        from tempfile import TemporaryDirectory

        import win32api
        import win32gui

        original_pointer = win32api.GetCursorPos()
        root = tk.Tk()
        root.title("LiteHarness controlled desktop fixture")
        root.geometry("360x200+160+160")
        root.attributes("-topmost", True)
        editor = tk.Text(root)
        editor.pack(fill="both", expand=True)
        tools = {item.name: item for item in DesktopSession().tools()}

        def pump():
            for _ in range(8):
                root.update()
                time.sleep(0.02)

        try:
            with TemporaryDirectory() as directory:
                path = Path(directory) / "desktop.txt"
                editor.bind("<Control-s>", lambda _: path.write_text(editor.get("1.0", "end-1c"), encoding="utf-8"))
                editor.focus_force()
                pump()
                target = win32gui.GetAncestor(root.winfo_id(), 2)
                if win32gui.GetForegroundWindow() != target:
                    try:
                        win32gui.SetForegroundWindow(target)
                    except win32gui.error:
                        pass
                    pump()
                if win32gui.GetForegroundWindow() != target:
                    self.skipTest("The process cannot activate its own desktop fixture.")
                win32api.SetCursorPos((200, 220))
                first = tools["desktop_observe"].invoke({})
                self.assertIn("controlled desktop fixture", first["title"])
                tools["desktop_click"].invoke({"observation_id": first["observation_id"], "x": 45, "y": 65})
                pump()
                second = tools["desktop_observe"].invoke({})
                tools["desktop_type_text"].invoke({"observation_id": second["observation_id"], "text": "桌面验证"})
                pump()
                third = tools["desktop_observe"].invoke({})
                tools["desktop_hotkey"].invoke({"observation_id": third["observation_id"], "keys": ["ctrl", "s"]})
                pump()
                self.assertEqual(path.read_text(encoding="utf-8"), "桌面验证")
        finally:
            root.destroy()
            win32api.SetCursorPos(original_pointer)
