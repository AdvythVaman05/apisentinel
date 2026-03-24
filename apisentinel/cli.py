"""
Command-line interface for API Sentinel.
"""

from __future__ import annotations

import logging
import signal
import sys
import threading
import time
from typing import Any

import click

from apisentinel import __version__
from apisentinel.config import load_config
from apisentinel.dashboard import create_app
from apisentinel.logger import setup_logging
from apisentinel.monitor import SnapshotStore, run_worker
from apisentinel.security import SecurityError


@click.group()
@click.version_option(version=__version__, prog_name="apisentinel")
def main() -> None:
    """Secure API monitoring and testing toolkit."""


@main.command("run")
@click.argument(
    "config_path",
    type=click.Path(exists=True, dir_okay=False, readable=True),
)
@click.option(
    "--dashboard-rate",
    default=120,
    show_default=True,
    type=click.IntRange(1, 10_000),
    help="Max dashboard HTTP requests per minute per client IP.",
)
def run_cmd(config_path: str, dashboard_rate: int) -> None:
    """Load CONFIG and start monitors plus the dashboard server."""
    try:
        cfg = load_config(config_path)
    except SecurityError as e:
        click.echo(f"Invalid configuration: {e}", err=True)
        sys.exit(2)

    setup_logging(level=cfg.log.level, log_file=cfg.log.file, console=True)
    log = logging.getLogger("apisentinel")
    store: SnapshotStore = SnapshotStore()
    stop = threading.Event()

    def _handle_sig(*_args: Any) -> None:
        stop.set()

    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, _handle_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_sig)

    workers: list[threading.Thread] = []
    for ep in cfg.endpoints:
        t = threading.Thread(
            target=run_worker,
            args=(ep, cfg, store, stop, log),
            name=f"worker-{ep.name}",
            daemon=False,
        )
        t.start()
        workers.append(t)

    app = create_app(store, rate_per_minute=dashboard_rate)

    def _serve() -> None:
        app.run(
            host=cfg.dashboard.host,
            port=cfg.dashboard.port,
            threaded=True,
            use_reloader=False,
        )

    flask_thread = threading.Thread(target=_serve, name="dashboard", daemon=True)
    flask_thread.start()
    log.info(
        "dashboard listening on http://%s:%s",
        cfg.dashboard.host,
        cfg.dashboard.port,
    )

    try:
        while not stop.is_set():
            time.sleep(0.25)
    except KeyboardInterrupt:
        stop.set()

    stop.set()
    for t in workers:
        t.join(timeout=5.0)
    click.echo("Stopped.", err=True)


if __name__ == "__main__":
    main()
