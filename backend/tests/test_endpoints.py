import pytest
from cryptography.exceptions import InvalidTag

from app.endpoints import normalize_base_url
from app.gateway import Gateway
from app.storage import Storage
from app.vault import Vault


@pytest.mark.parametrize("given,expected", [
    ("https://api.example.com/v1/", "https://api.example.com"),
    ("https://api.example.com/proxy/v1", "https://api.example.com/proxy"),
    ("http://localhost:8080/v1", "http://localhost:8080"),
    ("http://host.docker.internal:8080", "http://host.docker.internal:8080"),
    ("http://192.168.1.20:8000", "http://192.168.1.20:8000"),
    ("http://[::1]:8000/v1", "http://[::1]:8000"),
])
def test_independent_endpoints(given, expected):
    assert normalize_base_url(given) == expected
    assert Gateway(given).base_url == expected


@pytest.mark.parametrize("url", [
    "http://api.example.com", "https://name:password@example.com", "https://api.example.com?key=secret",
    "file:///etc/passwd", "http://169.254.169.254", "http://0.0.0.0", "http://[fe80::1]",
    "https://example.com/a/../secret", "https://example.com/%2e%2e/secret", "https://example.com:99999",
])
def test_unsafe_endpoint_rejected(url):
    with pytest.raises(ValueError):
        normalize_base_url(url)


def test_key_is_bound_to_endpoint_and_protocol(tmp_path):
    store = Storage(tmp_path / "vault.sqlite3")
    vault = Vault(store, 3600)
    _, session = vault.setup("mock-test-password")
    profile = vault.encrypt_profile(session, "fixture", "sk-fixture-not-real", "chat", "https://api.example.com")
    with store.connection:
        store.connection.execute("UPDATE profiles SET base_url=? WHERE id=?", ("https://different.example.com", profile["id"]))
    with pytest.raises(ValueError, match="校验失败"):
        vault.decrypt_profile(session, profile["id"])
    store.close()
