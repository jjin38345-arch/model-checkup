import json
import sqlite3

import pytest

from app.storage import Storage
from app.vault import Vault


@pytest.fixture
def store(tmp_path):
    database = Storage(tmp_path / "test.sqlite3")
    yield database
    database.close()


def test_encrypted_storage_and_unlock(store):
    vault = Vault(store, 3600)
    token, session = vault.setup("local-test-password")
    profile = vault.encrypt_profile(session, "测试密钥", "sk-test-not-a-real-key-12345", "chat", "https://api.example.com")
    assert "key" not in profile
    record = store.profile(profile["id"])
    assert "sk-test-not-a-real-key-12345" not in json.dumps(record)
    assert vault.decrypt_profile(session, profile["id"]) == "sk-test-not-a-real-key-12345"
    assert vault.get_session(token) is session
    vault.lock(session)
    assert vault.get_session(token) is None
    with pytest.raises(ValueError, match="不正确"):
        vault.unlock("wrong-password")
    _, new_session = Vault(store, 3600).unlock("local-test-password")
    assert vault.decrypt_profile(new_session, profile["id"]) == "sk-test-not-a-real-key-12345"


def test_session_restart_and_csrf(store):
    vault = Vault(store, 3600)
    token, session = vault.setup("local-test-password")
    assert vault.check_csrf(session, session.csrf)
    assert not vault.check_csrf(session, "invalid")
    assert Vault(store, 3600).get_session(token) is None
    with pytest.raises(ValueError, match="已设置"):
        vault.setup("local-test-password")


def test_unlock_rate_limit(store):
    vault = Vault(store, 3600)
    vault.setup("local-test-password")
    for _ in range(5):
        with pytest.raises(ValueError):
            vault.unlock("not-the-password")
    with pytest.raises(ValueError, match="次数过多"):
        vault.unlock("local-test-password")


def test_profile_ciphertext_bound_to_id(store):
    vault = Vault(store, 3600)
    _, session = vault.setup("local-test-password")
    first = vault.encrypt_profile(session, "A", "sk-not-real-12345", "chat", "https://api.example.com")
    second = vault.encrypt_profile(session, "B", "sk-not-real-67890", "chat", "https://api.example.com")
    assert store.profile(first["id"])["nonce"] != store.profile(second["id"])["nonce"]
    assert all("ciphertext" not in p for p in store.profiles())


def test_change_password_reencrypts_all_keys_and_revokes_sessions(store):
    vault = Vault(store, 3600)
    token, session = vault.setup("local-test-password")
    second_token, other = vault.unlock("local-test-password")
    profiles = [vault.encrypt_profile(session, str(i), f"sk-rotation-fixture-{i}", protocol, "https://api.example.com/prefix") for i, protocol in enumerate(("chat", "responses", "messages"))]
    before = [store.profile(p["id"]) for p in profiles]
    vault.change_password(session, "local-test-password", "new-test-passphrase")
    assert vault.get_session(token) is None and vault.get_session(second_token) is None
    assert not session.key and not other.key
    with pytest.raises(ValueError, match="口令不正确"):
        vault.unlock("local-test-password")
    _, updated = vault.unlock("new-test-passphrase")
    for i, (profile, original) in enumerate(zip(profiles, before)):
        assert vault.decrypt_profile(updated, profile["id"]) == f"sk-rotation-fixture-{i}"
        stored = store.profile(profile["id"])
        assert stored["nonce"] != original["nonce"] and stored["ciphertext"] != original["ciphertext"]
        assert {k: stored[k] for k in profile} == profile


def test_password_transaction_rolls_back_if_verifier_cannot_be_saved(store):
    vault = Vault(store, 3600)
    token, session = vault.setup("local-test-password")
    profile = vault.encrypt_profile(session, "A", "sk-not-real-12345", "chat", "https://api.example.com")
    before_profile, before_vault = store.profile(profile["id"]), store.meta("vault")
    store.connection.execute("CREATE TEMP TRIGGER test_rotation_failure BEFORE UPDATE ON meta WHEN NEW.key = 'vault' BEGIN SELECT RAISE(ABORT, 'fixture failure'); END;")
    with pytest.raises(sqlite3.IntegrityError):
        vault.change_password(session, "local-test-password", "new-test-passphrase")
    assert store.profile(profile["id"]) == before_profile
    assert store.meta("vault") == before_vault
    assert vault.get_session(token) is session
    _, reopened = vault.unlock("local-test-password")
    assert vault.decrypt_profile(reopened, profile["id"]) == "sk-not-real-12345"


def test_wrong_old_password_leaves_encryption_intact(store):
    vault = Vault(store, 3600)
    token, session = vault.setup("local-test-password")
    profile = vault.encrypt_profile(session, "A", "sk-not-real-12345", "chat", "https://api.example.com")
    before = store.profile(profile["id"])
    with pytest.raises(ValueError, match="口令不正确"):
        vault.change_password(session, "wrong-test-passphrase", "new-test-passphrase")
    assert store.profile(profile["id"]) == before
    assert vault.get_session(token) is session


def test_restart_marks_incomplete_tasks(store):
    store.save_run({"id": "run1", "status": "running"})
    store.save_run({"id": "run2", "status": "completed"})
    store.interrupt_runs()
    assert store.run("run1")["status"] == "interrupted"
    assert store.run("run2")["status"] == "completed"
