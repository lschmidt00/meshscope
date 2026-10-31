from __future__ import annotations

from collections.abc import Iterator

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import KeyringError, PasswordDeleteError

from fmo.core.errors import ConfigurationError
from fmo.domain.models import Credentials
from fmo.infrastructure.security.credential_store import (
    InMemoryCredentialStore,
    KeyringCredentialStore,
)

CREDS = Credentials(username="fmo", password="geheim")


class DictKeyring(KeyringBackend):
    priority = 1

    def __init__(self) -> None:
        super().__init__()  # type: ignore[no-untyped-call]
        self.data: dict[tuple[str, str], str] = {}
        self.fail = False

    def set_password(self, service: str, username: str, password: str) -> None:
        if self.fail:
            raise KeyringError("gesperrt")
        self.data[(service, username)] = password

    def get_password(self, service: str, username: str) -> str | None:
        if self.fail:
            raise KeyringError("gesperrt")
        return self.data.get((service, username))

    def delete_password(self, service: str, username: str) -> None:
        if self.fail:
            raise KeyringError("gesperrt")
        if (service, username) not in self.data:
            raise PasswordDeleteError("fehlt")
        del self.data[(service, username)]


@pytest.fixture
def backend() -> Iterator[DictKeyring]:
    previous = keyring.get_keyring()
    fake = DictKeyring()
    keyring.set_keyring(fake)
    try:
        yield fake
    finally:
        keyring.set_keyring(previous)


def test_keyring_roundtrip(backend: DictKeyring) -> None:
    store = KeyringCredentialStore("TestService")
    store.save("network:1", CREDS)
    assert ("TestService", "network:1") in backend.data
    assert store.load("network:1") == CREDS
    store.delete("network:1")
    assert store.load("network:1") is None
    store.delete("network:1")  # idempotent


def test_keyring_errors_become_configuration_errors(backend: DictKeyring) -> None:
    store = KeyringCredentialStore()
    backend.fail = True
    with pytest.raises(ConfigurationError):
        store.save("x", CREDS)
    with pytest.raises(ConfigurationError):
        store.load("x")
    store.delete("x")  # wird nur protokolliert


def test_corrupted_entry_is_ignored(backend: DictKeyring) -> None:
    backend.data[("FritzMeshOptimizer", "x")] = "kein json"
    assert KeyringCredentialStore().load("x") is None
    backend.data[("FritzMeshOptimizer", "y")] = '{"username": "a", "password": ""}'
    assert KeyringCredentialStore().load("y") is None


def test_in_memory_store() -> None:
    store = InMemoryCredentialStore()
    store.save("a", CREDS)
    assert store.load("a") == CREDS
    store.delete("a")
    store.delete("a")
    assert store.load("a") is None
