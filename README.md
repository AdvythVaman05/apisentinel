# API Sentinel

Secure API monitoring and testing toolkit with a JSON-driven configuration file, structured logging, and a small Flask dashboard.

## Requirements

- Python 3.10+

## Install

```bash
pip install .
# or editable for development
pip install -e ".[dev]"
```

## Quick start

1. Copy and adjust `examples/sample.config.json`.
2. Run monitors and the dashboard:

```bash
apisentinel run path/to/config.json
# or
python -m apisentinel run path/to/config.json
```

3. Open the dashboard at `http://127.0.0.1:8765` (unless you changed `dashboard` in the config).

`GET /healthz` returns `{"status":"ok"}` for load balancers.

## Configuration

Top-level keys:

| Key | Purpose |
|-----|---------|
| `version` | Must be `1`. |
| `defaults` | Default timeout, interval, retries, backoff, rate limits, expected HTTP statuses, optional `json_schema`. |
| `endpoints` | List of checks; each may override defaults. |
| `dashboard` | `host`, `port`. |
| `log` | Optional `file`, `level` (`DEBUG` … `CRITICAL`). |

**Security notes:**

- URLs must be `http` or `https`; userinfo in URLs (e.g. `https://user:pass@host/`) is rejected.
- Headers named like `Authorization` / `Cookie` cannot be set from the config file (avoid committing secrets).
- Dashboard HTML omits query strings from displayed URLs to reduce accidental leakage.

See `examples/sample.config.json` for a full example.

## Development

```bash
pip install -e ".[dev]"
ruff check apisentinel tests
pytest
pytest --cov=apisentinel --cov-report=term-missing
python -m build
```

## License

MIT
