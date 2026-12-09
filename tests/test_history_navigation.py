import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from apps.api.history import HistoryStore


class HistoryNavigationTests(unittest.TestCase):
    def test_index_and_bidirectional_window_are_isolated_and_bounded(self):
        with TemporaryDirectory() as directory:
            store = HistoryStore(Path(directory) / "history.sqlite")
            try:
                messages = [{"id": f"m{i}", "role": "user" if i % 2 == 0 else "assistant",
                             "content": f"message {i}", "images": []} for i in range(120)]
                store.append("first", messages)
                store.append("other", [{"id": "secret", "role": "user", "content": "other", "images": []}])
                index = store.user_index("first")
                self.assertEqual(len(index), 60)
                self.assertEqual(index[10]["id"], "m20")
                self.assertEqual(index[10]["reply_preview"], "message 21")
                self.assertIsNone(store.window("first", around="secret", limit=10))
                self.assertIsNone(store.window("first", around="m21", limit=10))
                page = store.window("first", around="m60", limit=10)
                self.assertEqual([m["id"] for m in page["messages"]], [f"m{i}" for i in range(55, 65)])
                older = store.page("first", before=page["next_before"], limit=10)
                newer = store.window("first", after=page["next_after"], limit=10)
                self.assertEqual(older["messages"][-1]["id"], "m54")
                self.assertEqual(newer["messages"][0]["id"], "m65")
                last = store.window("first", around="m118", limit=10)
                self.assertIsNone(last["next_after"])
                first = store.window("first", around="m0", limit=10)
                self.assertIsNone(first["next_before"])
            finally:
                store.close()
