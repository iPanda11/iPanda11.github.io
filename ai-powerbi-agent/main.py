#!/usr/bin/env python3
"""
AI Power BI Dashboard Agent — CLI Entry Point

Usage:
  python main.py create "Show me monthly revenue trends with a breakdown by region"
  python main.py preview "Top 10 customers by total spend with a KPI card for total revenue"
  python main.py explore my_database
  python main.py sample my_database "SELECT TOP 100 * FROM Sales"
  python main.py interactive
"""

import argparse
import json
import sys
from typing import Optional

from agent.core import DashboardAgent
from config.settings import Settings
from security.encryption import EncryptionService


def create_dashboard(agent: DashboardAgent, description: str) -> None:
    """Parse description and build a Power BI dashboard."""
    print(f"\n{'='*60}")
    print("AI Power BI Agent — Creating Dashboard")
    print(f"{'='*60}\n")
    print(f"Description: {description}\n")

    # Preview the spec first
    print("Parsing your description...")
    spec = agent.preview_spec(description)
    print(f"\nDashboard Title: {spec['title']}")
    print(f"Data Source:     {spec['data_source']}")
    print(f"Visuals:         {len(spec['visuals'])}")
    for i, v in enumerate(spec["visuals"], 1):
        print(f"  {i}. [{v['visual_type']}] {v['title']}")
    print()

    # Confirm and build
    confirm = input("Proceed with building this dashboard? [y/N] ").strip().lower()
    if confirm != "y":
        print("Cancelled.")
        return

    print("\nBuilding dashboard...")
    result = agent.create_dashboard(description)

    print(f"\nDashboard created successfully!")
    print(f"  Dataset ID:    {result['dataset_id']}")
    print(f"  Tables:        {result.get('tables_fetched', [])}")
    print(f"  Row counts:    {result.get('row_counts', {})}")
    print(f"  Visuals:       {len(result.get('visuals', []))}")

    # Save the template
    template_path = f"{spec['title'].replace(' ', '_').lower()}_template.json"
    with open(template_path, "w") as f:
        json.dump(result.get("report_template", {}), f, indent=2)
    print(f"  Template:      {template_path}")


def preview_spec(agent: DashboardAgent, description: str) -> None:
    """Parse description and display the spec without building."""
    print(f"\n{'='*60}")
    print("AI Power BI Agent — Preview Mode")
    print(f"{'='*60}\n")

    spec = agent.preview_spec(description)
    print(json.dumps(spec, indent=2))


def explore_source(agent: DashboardAgent, source_name: str) -> None:
    """Explore a registered data source."""
    print(f"\nExploring source: {source_name}\n")
    info = agent.explore_source(source_name)
    print(f"Tables ({len(info['tables'])}):")
    for table in info["tables"]:
        print(f"  - {table}")
        schema = info["schemas"].get(table, {})
        for col, dtype in schema.items():
            print(f"      {col}: {dtype}")


def sample_data(agent: DashboardAgent, source: str, query: str) -> None:
    """Fetch and display sample data."""
    result = agent.sample_data(source, query)
    print(f"\nTotal rows: {result['row_count']}")
    print(f"Columns: {result['columns']}\n")
    for row in result["sample_rows"]:
        print(json.dumps(row, default=str))


def interactive_mode(agent: DashboardAgent) -> None:
    """Run an interactive conversation loop."""
    print(f"\n{'='*60}")
    print("AI Power BI Agent — Interactive Mode")
    print(f"{'='*60}")
    print("\nDescribe the dashboard you want, or use commands:")
    print("  /sources      — list registered data sources")
    print("  /explore NAME — explore a data source")
    print("  /preview DESC — preview spec without building")
    print("  /quit         — exit\n")

    last_result = None

    while True:
        try:
            user_input = input("You > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            break

        if not user_input:
            continue

        if user_input.lower() in ("/quit", "/exit", "/q"):
            print("Goodbye.")
            break

        if user_input.lower() == "/sources":
            sources = agent.list_sources()
            if not sources:
                print("No data sources registered. Use register_* methods first.")
            for src in sources:
                print(f"  [{src['type']}] {src['name']} — tables: {src.get('tables', [])}")
            continue

        if user_input.lower().startswith("/explore "):
            name = user_input[9:].strip()
            try:
                explore_source(agent, name)
            except Exception as e:
                print(f"Error: {e}")
            continue

        if user_input.lower().startswith("/preview "):
            desc = user_input[9:].strip()
            try:
                preview_spec(agent, desc)
            except Exception as e:
                print(f"Error: {e}")
            continue

        # If we have a previous result, treat input as refinement
        if last_result and user_input.lower().startswith("/refine "):
            feedback = user_input[8:].strip()
            print("Refining dashboard...")
            try:
                last_result = agent.refine_dashboard(
                    last_result["spec"], feedback
                )
                print("Dashboard refined successfully!")
                print(f"  Dataset ID: {last_result['dataset_id']}")
            except Exception as e:
                print(f"Error: {e}")
            continue

        # Default: treat as a new dashboard description
        print("\nParsing your request...")
        try:
            spec = agent.preview_spec(user_input)
            print(f"\nPlanned Dashboard: {spec['title']}")
            print(f"Source: {spec['data_source']}")
            print(f"Visuals ({len(spec['visuals'])}):")
            for i, v in enumerate(spec["visuals"], 1):
                print(f"  {i}. [{v['visual_type']}] {v['title']}")

            confirm = input("\nBuild this dashboard? [y/N] ").strip().lower()
            if confirm == "y":
                print("Building...")
                last_result = agent.create_dashboard(user_input)
                print(f"Done! Dataset ID: {last_result['dataset_id']}")
                print("Use '/refine <feedback>' to adjust.")
            else:
                print("Skipped. Describe another dashboard or refine.")
        except Exception as e:
            print(f"Error: {e}")


def main():
    parser = argparse.ArgumentParser(
        description="AI Power BI Dashboard Agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # create
    p_create = subparsers.add_parser("create", help="Create a dashboard from a description")
    p_create.add_argument("description", help="Natural language dashboard description")

    # preview
    p_preview = subparsers.add_parser("preview", help="Preview the parsed spec without building")
    p_preview.add_argument("description", help="Natural language dashboard description")

    # explore
    p_explore = subparsers.add_parser("explore", help="Explore a registered data source")
    p_explore.add_argument("source", help="Data source name")

    # sample
    p_sample = subparsers.add_parser("sample", help="Fetch sample data from a source")
    p_sample.add_argument("source", help="Data source name")
    p_sample.add_argument("query", help="SQL query or file path")

    # interactive
    subparsers.add_parser("interactive", help="Start interactive mode")

    # generate-key
    subparsers.add_parser("generate-key", help="Generate a new encryption key")

    # validate
    subparsers.add_parser("validate", help="Validate configuration")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    if args.command == "generate-key":
        key = EncryptionService.generate_key()
        print(f"Generated encryption key:\n{key}")
        print("\nSet this as MASTER_ENCRYPTION_KEY in your .env file.")
        return

    if args.command == "validate":
        settings = Settings()
        issues = settings.validate()
        if issues:
            print("Configuration issues found:")
            for issue in issues:
                print(f"  - {issue}")
            sys.exit(1)
        else:
            print("All required settings are configured.")
        return

    # Initialize agent
    settings = Settings()
    issues = settings.validate()
    if issues:
        print("Configuration issues (set environment variables or .env):")
        for issue in issues:
            print(f"  - {issue}")
        sys.exit(1)

    with DashboardAgent(settings) as agent:
        if args.command == "create":
            create_dashboard(agent, args.description)
        elif args.command == "preview":
            preview_spec(agent, args.description)
        elif args.command == "explore":
            explore_source(agent, args.source)
        elif args.command == "sample":
            sample_data(agent, args.source, args.query)
        elif args.command == "interactive":
            interactive_mode(agent)


if __name__ == "__main__":
    main()
