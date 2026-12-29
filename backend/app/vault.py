import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .storage import Storage


def encode(value: bytes):
    return base64.b64encode(value).decode("ascii")


def decode(value: str):
    return base64.b64decode(value, validate=True)


@dataclass
class Session:
    token_hash: str
    csrf: str
    key: bytes
    expires_at: float


class Vault:
    def __init__(self, storage: Storage, session_seconds: int):
        self.storage = storage
        self.session_seconds = session_seconds
        self.sessions: dict[str, Session] = {}
        self.failures: list[float] = []

    @property
    def configured(self):
        return self.storage.meta("vault") is not None

    @staticmethod
    def derive(password: str, salt: bytes):
        return hash_secret_raw(password.encode("utf-8"), salt, 3, 65536, 1, 32, Type.ID)

    def _limit(self):
        now = time.monotonic()
        self.failures = [t for t in self.failures if now - t < 60]
        if len(self.failures) >= 5:
            raise ValueError("尝试次数过多，请一分钟后重试")

    def setup(self, password: str):
        if self.configured:
            raise ValueError("已设置解锁口令")
        key, verifier = self._new_verifier(password)
        self.storage.set_meta("vault", verifier)
        return self._session(key)

    def _new_verifier(self, password):
        salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
        key = self.derive(password, salt)
        verifier = AESGCM(key).encrypt(nonce, b"local-model-bench-vault-v1", b"vault-v1")
        return key, {"salt": encode(salt), "nonce": encode(nonce), "verifier": encode(verifier), "kdf": "argon2id-3-65536-1", "version": 1}

    def _verify_password(self, password):
        self._limit()
        record = self.storage.meta("vault")
        if not record:
            raise ValueError("请先设置解锁口令")
        key = self.derive(password, decode(record["salt"]))
        try:
            AESGCM(key).decrypt(decode(record["nonce"]), decode(record["verifier"]), b"vault-v1")
        except InvalidTag:
            self.failures.append(time.monotonic())
            raise ValueError("解锁口令不正确") from None
        self.failures.clear()
        return key

    def unlock(self, password: str):
        return self._session(self._verify_password(password))

    def change_password(self, current, old_password, new_password):
        if not 12 <= len(new_password) <= 128 or len(new_password.strip()) < 12:
            raise ValueError("新口令需为 12–128 个字符，首尾空白不计")
        if new_password == old_password:
            raise ValueError("新口令不能与旧口令相同")
        with self.storage.lock:
            old_key = self._verify_password(old_password)
            if not hmac.compare_digest(old_key, current.key):
                raise ValueError("会话已失效，请重新解锁")
            new_key, verifier = self._new_verifier(new_password)
            updates = []
            for profile in self.storage.profiles():
                aad = self._profile_aad(profile["id"], profile["base_url"], profile["protocol"])
                api_key = self.decrypt_profile(current, profile["id"])
                nonce = secrets.token_bytes(12)
                ciphertext = AESGCM(new_key).encrypt(nonce, api_key.encode(), aad)
                updates.append({"id": profile["id"], "nonce": encode(nonce), "ciphertext": encode(ciphertext)})
            self.storage.replace_vault(verifier, updates)
            for active in self.sessions.values():
                active.key = b""
            self.sessions.clear()

    @staticmethod
    def _profile_aad(profile_id, base_url, protocol):
        return f"{profile_id}\0{base_url}\0{protocol}".encode()

    def _session(self, key):
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        session = Session(token_hash, secrets.token_urlsafe(32), key, time.monotonic() + self.session_seconds)
        self.sessions[token_hash] = session
        return token, session

    def get_session(self, token: str | None):
        now = time.monotonic()
        for sid in list(self.sessions):
            if self.sessions[sid].expires_at < now:
                self.sessions[sid].key = b""
                del self.sessions[sid]
        if not token:
            return None
        return self.sessions.get(hashlib.sha256(token.encode()).hexdigest())

    def is_active(self, session):
        return bool(session.key) and self.sessions.get(session.token_hash) is session and session.expires_at > time.monotonic()

    def active_session(self):
        self.get_session(None)
        return next((session for session in self.sessions.values() if self.is_active(session)), None)

    def check_csrf(self, session, value):
        return bool(value) and hmac.compare_digest(session.csrf, value)

    def lock(self, session):
        self.sessions.pop(session.token_hash, None)
        session.key = b""

    def encrypt_profile(self, session, name, api_key, protocol, base_url):
        profile_id = secrets.token_hex(12)
        nonce = secrets.token_bytes(12)
        aad = self._profile_aad(profile_id, base_url, protocol)
        ciphertext = AESGCM(session.key).encrypt(nonce, api_key.encode(), aad)
        profile = {"id": profile_id, "name": name, "masked": "••••" + api_key[-4:], "protocol": protocol, "base_url": base_url, "nonce": encode(nonce), "ciphertext": encode(ciphertext)}
        self.storage.add_profile(profile)
        return {k: profile[k] for k in ("id", "name", "masked", "protocol", "base_url")}

    def update_profile(self, session, profile_id, name, api_key, protocol, base_url):
        if self.storage.profile(profile_id) is None:
            raise ValueError("密钥配置不存在")
        credential_changed = api_key is not None
        if not credential_changed:
            api_key = self.decrypt_profile(session, profile_id)
        nonce = secrets.token_bytes(12)
        aad = self._profile_aad(profile_id, base_url, protocol)
        ciphertext = AESGCM(session.key).encrypt(nonce, api_key.encode(), aad)
        profile = {"id": profile_id, "name": name, "masked": "••••" + api_key[-4:], "protocol": protocol, "base_url": base_url, "nonce": encode(nonce), "ciphertext": encode(ciphertext)}
        self.storage.update_profile(profile, credential_changed=credential_changed)
        return {k: profile[k] for k in ("id", "name", "masked", "protocol", "base_url")}

    def decrypt_profile(self, session, profile_id):
        profile = self.storage.profile(profile_id)
        if profile is None:
            raise ValueError("密钥配置不存在")
        aad = self._profile_aad(profile_id, profile["base_url"], profile["protocol"])
        try:
            return AESGCM(session.key).decrypt(decode(profile["nonce"]), decode(profile["ciphertext"]), aad).decode()
        except InvalidTag:
            raise ValueError("密钥记录校验失败，地址、协议或密文可能已被更改") from None
