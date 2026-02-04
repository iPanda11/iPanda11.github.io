# AI Power BI Dashboard Agent

An AI-powered agent that creates Power BI dashboards from natural language descriptions. Describe the output you need, and the agent handles data retrieval, schema mapping, and dashboard creation — all with enterprise-grade security.

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    CLI / Interactive                      │
├─────────────────────────────────────────────────────────┤
│                   DashboardAgent (core)                   │
│  ┌──────────┐  ┌──────────────┐  ┌──────────────────┐  │
│  │NLP Parser │  │Dashboard     │  │Power BI Service  │  │
│  │(LLM-based)│  │Builder       │  │(REST API)        │  │
│  └──────────┘  └──────────────┘  └──────────────────┘  │
├─────────────────────────────────────────────────────────┤
│                 Data Connectors                           │
│  ┌─────┐  ┌──────────┐  ┌──────────┐                   │
│  │ SQL │  │ CSV/File │  │ REST API │                   │
│  └─────┘  └──────────┘  └──────────┘                   │
├─────────────────────────────────────────────────────────┤
│                  Security Layer                           │
│  ┌────────────┐  ┌───────────────┐  ┌──────────────┐   │
│  │ Encryption │  │Credential     │  │Audit Logger  │   │
│  │ (AES-256)  │  │Vault          │  │(JSONL)       │   │
│  └────────────┘  └───────────────┘  └──────────────┘   │
└─────────────────────────────────────────────────────────┘
```

## Quick Start

### 1. Install dependencies

```bash
cd ai-powerbi-agent
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env

# Generate an encryption key
python main.py generate-key
# Paste the key into .env as MASTER_ENCRYPTION_KEY

# Fill in Azure AD and OpenAI credentials in .env
```

### 3. Validate configuration

```bash
python main.py validate
```

### 4. Create a dashboard

```bash
# From the command line
python main.py create "Show monthly revenue trends by region with KPI cards for total revenue and order count"

# Preview without building
python main.py preview "Top 10 products by sales volume as a bar chart with a trend line"

# Interactive mode
python main.py interactive
```

## Usage Examples

### Register data sources (Python API)

```python
from agent.core import DashboardAgent

agent = DashboardAgent()

# SQL database
agent.register_sql_source(
    name="sales_db",
    connection_string="mssql+pyodbc://user:pass@server/SalesDB?driver=ODBC+Driver+18+for+SQL+Server",
    classification="CONFIDENTIAL",
)

# Local files
agent.register_file_source(
    name="reports",
    base_path="/data/monthly-reports",
)

# REST API
agent.register_api_source(
    name="crm_api",
    base_url="https://api.example.com/v2",
    api_token="your-token",
)
```

### Create dashboards with natural language

```python
# The agent interprets your description, fetches data, and builds the dashboard
result = agent.create_dashboard(
    "I need a sales performance dashboard showing:"
    " - Monthly revenue trend over the last 12 months"
    " - Revenue breakdown by product category as a pie chart"
    " - Top 10 sales reps ranked by total sales"
    " - KPI cards for total revenue, average deal size, and win rate"
)

print(f"Dataset ID: {result['dataset_id']}")
print(f"Tables created: {result['tables_fetched']}")
```

### Refine iteratively

```python
# Adjust the dashboard based on feedback
refined = agent.refine_dashboard(
    result["spec"],
    "Add a filter for date range and change the pie chart to a treemap"
)
```

## Security Features

| Feature | Implementation |
|---------|---------------|
| **Encryption at rest** | AES-256-GCM via `cryptography` library. All credentials and cached data are encrypted before storage. |
| **Credential vault** | Local encrypted vault or Azure Key Vault. Connection strings and API tokens are never stored in plaintext. |
| **Read-only data access** | SQL connector blocks all write operations (INSERT, UPDATE, DELETE, DROP, etc.) at the application level. |
| **Path traversal protection** | File connector validates all paths resolve within the configured base directory. |
| **Audit logging** | Every data access, API call, and dashboard operation is logged with timestamps, user context, and data classification. |
| **No secrets in logs** | Connection strings and tokens are excluded from audit log details. |
| **Rate limiting** | API connector respects rate-limit headers to prevent abuse. |
| **File permissions** | Credential vault files are written with `0600` permissions (owner-only). |
| **Token expiry** | Power BI OAuth tokens are refreshed automatically before expiry. |

## Project Structure

```
ai-powerbi-agent/
├── main.py                  # CLI entry point
├── requirements.txt
├── .env.example
├── .gitignore
├── config/
│   └── settings.py          # Environment-based configuration
├── agent/
│   ├── core.py              # Main orchestrator (DashboardAgent)
│   ├── nlp_parser.py        # NLP → DashboardSpec (LLM-powered)
│   └── dashboard_builder.py # Spec → Power BI resources
├── connectors/
│   ├── base.py              # Abstract base connector
│   ├── sql_connector.py     # SQL Server / PostgreSQL / MySQL
│   ├── csv_connector.py     # CSV, Excel, Parquet, JSON files
│   └── api_connector.py     # REST API connector
├── powerbi/
│   └── service.py           # Power BI REST API client
└── security/
    ├── encryption.py         # AES-256 encryption service
    ├── credentials.py        # Credential vault (local + Azure KV)
    └── audit.py              # Structured audit logging
```

## Prerequisites

- **Python 3.10+**
- **Azure AD App Registration** with Power BI API permissions:
  - `Dataset.ReadWrite.All`
  - `Report.Read.All`
  - `Dashboard.Read.All`
  - `Workspace.Read.All`
- **Power BI Pro or Premium** workspace
- **OpenAI API key** (or Azure OpenAI deployment)

## How It Works

1. **You describe** what you want: *"Monthly revenue by region with a trend line and KPI cards"*
2. **NLP Parser** sends your description to an LLM (GPT-4o) with schema context from your registered data sources. The LLM returns a structured `DashboardSpec` with visual types, columns, aggregations, and filters.
3. **Dashboard Builder** uses the spec to fetch data from the appropriate connector, applies filters, infers the Power BI schema, creates a push dataset, and uploads the rows.
4. **Power BI Service** handles all API calls — authentication, dataset creation, row pushing, and embed token generation.
5. **Security Layer** encrypts all credentials at rest, logs every operation, enforces read-only data access, and prevents path traversal.

## Configuration Reference

| Environment Variable | Required | Description |
|---------------------|----------|-------------|
| `MASTER_ENCRYPTION_KEY` | Yes | Fernet key for encrypting credentials and data at rest |
| `AZURE_TENANT_ID` | Yes | Azure AD tenant ID |
| `AZURE_CLIENT_ID` | Yes | Azure AD app registration client ID |
| `AZURE_CLIENT_SECRET` | Yes | Azure AD app registration client secret |
| `OPENAI_API_KEY` | Yes | OpenAI (or compatible) API key |
| `POWERBI_WORKSPACE_ID` | No | Target Power BI workspace ID |
| `VAULT_BACKEND` | No | `local` (default) or `azure` |
| `LLM_MODEL` | No | LLM model name (default: `gpt-4o`) |
| `OPENAI_BASE_URL` | No | Custom API endpoint (for Azure OpenAI) |
| `AUDIT_LOG_DIR` | No | Audit log directory (default: `audit_logs`) |
