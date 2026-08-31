"""Typer CLI entry point for hype-vol-bot."""

from __future__ import annotations

import typer

from ..data.store import check_db_health, default_db_path, initialize_database

app = typer.Typer(help="hype-vol-bot CLI")


@app.command()
def init_db() -> None:
    """Initialize SQLite database and run migrations."""

    db_path = default_db_path()
    applied = initialize_database(db_path)
    typer.echo(f"Database initialized: {applied} migration(s) applied to {db_path}")


@app.command()
def healthcheck() -> None:
    """Check SQLite database health and exit with 0/1 status."""

    db_path = default_db_path()
    health = check_db_health(db_path)
    if not health.ok:
        missing = ", ".join(health.missing_tables)
        detail = f"; missing tables: {missing}" if missing else ""
        error = f"; error: {health.error}" if health.error else ""
        typer.echo(f"DB unhealthy at {db_path}: schema={health.schema_version}{detail}{error}")
        raise typer.Exit(code=1)

    typer.echo(f"DB healthy at {db_path}: schema={health.schema_version}")


@app.command()
def backtest(
    config: str = typer.Option("config/strategy.yaml", "--config", help="Strategy config file"),
    configs: str = typer.Option("A,B,C", "--configs", help="Comma-separated config names"),
) -> None:
    """Run backtest with walk-forward optimization."""

    typer.echo(f"Running backtest with config {config} and configs: {configs}")
    # TODO: Build MarketData + Store + Backfiller, run, and print summary.
    typer.echo("Backtest completed")


@app.command()
def paper(
    duration_seconds: int = typer.Option(
        300, "--duration-seconds", help="Bounded paper duration, max 21600s"
    ),
    mode: str = typer.Option("mainnet", "--mode", help="Read-only market-data mode: mainnet or testnet"),
    log_path: str = typer.Option("logs/paper_dry_run.log", "--log-path", help="Paper run log path"),
    summary_path: str = typer.Option(
        "logs/paper_dry_run_summary.md", "--summary-path", help="Paper run summary path"
    ),
) -> None:
    """Run paper mode with read-only market data and planned orders only."""

    from .run_paper import run

    summary = run(duration_seconds=duration_seconds, mode=mode, log_path=log_path, summary_path=summary_path)
    typer.echo(
        "Paper dry run completed: "
        f"signals={summary.signals_observed}, planned={summary.planned_trades}, orders={summary.orders_placed}"
    )
    if summary.errors:
        typer.echo(f"Errors: {len(summary.errors)}")
        raise typer.Exit(code=1)


@app.command()
def books(
    book: str = typer.Option("all", "--book", help="BTC_LONG, HYPE_LONG, ALT_SHORT, or all"),
    db_path: str = typer.Option("data/hype.db", "--db-path"),
) -> None:
    """Run the Python source-of-truth research-book backtest (paper only)."""

    from .run_books import main as run_books_main

    argv = ["--db-path", db_path]
    if book:
        argv.extend(["--book", book])
    raise typer.Exit(run_books_main(argv))


@app.command()
def v2(
    db_path: str = typer.Option("data/hype.db", "--db-path"),
) -> None:
    """Run the V2 constitution research report (paper only)."""

    from .run_v2 import main as run_v2_main

    raise typer.Exit(run_v2_main(["--db-path", db_path]))


@app.command()
def live() -> None:
    """Run live trading on mainnet (refused in Phase 1A/1B scaffold)."""

    typer.echo("Live trading is disabled.")
    typer.echo("This scaffold does not support live trading yet.")
    typer.echo("Use paper mode for testing on testnet.")
    raise typer.Exit(code=1)


@app.command()
def flatten() -> None:
    """Emergency: close all positions and cancel all orders."""

    typer.echo("FLATTEN requested, but execution is not implemented in this phase.")
    raise typer.Exit(code=1)


@app.command()
def dashboard() -> None:
    """Start Streamlit dashboard."""

    typer.echo("Run: uv run streamlit run src/dashboard/app.py")


def main() -> None:
    """Main entry point."""

    app()


if __name__ == "__main__":
    main()
