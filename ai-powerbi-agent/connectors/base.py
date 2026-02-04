"""
Abstract base class for all data connectors.

Every connector must implement connect(), fetch_data(), and close().
All connectors receive an EncryptionService and AuditLogger so that
data is encrypted in memory and every access is logged.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import pandas as pd

from security.encryption import EncryptionService
from security.audit import AuditLogger


@dataclass
class ConnectionConfig:
    """Generic connection configuration."""
    name: str
    connector_type: str  # "sql", "csv", "api"
    params: Dict[str, Any] = field(default_factory=dict)
    classification: str = "INTERNAL"  # INTERNAL, CONFIDENTIAL, RESTRICTED


class BaseConnector(ABC):
    """Abstract base for all data source connectors."""

    def __init__(
        self,
        config: ConnectionConfig,
        encryption: EncryptionService,
        audit: AuditLogger,
    ):
        self.config = config
        self._enc = encryption
        self._audit = audit
        self._connected = False

    @abstractmethod
    def connect(self) -> None:
        """Establish a connection to the data source."""
        ...

    @abstractmethod
    def fetch_data(self, query: str, params: Optional[Dict] = None) -> pd.DataFrame:
        """Execute a query/read and return a DataFrame."""
        ...

    @abstractmethod
    def close(self) -> None:
        """Close the connection and clean up resources."""
        ...

    @abstractmethod
    def list_tables(self) -> List[str]:
        """Return available tables / datasets."""
        ...

    @abstractmethod
    def get_schema(self, table: str) -> Dict[str, str]:
        """Return column-name → data-type mapping for a table."""
        ...

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------

    def fetch_encrypted(self, query: str, params: Optional[Dict] = None) -> bytes:
        """Fetch data and return it as an encrypted Parquet blob."""
        df = self.fetch_data(query, params)
        return self._enc.encrypt_dataframe(df)

    def _log_access(self, query: str, row_count: Optional[int] = None) -> None:
        self._audit.log_data_access(
            source=self.config.name,
            query_or_path=query,
            row_count=row_count,
            classification=self.config.classification,
        )

    # Context manager support
    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *exc):
        self.close()
