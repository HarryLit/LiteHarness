import unittest

from apps.desktop.backend.credentials import CredentialStore


class Missing(Exception):
    winerror = 1168


class FakeCredentials:
    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2

    def __init__(self):
        self.values = {}

    def CredWrite(self, item, flags):
        self.values[item["TargetName"]] = item

    def CredRead(self, target, kind, flags):
        if target not in self.values:
            raise Missing()
        return self.values[target]

    def CredDelete(self, target, kind, flags):
        if target not in self.values:
            raise Missing()
        del self.values[target]


class CredentialsTests(unittest.TestCase):
    def test_round_trip_and_missing(self):
        store = CredentialStore(FakeCredentials())
        self.assertIsNone(store.read("bocha"))
        store.save("bocha", "secret-测试")
        self.assertEqual(store.read("bocha"), "secret-测试")
        self.assertTrue(store.delete("bocha"))
        self.assertFalse(store.delete("bocha"))

    def test_unknown_identifiers_are_rejected(self):
        store = CredentialStore(FakeCredentials())
        with self.assertRaises(ValueError):
            store.save("../other", "secret")


if __name__ == "__main__":
    unittest.main()
