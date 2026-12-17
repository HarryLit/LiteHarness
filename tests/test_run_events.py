import unittest

from apps.api.run_events import RunEvents


class RunEventsTests(unittest.TestCase):
    def test_subscribers_read_independently_and_slow_reader_rebuilds_from_snapshot(self):
        events = RunEvents()
        events.publish({"type": "start", "run_id": "run", "message": {"id": "user"}})
        start = events.read(0)
        self.assertEqual(events.read(0), start)

        for _ in range(270):
            events.publish({"type": "delta", "message_id": "stream-run-0", "text": "你", "thinking": ""})
        cursor, batch = events.read(start[0])
        self.assertEqual(batch[0]["type"], "snapshot")
        self.assertEqual(batch[0]["messages"][1]["content"], "你" * 270)

        events.publish({"type": "message", "replace_id": "stream-run-0", "message": {"id": "assistant"}})
        events.publish({"type": "done"})
        self.assertEqual([event["type"] for event in events.read(cursor)[1]], ["message", "done"])
        _, batch = events.read(None)
        self.assertEqual([message["id"] for message in batch[0]["messages"]], ["user", "assistant"])
        self.assertEqual(batch[-1]["type"], "done")
