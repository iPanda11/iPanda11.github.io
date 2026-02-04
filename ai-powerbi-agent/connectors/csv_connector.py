"""
CSV / file-based data connector.

Reads CSV, Excel, Parquet, and JSON files from local paths or
cloud storage URLs. Files can optionally be encrypted at rest.
"""

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from .base import BaseConnector, ConnectionConfig
from security.encryption import EncryptionService
from security.audit import AuditLogger


class CSVConnector(BaseConnector):
    """Read data from flat files (CSV, Excel, Parquet, JSON)."""

    SUPPORTED_EXTENSIONS = {".csv", ".xlsx", ".xls", ".parquet", ".json", ".jsonl"}

    def __init__(
        self,
        config: ConnectionConfig,
        encryption: EncryptionService,
        audit: AuditLogger,
    ):
        super().__init__(config, encryption, audit)
        self._base_path: Optional[Path] = None

    def connect(self) -> None:
        base = self.config.params.get("base_path", ".")
        self._base_path = Path(base)
        if not self._base_path.exists():
            raise FileNotFoundError(f"Base path does not exist: {base}")
        self._connected = True
        self._audit.log(
            action="FILE_CONNECT",
            details={"base_path": str(self._base_path)},
        )

    def fetch_data(self, query: str, params: Optional[Dict] = None) -> pd.DataFrame:
        """
        *query* is the file path (relative to base_path or absolute).
        *params* can include read options like 'sheet_name', 'encoding', etc.
        """
        if not self._connected:
            raise RuntimeError("Not connected.")

        file_path = self._resolve_path(query)
        self._validate_path(file_path)

        params = params or {}
        ext = file_path.suffix.lower()

        if ext == ".csv":
            df = pd.read_csv(file_path, **params)
        elif ext in (".xlsx", ".xls"):
            df = pd.read_excel(file_path, **params)
        elif ext == ".parquet":
            df = pd.read_parquet(file_path, **params)
        elif ext in (".json", ".jsonl"):
            lines = ext == ".jsonl"
            df = pd.read_json(file_path, lines=lines, **params)
        else:
            raise ValueError(f"Unsupported file type: {ext}")

        self._log_access(str(file_path), row_count=len(df))
        return df

    def fetch_encrypted_file(self, query: str, params: Optional[Dict] = None) -> bytes:
        """Read a file that was previously encrypted with our EncryptionService."""
        file_path = self._resolve_path(query)
        self._validate_path(file_path)
        encrypted = file_path.read_bytes()
        return self._enc.decrypt(encrypted)

    def list_tables(self) -> List[str]:
        """List all supported files in the base directory."""
        if not self._base_path:
            return []
        files = []
        for ext in self.SUPPORTED_EXTENSIONS:
            files.extend(self._base_path.rglob(f"*{ext}"))
        return sorted(str(f.relative_to(self._base_path)) for f in files)

    def get_schema(self, table: str) -> Dict[str, str]:
        """Read first few rows of a file to infer schema."""
        df = self.fetch_data(table).head(0)
        return {col: str(dtype) for col, dtype in df.dtypes.items()}

    def close(self) -> None:
        self._connected = False
        self._audit.log(
            action="FILE_DISCONNECT",
            details={"base_path": str(self._base_path)},
        )

    # ------------------------------------------------------------------
    # Security helpers
    # ------------------------------------------------------------------

    def _resolve_path(self, query: str) -> Path:
        """Resolve a file path relative to base_path."""
        p = Path(query)
        if p.is_absolute():
            return p
        return self._base_path / p

    def _validate_path(self, path: Path) -> None:
        """Prevent path traversal attacks."""
        resolved = path.resolve()
        base_resolved = self._base_path.resolve()

        if not str(resolved).startswith(str(base_resolved)):
            raise PermissionError(
                f"Path traversal detected: {path} resolves outside "
                f"the allowed base path {self._base_path}"
            )

        if not resolved.exists():
            raise FileNotFoundError(f"File not found: {path}")

        ext = resolved.suffix.lower()
        if ext not in self.SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"File type '{ext}' is not in the supported list: "
                f"{self.SUPPORTED_EXTENSIONS}"
            )
