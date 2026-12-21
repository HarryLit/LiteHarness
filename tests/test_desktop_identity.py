import unittest

from starlette.requests import Request

from apps.api.client_environment import DESKTOP_IDENTITY, is_desktop_request, is_local_request


class DesktopIdentityTests(unittest.TestCase):
    def request(self, **extra):
        return Request({"type": "http", "method": "GET", "path": "/api/test", "headers": [],
                        "client": None, "server": None, **extra})

    def test_only_the_in_process_capability_grants_desktop_identity(self):
        self.assertFalse(is_local_request(self.request()))
        self.assertFalse(is_desktop_request(self.request(**{"liteharness.desktop_identity": True})))
        self.assertFalse(is_local_request(self.request(**{"liteharness.desktop_identity": "desktop"})))
        request = self.request(**{"liteharness.desktop_identity": DESKTOP_IDENTITY})
        self.assertTrue(is_desktop_request(request))
        self.assertTrue(is_local_request(request))
