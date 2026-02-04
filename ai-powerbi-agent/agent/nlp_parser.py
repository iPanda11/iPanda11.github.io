"""
Natural Language Parser for dashboard descriptions.

Takes a free-text description of the desired dashboard output and
produces a structured DashboardSpec that the builder can execute.

Uses OpenAI-compatible LLM APIs (Azure OpenAI, OpenAI, or local
models) to interpret the user's intent.
"""

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from openai import OpenAI


@dataclass
class VisualSpec:
    """Specification for a single visual / chart."""
    visual_type: str  # "bar_chart", "line_chart", "table", "card", "pie_chart", etc.
    title: str
    data_columns: List[str]
    aggregation: Optional[str] = None  # "sum", "avg", "count", "min", "max"
    group_by: Optional[List[str]] = None
    filters: Optional[List[Dict[str, Any]]] = None
    sort_by: Optional[str] = None
    sort_order: str = "desc"
    format_options: Dict[str, Any] = field(default_factory=dict)


@dataclass
class DashboardSpec:
    """Full specification for a dashboard parsed from natural language."""
    title: str
    description: str
    data_source: str  # connector name or data source identifier
    query: Optional[str] = None  # SQL query or file path
    tables: List[str] = field(default_factory=list)
    visuals: List[VisualSpec] = field(default_factory=list)
    filters: List[Dict[str, Any]] = field(default_factory=list)
    refresh_schedule: Optional[str] = None
    theme: str = "default"
    page_layout: str = "landscape"  # "landscape" or "portrait"
    raw_description: str = ""

    def to_dict(self) -> Dict:
        """Serialise to a plain dict."""
        return {
            "title": self.title,
            "description": self.description,
            "data_source": self.data_source,
            "query": self.query,
            "tables": self.tables,
            "visuals": [
                {
                    "visual_type": v.visual_type,
                    "title": v.title,
                    "data_columns": v.data_columns,
                    "aggregation": v.aggregation,
                    "group_by": v.group_by,
                    "filters": v.filters,
                    "sort_by": v.sort_by,
                    "sort_order": v.sort_order,
                    "format_options": v.format_options,
                }
                for v in self.visuals
            ],
            "filters": self.filters,
            "refresh_schedule": self.refresh_schedule,
            "theme": self.theme,
            "page_layout": self.page_layout,
        }


# The system prompt that guides the LLM in parsing dashboard descriptions.
_SYSTEM_PROMPT = """You are a Power BI dashboard specification parser. Your job is to
take a natural language description of a desired dashboard and produce a
structured JSON specification.

You will be given:
1. The user's description of the dashboard they want.
2. Optionally, a list of available data sources with their schemas.

You must return ONLY valid JSON (no markdown, no explanation) with this structure:

{
  "title": "Dashboard title",
  "description": "Brief description",
  "data_source": "name of the data source to use",
  "query": "SQL query or file path if applicable",
  "tables": ["table1", "table2"],
  "visuals": [
    {
      "visual_type": "bar_chart|line_chart|pie_chart|table|card|area_chart|scatter|map|gauge|treemap|funnel|waterfall|kpi",
      "title": "Visual title",
      "data_columns": ["column1", "column2"],
      "aggregation": "sum|avg|count|min|max|none",
      "group_by": ["grouping_column"],
      "filters": [{"column": "col", "operator": "eq|gt|lt|contains|between", "value": "..."}],
      "sort_by": "column_name",
      "sort_order": "asc|desc",
      "format_options": {}
    }
  ],
  "filters": [{"column": "col", "operator": "eq", "value": "..."}],
  "refresh_schedule": "daily|hourly|weekly|null",
  "theme": "default|dark|corporate",
  "page_layout": "landscape|portrait"
}

Rules:
- Choose the most appropriate visual types for the data described.
- If the user mentions KPIs or single metrics, use "card" or "kpi" visual types.
- If time series data is implied, prefer "line_chart" or "area_chart".
- If comparisons between categories, prefer "bar_chart".
- If proportions or percentages, prefer "pie_chart" or "treemap".
- Infer aggregations from context (e.g. "total sales" → sum, "average price" → avg).
- If you cannot determine a value, use reasonable defaults.
"""


class NLPParser:
    """Parse natural language dashboard descriptions into DashboardSpec."""

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o",
        base_url: Optional[str] = None,
    ):
        """
        Initialize with an OpenAI-compatible API.

        For Azure OpenAI, set *base_url* to your deployment endpoint.
        """
        self._client = OpenAI(
            api_key=api_key,
            base_url=base_url,
        )
        self._model = model

    def parse(
        self,
        description: str,
        available_sources: Optional[List[Dict]] = None,
    ) -> DashboardSpec:
        """
        Parse a natural language description into a DashboardSpec.

        *available_sources* is an optional list of dicts, each with
        "name", "type", and "schema" keys to give the LLM context.
        """
        user_msg = f"Dashboard request:\n{description}"
        if available_sources:
            sources_str = json.dumps(available_sources, indent=2)
            user_msg += f"\n\nAvailable data sources:\n{sources_str}"

        response = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.1,
            response_format={"type": "json_object"},
        )

        raw_json = response.choices[0].message.content
        spec_dict = json.loads(raw_json)
        return self._dict_to_spec(spec_dict, description)

    def refine(
        self,
        spec: DashboardSpec,
        feedback: str,
        available_sources: Optional[List[Dict]] = None,
    ) -> DashboardSpec:
        """
        Refine an existing spec based on user feedback.

        Sends the current spec + feedback to the LLM and returns
        an updated DashboardSpec.
        """
        user_msg = (
            f"Current dashboard specification:\n"
            f"{json.dumps(spec.to_dict(), indent=2)}\n\n"
            f"User feedback:\n{feedback}"
        )
        if available_sources:
            user_msg += f"\n\nAvailable data sources:\n{json.dumps(available_sources, indent=2)}"

        response = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.1,
            response_format={"type": "json_object"},
        )

        raw_json = response.choices[0].message.content
        spec_dict = json.loads(raw_json)
        return self._dict_to_spec(spec_dict, spec.raw_description)

    # ------------------------------------------------------------------
    # Conversion helper
    # ------------------------------------------------------------------

    @staticmethod
    def _dict_to_spec(d: Dict, raw_description: str = "") -> DashboardSpec:
        visuals = []
        for v in d.get("visuals", []):
            visuals.append(
                VisualSpec(
                    visual_type=v.get("visual_type", "table"),
                    title=v.get("title", ""),
                    data_columns=v.get("data_columns", []),
                    aggregation=v.get("aggregation"),
                    group_by=v.get("group_by"),
                    filters=v.get("filters"),
                    sort_by=v.get("sort_by"),
                    sort_order=v.get("sort_order", "desc"),
                    format_options=v.get("format_options", {}),
                )
            )

        return DashboardSpec(
            title=d.get("title", "Untitled Dashboard"),
            description=d.get("description", ""),
            data_source=d.get("data_source", ""),
            query=d.get("query"),
            tables=d.get("tables", []),
            visuals=visuals,
            filters=d.get("filters", []),
            refresh_schedule=d.get("refresh_schedule"),
            theme=d.get("theme", "default"),
            page_layout=d.get("page_layout", "landscape"),
            raw_description=raw_description,
        )
