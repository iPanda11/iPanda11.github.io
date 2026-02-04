"""
Core AI Agent — the main orchestrator.

The DashboardAgent ties together all components:
  1. Accepts a natural language description of a desired dashboard.
  2. Uses the NLP parser to produce a structured DashboardSpec.
  3. Resolves the data source and creates the appropriate connector.
  4. Invokes the DashboardBuilder to create the dataset in Power BI.
  5. Supports iterative refinement via conversation.

All operations flow through the security layer (encryption, vault,
audit logging) so that data never leaves the secure pipeline.
"""

import json
from typing import Any, Dict, List, Optional

from .nlp_parser import NLPParser, DashboardSpec
from .dashboard_builder import DashboardBuilder
from connectors import BaseConnector, ConnectionConfig, SQLConnector, CSVConnector, APIConnector
from powerbi.service import PowerBIService
from security.encryption import EncryptionService
from security.credentials import CredentialVault
from security.audit import AuditLogger
from config.settings import Settings


class DashboardAgent:
    """
    High-level AI agent that produces Power BI dashboards from
    natural language descriptions.
    """

    def __init__(self, settings: Optional[Settings] = None):
        self._settings = settings or Settings()

        # Initialize security components
        self._encryption = EncryptionService(
            master_key=self._settings.master_encryption_key
        )
        self._audit = AuditLogger(
            log_dir=self._settings.audit_log_dir,
        )
        self._vault = CredentialVault(
            encryption_service=self._encryption,
            backend=self._settings.vault_backend,
            vault_path=self._settings.vault_path,
            azure_vault_url=self._settings.azure_vault_url,
        )

        # Initialize Power BI service
        self._powerbi = PowerBIService(
            tenant_id=self._settings.azure_tenant_id,
            client_id=self._settings.azure_client_id,
            client_secret=self._settings.azure_client_secret,
            audit=self._audit,
            workspace_id=self._settings.powerbi_workspace_id,
        )

        # Initialize NLP parser
        self._parser = NLPParser(
            api_key=self._settings.openai_api_key,
            model=self._settings.llm_model,
            base_url=self._settings.openai_base_url,
        )

        # Initialize dashboard builder
        self._builder = DashboardBuilder(
            powerbi=self._powerbi,
            encryption=self._encryption,
            audit=self._audit,
        )

        # Track registered data sources
        self._connectors: Dict[str, BaseConnector] = {}

        self._audit.log(action="AGENT_INITIALIZED")

    # ------------------------------------------------------------------
    # Data source registration
    # ------------------------------------------------------------------

    def register_sql_source(
        self,
        name: str,
        connection_string: str,
        classification: str = "INTERNAL",
    ) -> None:
        """Register a SQL database as a data source."""
        # Store the connection string securely
        self._vault.store(f"conn_{name}", connection_string)

        config = ConnectionConfig(
            name=name,
            connector_type="sql",
            params={"connection_string": connection_string},
            classification=classification,
        )
        connector = SQLConnector(config, self._encryption, self._audit)
        self._connectors[name] = connector
        self._audit.log(
            action="SOURCE_REGISTERED",
            details={"name": name, "type": "sql", "classification": classification},
        )

    def register_file_source(
        self,
        name: str,
        base_path: str,
        classification: str = "INTERNAL",
    ) -> None:
        """Register a directory of files as a data source."""
        config = ConnectionConfig(
            name=name,
            connector_type="csv",
            params={"base_path": base_path},
            classification=classification,
        )
        connector = CSVConnector(config, self._encryption, self._audit)
        self._connectors[name] = connector
        self._audit.log(
            action="SOURCE_REGISTERED",
            details={"name": name, "type": "file", "path": base_path},
        )

    def register_api_source(
        self,
        name: str,
        base_url: str,
        api_token: str,
        auth_type: str = "bearer",
        classification: str = "INTERNAL",
    ) -> None:
        """Register a REST API as a data source."""
        # Store the token securely
        self._vault.store(f"api_{name}", api_token)

        config = ConnectionConfig(
            name=name,
            connector_type="api",
            params={
                "base_url": base_url,
                "api_token": api_token,
                "auth_type": auth_type,
            },
            classification=classification,
        )
        connector = APIConnector(config, self._encryption, self._audit)
        self._connectors[name] = connector
        self._audit.log(
            action="SOURCE_REGISTERED",
            details={"name": name, "type": "api", "base_url": base_url},
        )

    # ------------------------------------------------------------------
    # Main workflow
    # ------------------------------------------------------------------

    def create_dashboard(self, description: str) -> Dict[str, Any]:
        """
        Create a Power BI dashboard from a natural language description.

        This is the main entry point. It:
          1. Parses the description into a DashboardSpec.
          2. Resolves the data source.
          3. Connects, fetches, and pushes data.
          4. Returns metadata about the created dashboard.
        """
        self._audit.log(
            action="DASHBOARD_REQUEST",
            details={"description": description[:200]},
        )

        # Parse the natural language description
        available = self._get_available_sources_info()
        spec = self._parser.parse(description, available_sources=available)

        # Resolve connector
        connector = self._resolve_connector(spec.data_source)

        # Connect and build
        connector.connect()
        try:
            result = self._builder.build(spec, connector)

            # Generate report template
            template = self._builder.generate_report_template(
                spec, result["dataset_id"]
            )
            result["report_template"] = template

            self._audit.log(
                action="DASHBOARD_CREATED",
                details={
                    "title": spec.title,
                    "dataset_id": result["dataset_id"],
                },
            )
            return result

        finally:
            connector.close()

    def refine_dashboard(
        self,
        spec_dict: Dict,
        feedback: str,
    ) -> Dict[str, Any]:
        """
        Refine an existing dashboard based on user feedback.

        *spec_dict* should be the 'spec' key from a previous
        create_dashboard() result.
        """
        current_spec = NLPParser._dict_to_spec(spec_dict)
        available = self._get_available_sources_info()
        new_spec = self._parser.refine(current_spec, feedback, available)

        connector = self._resolve_connector(new_spec.data_source)
        connector.connect()
        try:
            # Delete old rows and re-push
            result = self._builder.build(new_spec, connector)
            template = self._builder.generate_report_template(
                new_spec, result["dataset_id"]
            )
            result["report_template"] = template
            return result
        finally:
            connector.close()

    def preview_spec(self, description: str) -> Dict:
        """
        Parse a description and return the spec without building.

        Useful for previewing what the agent plans to create before
        committing resources.
        """
        available = self._get_available_sources_info()
        spec = self._parser.parse(description, available_sources=available)
        return spec.to_dict()

    # ------------------------------------------------------------------
    # Data exploration
    # ------------------------------------------------------------------

    def list_sources(self) -> List[Dict]:
        """List all registered data sources with their schemas."""
        return self._get_available_sources_info()

    def explore_source(self, source_name: str) -> Dict:
        """Return tables and schemas for a specific data source."""
        connector = self._resolve_connector(source_name)
        connector.connect()
        try:
            tables = connector.list_tables()
            schemas = {}
            for table in tables[:20]:  # Limit to 20 tables
                try:
                    schemas[table] = connector.get_schema(table)
                except Exception:
                    schemas[table] = {"error": "Could not read schema"}
            return {"name": source_name, "tables": tables, "schemas": schemas}
        finally:
            connector.close()

    def sample_data(
        self,
        source_name: str,
        query: str,
        limit: int = 10,
    ) -> Dict:
        """Fetch a small sample of data for preview."""
        connector = self._resolve_connector(source_name)
        connector.connect()
        try:
            df = connector.fetch_data(query)
            sample = df.head(limit)
            return {
                "columns": list(sample.columns),
                "dtypes": {col: str(dt) for col, dt in sample.dtypes.items()},
                "row_count": len(df),
                "sample_rows": sample.to_dict(orient="records"),
            }
        finally:
            connector.close()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _resolve_connector(self, source_name: str) -> BaseConnector:
        if source_name in self._connectors:
            return self._connectors[source_name]

        # Try partial match
        for name, conn in self._connectors.items():
            if source_name.lower() in name.lower():
                return conn

        # If only one source registered, use it
        if len(self._connectors) == 1:
            return next(iter(self._connectors.values()))

        raise ValueError(
            f"Data source '{source_name}' not found. "
            f"Available: {list(self._connectors.keys())}"
        )

    def _get_available_sources_info(self) -> List[Dict]:
        """Gather source metadata for the LLM context."""
        sources = []
        for name, conn in self._connectors.items():
            info = {
                "name": name,
                "type": conn.config.connector_type,
            }
            try:
                conn.connect()
                info["tables"] = conn.list_tables()[:20]
                if info["tables"]:
                    info["schema"] = conn.get_schema(info["tables"][0])
                conn.close()
            except Exception:
                info["tables"] = []
            sources.append(info)
        return sources

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def close(self) -> None:
        """Close all open connections and flush logs."""
        for conn in self._connectors.values():
            try:
                conn.close()
            except Exception:
                pass
        self._audit.log(action="AGENT_SHUTDOWN")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
