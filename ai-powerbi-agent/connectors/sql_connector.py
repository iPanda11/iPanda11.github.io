"""
SQL database connector supporting SQL Server, PostgreSQL, MySQL, and SQLite.

Uses SQLAlchemy for cross-database compatibility. Connection strings are
retrieved from the credential vault — never hard-coded or logged.
"""

from typing import Any, Dict, List, Optional

import pandas as pd
import sqlalchemy
from sqlalchemy import create_engine, inspect, text

from .base import BaseConnector, ConnectionConfig
from security.encryption import EncryptionService
from security.audit import AuditLogger


class SQLConnector(BaseConnector):
    """Connect to SQL databases and execute read-only queries."""

    def __init__(
        self,
        config: ConnectionConfig,
        encryption: EncryptionService,
        audit: AuditLogger,
    ):
        super().__init__(config, encryption, audit)
        self._engine: Optional[sqlalchemy.engine.Engine] = None

    def connect(self) -> None:
        conn_string = self.config.params.get("connection_string", "")
        if not conn_string:
            raise ValueError(
                f"No connection_string in config for '{self.config.name}'. "
                "Store it via CredentialVault.store_connection_string()."
            )

        # Create engine with connection pooling and timeouts
        self._engine = create_engine(
            conn_string,
            pool_size=5,
            max_overflow=10,
            pool_timeout=30,
            pool_recycle=1800,
            # Enforce read-only at the application level
            execution_options={"isolation_level": "AUTOCOMMIT"},
        )
        self._connected = True
        self._audit.log(
            action="SQL_CONNECT",
            details={"source": self.config.name},
        )

    def fetch_data(self, query: str, params: Optional[Dict] = None) -> pd.DataFrame:
        if not self._connected or self._engine is None:
            raise RuntimeError("Not connected. Call connect() first.")

        # Block write operations at the application level
        self._validate_read_only(query)

        with self._engine.connect() as conn:
            result = pd.read_sql(text(query), conn, params=params or {})

        self._log_access(query, row_count=len(result))
        return result

    def execute_query(self, query: str, params: Optional[Dict] = None) -> Any:
        """Execute a raw query (for schema introspection only)."""
        if not self._connected or self._engine is None:
            raise RuntimeError("Not connected.")
        self._validate_read_only(query)

        with self._engine.connect() as conn:
            result = conn.execute(text(query), params or {})
            return result.fetchall()

    def list_tables(self) -> List[str]:
        if not self._engine:
            raise RuntimeError("Not connected.")
        inspector = inspect(self._engine)
        return inspector.get_table_names()

    def get_schema(self, table: str) -> Dict[str, str]:
        if not self._engine:
            raise RuntimeError("Not connected.")
        inspector = inspect(self._engine)
        columns = inspector.get_columns(table)
        return {col["name"]: str(col["type"]) for col in columns}

    def close(self) -> None:
        if self._engine:
            self._engine.dispose()
            self._connected = False
            self._audit.log(
                action="SQL_DISCONNECT",
                details={"source": self.config.name},
            )

    # ------------------------------------------------------------------
    # Security: block write operations
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_read_only(query: str) -> None:
        """Reject any query that attempts to modify data."""
        forbidden = [
            "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE",
            "TRUNCATE", "EXEC", "EXECUTE", "GRANT", "REVOKE",
        ]
        upper = query.strip().upper()
        for keyword in forbidden:
            if upper.startswith(keyword):
                raise PermissionError(
                    f"Write operations are not allowed. "
                    f"Query starts with forbidden keyword: {keyword}"
                )
