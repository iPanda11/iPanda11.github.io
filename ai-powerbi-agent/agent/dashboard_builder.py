"""
Dashboard Builder — translates a DashboardSpec into actual Power BI
resources by orchestrating data fetching, dataset creation, and
data push operations.

This module handles the "last mile" between the AI-parsed specification
and the Power BI REST API calls that create the live dashboard.
"""

import json
from typing import Any, Dict, List, Optional

import pandas as pd

from .nlp_parser import DashboardSpec, VisualSpec
from connectors.base import BaseConnector
from powerbi.service import PowerBIService
from security.audit import AuditLogger
from security.encryption import EncryptionService


class DashboardBuilder:
    """Build Power BI dashboards from structured specifications."""

    def __init__(
        self,
        powerbi: PowerBIService,
        encryption: EncryptionService,
        audit: AuditLogger,
    ):
        self._pbi = powerbi
        self._enc = encryption
        self._audit = audit

    # ------------------------------------------------------------------
    # Main build pipeline
    # ------------------------------------------------------------------

    def build(
        self,
        spec: DashboardSpec,
        connector: BaseConnector,
        push_data: bool = True,
    ) -> Dict[str, Any]:
        """
        Execute the full build pipeline:

        1. Fetch data from the connector.
        2. Apply filters and transformations.
        3. Create a Power BI push dataset with the inferred schema.
        4. Push the data rows.
        5. Return metadata about what was created.

        Returns a dict with dataset_id, table_defs, row_counts, etc.
        """
        result: Dict[str, Any] = {"spec": spec.to_dict()}

        # Step 1: Fetch data
        self._audit.log(
            action="BUILD_START",
            details={"title": spec.title, "source": spec.data_source},
        )

        dataframes = self._fetch_data(spec, connector)
        result["tables_fetched"] = list(dataframes.keys())

        # Step 2: Apply global filters
        if spec.filters:
            dataframes = {
                name: self._apply_filters(df, spec.filters)
                for name, df in dataframes.items()
            }

        # Step 3: Create push dataset
        table_defs = self._build_table_definitions(dataframes)
        result["table_definitions"] = table_defs

        dataset_id = self._pbi.create_push_dataset(
            name=spec.title,
            tables=table_defs,
        )
        result["dataset_id"] = dataset_id

        # Step 4: Push data
        if push_data:
            row_counts = {}
            for table_name, df in dataframes.items():
                rows = PowerBIService.dataframe_to_rows(df)
                self._pbi.push_rows(dataset_id, table_name, rows)
                row_counts[table_name] = len(rows)
            result["row_counts"] = row_counts

        # Step 5: Build visual metadata for the report layer
        result["visuals"] = self._build_visual_configs(spec.visuals, dataframes)

        self._audit.log_dashboard_operation(
            operation="BUILD_COMPLETE",
            dataset_id=dataset_id,
        )

        return result

    # ------------------------------------------------------------------
    # Data fetching
    # ------------------------------------------------------------------

    def _fetch_data(
        self,
        spec: DashboardSpec,
        connector: BaseConnector,
    ) -> Dict[str, pd.DataFrame]:
        """Fetch data based on the spec's query or table list."""
        dataframes: Dict[str, pd.DataFrame] = {}

        if spec.query:
            # Single query → single table
            df = connector.fetch_data(spec.query)
            table_name = spec.tables[0] if spec.tables else "Table1"
            dataframes[table_name] = df
        elif spec.tables:
            # Multiple tables
            for table in spec.tables:
                df = connector.fetch_data(table)
                dataframes[table] = df
        else:
            # Fall back to listing available tables
            available = connector.list_tables()
            if available:
                table = available[0]
                df = connector.fetch_data(table)
                dataframes[table] = df

        return dataframes

    # ------------------------------------------------------------------
    # Filtering
    # ------------------------------------------------------------------

    @staticmethod
    def _apply_filters(
        df: pd.DataFrame,
        filters: List[Dict[str, Any]],
    ) -> pd.DataFrame:
        """Apply a list of filter conditions to a DataFrame."""
        for f in filters:
            col = f.get("column")
            op = f.get("operator", "eq")
            val = f.get("value")

            if col not in df.columns:
                continue

            if op == "eq":
                df = df[df[col] == val]
            elif op == "neq":
                df = df[df[col] != val]
            elif op == "gt":
                df = df[df[col] > val]
            elif op == "lt":
                df = df[df[col] < val]
            elif op == "gte":
                df = df[df[col] >= val]
            elif op == "lte":
                df = df[df[col] <= val]
            elif op == "contains":
                df = df[df[col].astype(str).str.contains(str(val), case=False, na=False)]
            elif op == "between":
                if isinstance(val, (list, tuple)) and len(val) == 2:
                    df = df[(df[col] >= val[0]) & (df[col] <= val[1])]

        return df

    # ------------------------------------------------------------------
    # Schema / table definitions
    # ------------------------------------------------------------------

    def _build_table_definitions(
        self,
        dataframes: Dict[str, pd.DataFrame],
    ) -> List[Dict]:
        """Create Power BI table definitions from DataFrames."""
        return [
            PowerBIService.dataframe_to_table_def(df, table_name=name)
            for name, df in dataframes.items()
        ]

    # ------------------------------------------------------------------
    # Visual configuration
    # ------------------------------------------------------------------

    def _build_visual_configs(
        self,
        visuals: List[VisualSpec],
        dataframes: Dict[str, pd.DataFrame],
    ) -> List[Dict]:
        """
        Build visual configuration metadata.

        While Power BI push datasets don't directly create visuals via
        the REST API (reports are authored in Power BI Desktop or
        Service), this generates a configuration manifest that can be
        used with:
          - Power BI Embedded report authoring APIs
          - PBIX template generation
          - Power BI paginated report definitions
        """
        configs = []
        for visual in visuals:
            config = {
                "visual_type": self._map_visual_type(visual.visual_type),
                "title": visual.title,
                "data_columns": visual.data_columns,
                "format_options": visual.format_options,
            }

            if visual.aggregation:
                config["aggregation"] = visual.aggregation
            if visual.group_by:
                config["group_by"] = visual.group_by
            if visual.sort_by:
                config["sort"] = {
                    "column": visual.sort_by,
                    "order": visual.sort_order,
                }
            if visual.filters:
                config["filters"] = visual.filters

            # Compute summary data for KPI / card visuals
            if visual.visual_type in ("card", "kpi") and dataframes:
                first_df = next(iter(dataframes.values()))
                config["computed_value"] = self._compute_kpi(
                    first_df, visual
                )

            configs.append(config)

        return configs

    @staticmethod
    def _map_visual_type(vtype: str) -> str:
        """Map our internal visual type names to Power BI visual type IDs."""
        mapping = {
            "bar_chart": "clusteredBarChart",
            "line_chart": "lineChart",
            "pie_chart": "pieChart",
            "table": "tableEx",
            "card": "card",
            "area_chart": "areaChart",
            "scatter": "scatterChart",
            "map": "map",
            "gauge": "gauge",
            "treemap": "treemap",
            "funnel": "funnel",
            "waterfall": "waterfallChart",
            "kpi": "kpi",
        }
        return mapping.get(vtype, "tableEx")

    @staticmethod
    def _compute_kpi(df: pd.DataFrame, visual: VisualSpec) -> Any:
        """Compute a single KPI value for card/kpi visuals."""
        if not visual.data_columns:
            return None
        col = visual.data_columns[0]
        if col not in df.columns:
            return None

        agg = visual.aggregation or "sum"
        if agg == "sum":
            return float(df[col].sum())
        elif agg == "avg":
            return float(df[col].mean())
        elif agg == "count":
            return int(df[col].count())
        elif agg == "min":
            return float(df[col].min())
        elif agg == "max":
            return float(df[col].max())
        return None

    # ------------------------------------------------------------------
    # Report template generation
    # ------------------------------------------------------------------

    def generate_report_template(
        self,
        spec: DashboardSpec,
        dataset_id: str,
    ) -> Dict:
        """
        Generate a report layout template (JSON) that documents
        the intended visuals, positions, and data bindings.

        This template can be imported into Power BI via the
        Embedded analytics APIs or used as documentation for
        manual report creation.
        """
        pages = []
        visuals_per_page = 6
        current_visuals = []

        for i, visual in enumerate(spec.visuals):
            # Calculate grid position (2 columns × 3 rows per page)
            col = i % 2
            row = (i % visuals_per_page) // 2

            current_visuals.append({
                "visual_type": self._map_visual_type(visual.visual_type),
                "title": visual.title,
                "position": {
                    "x": col * 640,
                    "y": row * 360,
                    "width": 620,
                    "height": 340,
                },
                "data_bindings": {
                    "columns": visual.data_columns,
                    "aggregation": visual.aggregation,
                    "group_by": visual.group_by,
                },
                "filters": visual.filters or [],
            })

            # Start a new page every N visuals
            if len(current_visuals) >= visuals_per_page:
                pages.append({
                    "name": f"Page {len(pages) + 1}",
                    "visuals": current_visuals,
                })
                current_visuals = []

        # Remaining visuals
        if current_visuals:
            pages.append({
                "name": f"Page {len(pages) + 1}",
                "visuals": current_visuals,
            })

        return {
            "title": spec.title,
            "description": spec.description,
            "dataset_id": dataset_id,
            "theme": spec.theme,
            "layout": spec.page_layout,
            "pages": pages,
        }

    def export_template(self, template: Dict, output_path: str) -> None:
        """Write the report template to a JSON file (encrypted)."""
        raw = json.dumps(template, indent=2).encode()
        encrypted = self._enc.encrypt(raw)
        with open(output_path, "wb") as f:
            f.write(encrypted)
        self._audit.log(
            action="TEMPLATE_EXPORTED",
            details={"path": output_path},
        )
