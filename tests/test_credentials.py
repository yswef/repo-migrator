# Developer: Yusuf Al-Hamzi (email not supplied)
import sys
import types
import unittest
from unittest.mock import patch

from core import credentials


class FakeKeyring:
    class errors:
        class PasswordDeleteError(Exception):
            pass
    def __init__(self):
        self.data = {}
    def get_keyring(self):
        return self
    def set_password(self, service, account, password):
        self.data[(service, account)] = password
    def get_password(self, service, account):
        return self.data.get((service, account))
    def delete_password(self, service, account):
        if (service, account) not in self.data:
            raise self.errors.PasswordDeleteError()
        del self.data[(service, account)]


class CredentialsTests(unittest.TestCase):
    def test_save_load_delete_uses_vault_api(self):
        fake = FakeKeyring()
        with patch.dict(sys.modules, {"keyring": fake}):
            credentials.save_token("ghp_example")
            self.assertEqual(credentials.load_token(), "ghp_example")
            credentials.delete_token()
            self.assertIsNone(credentials.load_token())

    def test_empty_token_is_rejected(self):
        with self.assertRaises(ValueError):
            credentials.save_token("  ")


if __name__ == "__main__":
    unittest.main()
# End developer signature: Yusuf Al-Hamzi (email not supplied)
