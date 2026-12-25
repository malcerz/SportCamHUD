"""Test runs must never read, move or delete the user's Windows credentials."""
import os

import pytest

from src.integrations import credential_store


def test_mock_mode_leaves_the_credential_manager_alone(monkeypatch):
    def refuse():
        pytest.fail("Windows Credential Manager opened in mock mode")

    monkeypatch.setattr(credential_store, "_credential_api", refuse)
    assert os.environ["SC_H_CREDENTIAL_STORE_MOCK"] == "1" and credential_store.is_mock_mode()
    credential_store.migrate_legacy_credentials()  # also runs when the module is imported
    credential_store.get_garmin_tokens()
