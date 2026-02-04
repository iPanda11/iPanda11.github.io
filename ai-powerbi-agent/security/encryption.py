"""
Data encryption service for securing data at rest and in transit.

Uses AES-256-GCM for symmetric encryption and provides utilities
for encrypting DataFrames, files, and arbitrary payloads before
storage or transmission.
"""

import base64
import hashlib
import os
import secrets
from typing import Optional

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes


class EncryptionService:
    """Handles all encryption/decryption operations for the agent."""

    def __init__(self, master_key: Optional[str] = None):
        """
        Initialize with a master key. If not provided, generates one
        and prints a warning — the key must be persisted externally.
        """
        if master_key:
            self._master_key = master_key.encode() if isinstance(master_key, str) else master_key
        else:
            self._master_key = Fernet.generate_key()
            print(
                "WARNING: No master key provided. A transient key has been "
                "generated. Data encrypted in this session cannot be decrypted "
                "later unless you persist the key."
            )
        self._fernet = Fernet(self._derive_fernet_key())

    # ------------------------------------------------------------------
    # Key derivation
    # ------------------------------------------------------------------

    def _derive_fernet_key(self) -> bytes:
        """Derive a Fernet-compatible key from the master key using PBKDF2."""
        salt = hashlib.sha256(self._master_key).digest()[:16]
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=480_000,
        )
        derived = kdf.derive(self._master_key)
        return base64.urlsafe_b64encode(derived)

    # ------------------------------------------------------------------
    # Fernet-based encryption (simple, authenticated)
    # ------------------------------------------------------------------

    def encrypt(self, plaintext: bytes) -> bytes:
        """Encrypt arbitrary bytes with Fernet (AES-128-CBC + HMAC)."""
        return self._fernet.encrypt(plaintext)

    def decrypt(self, token: bytes) -> bytes:
        """Decrypt a Fernet token back to plaintext bytes."""
        return self._fernet.decrypt(token)

    def encrypt_string(self, text: str) -> str:
        """Encrypt a UTF-8 string and return a base64 token string."""
        return self.encrypt(text.encode("utf-8")).decode("utf-8")

    def decrypt_string(self, token: str) -> str:
        """Decrypt a base64 token string back to the original UTF-8 string."""
        return self.decrypt(token.encode("utf-8")).decode("utf-8")

    # ------------------------------------------------------------------
    # AES-256-GCM encryption (for large payloads / streaming)
    # ------------------------------------------------------------------

    def encrypt_aes_gcm(self, plaintext: bytes) -> dict:
        """
        Encrypt with AES-256-GCM. Returns a dict with 'nonce' and
        'ciphertext' (both base64-encoded strings) for easy serialisation.
        """
        key = hashlib.sha256(self._master_key).digest()  # 32 bytes
        nonce = secrets.token_bytes(12)
        aesgcm = AESGCM(key)
        ct = aesgcm.encrypt(nonce, plaintext, None)
        return {
            "nonce": base64.b64encode(nonce).decode(),
            "ciphertext": base64.b64encode(ct).decode(),
        }

    def decrypt_aes_gcm(self, payload: dict) -> bytes:
        """Decrypt a payload produced by *encrypt_aes_gcm*."""
        key = hashlib.sha256(self._master_key).digest()
        nonce = base64.b64decode(payload["nonce"])
        ct = base64.b64decode(payload["ciphertext"])
        aesgcm = AESGCM(key)
        return aesgcm.decrypt(nonce, ct, None)

    # ------------------------------------------------------------------
    # File-level helpers
    # ------------------------------------------------------------------

    def encrypt_file(self, src_path: str, dst_path: str) -> None:
        """Read *src_path*, encrypt its contents, and write to *dst_path*."""
        with open(src_path, "rb") as f:
            data = f.read()
        encrypted = self.encrypt(data)
        with open(dst_path, "wb") as f:
            f.write(encrypted)

    def decrypt_file(self, src_path: str, dst_path: str) -> None:
        """Read an encrypted file at *src_path* and write plaintext to *dst_path*."""
        with open(src_path, "rb") as f:
            token = f.read()
        plaintext = self.decrypt(token)
        with open(dst_path, "wb") as f:
            f.write(plaintext)

    # ------------------------------------------------------------------
    # DataFrame helpers
    # ------------------------------------------------------------------

    def encrypt_dataframe(self, df) -> bytes:
        """Serialise a pandas DataFrame to Parquet, then encrypt it."""
        import io
        buf = io.BytesIO()
        df.to_parquet(buf, index=False)
        return self.encrypt(buf.getvalue())

    def decrypt_dataframe(self, token: bytes):
        """Decrypt a token back into a pandas DataFrame."""
        import io
        import pandas as pd
        raw = self.decrypt(token)
        return pd.read_parquet(io.BytesIO(raw))

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    @staticmethod
    def generate_key() -> str:
        """Generate a new Fernet-compatible key for use as a master key."""
        return Fernet.generate_key().decode()

    def hash_value(self, value: str) -> str:
        """One-way SHA-256 hash (e.g. for PII masking)."""
        return hashlib.sha256(
            (value + self._master_key.decode(errors="replace")).encode()
        ).hexdigest()
