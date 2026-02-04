"""
Credential vault for securely storing and retrieving secrets.

Supports two backends:
  1. Local encrypted JSON file (default, good for dev / single-machine).
  2. Azure Key Vault (recommended for production).

All secrets are encrypted at rest using the EncryptionService before
being written to any backend.
"""

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from .encryption import EncryptionService


class CredentialVault:
    """Manage credentials with encryption at rest."""

    def __init__(
        self,
        encryption_service: EncryptionService,
        backend: str = "local",
        vault_path: Optional[str] = None,
        azure_vault_url: Optional[str] = None,
    ):
        self._enc = encryption_service
        self._backend = backend

        if backend == "local":
            self._vault_path = Path(vault_path or ".credentials.vault")
            self._store: Dict[str, str] = self._load_local()
        elif backend == "azure":
            if not azure_vault_url:
                raise ValueError("azure_vault_url is required for Azure backend")
            self._azure_vault_url = azure_vault_url
            self._azure_client = self._init_azure_client()
        else:
            raise ValueError(f"Unsupported backend: {backend}")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def store(self, key: str, value: str) -> None:
        """Encrypt and store a secret."""
        if self._backend == "local":
            self._store[key] = self._enc.encrypt_string(value)
            self._save_local()
        else:
            self._azure_set(key, value)

    def retrieve(self, key: str) -> Optional[str]:
        """Retrieve and decrypt a secret. Returns None if not found."""
        if self._backend == "local":
            token = self._store.get(key)
            if token is None:
                return None
            return self._enc.decrypt_string(token)
        else:
            return self._azure_get(key)

    def delete(self, key: str) -> bool:
        """Remove a secret. Returns True if it existed."""
        if self._backend == "local":
            if key in self._store:
                del self._store[key]
                self._save_local()
                return True
            return False
        else:
            return self._azure_delete(key)

    def list_keys(self) -> list:
        """Return the names of all stored secrets (not values)."""
        if self._backend == "local":
            return list(self._store.keys())
        else:
            return self._azure_list()

    def exists(self, key: str) -> bool:
        """Check whether a secret exists."""
        if self._backend == "local":
            return key in self._store
        else:
            return self._azure_get(key) is not None

    # ------------------------------------------------------------------
    # Bulk operations
    # ------------------------------------------------------------------

    def store_connection_string(
        self,
        name: str,
        host: str,
        port: int,
        database: str,
        username: str,
        password: str,
        driver: str = "mssql+pyodbc",
    ) -> None:
        """Store a full database connection string as a single secret."""
        conn = f"{driver}://{username}:{password}@{host}:{port}/{database}"
        self.store(f"conn_{name}", conn)

    def retrieve_connection_string(self, name: str) -> Optional[str]:
        """Retrieve a previously stored connection string."""
        return self.retrieve(f"conn_{name}")

    # ------------------------------------------------------------------
    # Local backend helpers
    # ------------------------------------------------------------------

    def _load_local(self) -> Dict[str, str]:
        if self._vault_path.exists():
            raw = self._vault_path.read_bytes()
            decrypted = self._enc.decrypt(raw)
            return json.loads(decrypted)
        return {}

    def _save_local(self) -> None:
        payload = json.dumps(self._store).encode()
        encrypted = self._enc.encrypt(payload)
        self._vault_path.write_bytes(encrypted)
        # Restrict file permissions (owner-only read/write)
        os.chmod(self._vault_path, 0o600)

    # ------------------------------------------------------------------
    # Azure Key Vault backend helpers
    # ------------------------------------------------------------------

    def _init_azure_client(self):
        try:
            from azure.identity import DefaultAzureCredential
            from azure.keyvault.secrets import SecretClient

            credential = DefaultAzureCredential()
            return SecretClient(vault_url=self._azure_vault_url, credential=credential)
        except ImportError:
            raise ImportError(
                "Azure Key Vault support requires: "
                "pip install azure-identity azure-keyvault-secrets"
            )

    def _azure_set(self, key: str, value: str) -> None:
        # Azure Key Vault encrypts at rest natively, but we double-encrypt
        encrypted = self._enc.encrypt_string(value)
        self._azure_client.set_secret(key, encrypted)

    def _azure_get(self, key: str) -> Optional[str]:
        try:
            secret = self._azure_client.get_secret(key)
            return self._enc.decrypt_string(secret.value)
        except Exception:
            return None

    def _azure_delete(self, key: str) -> bool:
        try:
            self._azure_client.begin_delete_secret(key)
            return True
        except Exception:
            return False

    def _azure_list(self) -> list:
        return [s.name for s in self._azure_client.list_properties_of_secrets()]

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        # Ensure local vault is saved on exit
        if self._backend == "local":
            self._save_local()
