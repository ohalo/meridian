# Meridian · Quant Research Platform

[简体中文](README.md) | English

A **fully local** quant research platform: strategy authoring, RQAlpha backtesting and batch backtesting, report archives, paper trading, a research workbench and market-data management — everything runs on your own machine, with no dependence on third-party platforms.

Vue 3 frontend, Flask + RQAlpha backend, built-in Jupyter Lab workbench; one-command Docker Compose deployment (MariaDB + backend + Jupyter + nginx frontend). No login by default; the frontend binds to `127.0.0.1` only.

## Screenshots

![Overview](docs/assets/screen0.png?v=3)
![Strategies](docs/assets/screen1.png?v=3)
![Report library](docs/assets/screen2.png?v=3)
![Market data](docs/assets/screen3.png?v=3)

## Information Architecture: Six Sections

| Section | Contents |
|---------|----------|
| Overview | Front page: paper-trading total value, strategy/report counts, latest activity, batch & agent task feeds |
| Strategies | Strategy registry (uuid): folder grouping + source/runnability facets + search; IDE workbench for edit/compile/run |
| Backtest | Batch backtest (JoinQuant corpus → rqalpha) + report library (single/batch/paper aggregated) |
| Paper | Paper trading: virtual accounts bound to strategies, simulated daily at close; equity/positions/trades/logs |
| Research | Research workbench (Jupyter Lab) / AI research (vibe-trading integration) / AI engineering (built-in agent task console) |
| Data | Overview, download config, Python packages, VnPy futures, ETF data, free quotes, run logs |

## Highlights

- **Strategy workbench** — schema-driven run-param modal (`adapter.param_schema`), bundle data-cutoff notice with over-range warning; unified uuid registry coexists with legacy stem strategies.
- **Batch backtest & reports** — scans JoinQuant strategy corpora, classifies statically, runs rqalpha per strategy with resume/circuit-breaker; `jq_compat` runs JoinQuant strategies unmodified; three-source report library with unified report page, CSV export and print stylesheet.
- **Paper trading** — weekday 15:30 cron with startup catch-up; realistic matching (commissions, stamp duty, slippage, T+1, lot rounding); intraday runner opt-in (`PAPER_INTRADAY_ENABLED=false` by default).
- **Market data** — free RQAlpha bundle released on the 1st of each month covering through the previous month end, auto-bootstrap and monthly cron; free-quote page (Tencent → Sina → Eastmoney fallback) is for quoting/verification only, **not for backtesting**; import scripts for US equities (Yahoo), futures and minute bars into MariaDB.
- **AI integration** — vibe-trading research channel, built-in agent task console, and an MCP server for loopback status queries.

## Docker Deployment

Prerequisites: Docker + Compose; ≥ 5 GB free disk (first boot downloads the ~1 GB bundle asynchronously); set `JUPYTER_TOKEN` (required).

```bash
cp .env.example .env
docker compose up --build -d
```

- Frontend: `http://localhost:8088` (bound to `127.0.0.1` only).
- Backend API and Jupyter are reverse-proxied same-origin (`/api`, `/jupyter`).

**Security boundary**: no authentication by default (`AUTH_ENABLED=false`) — anyone who can reach the port has full control (including remote strategy execution), hence loopback-only binding. LAN/public exposure and the `AUTH_ENABLED=true` caveats are documented in [INSTALL_GUIDE.md](INSTALL_GUIDE.md).

**Persistence**: named volumes `mariadb_data`, `backtest_data`, `rqalpha_bundle`, `notebooks` survive rebuilds/restarts; `docker compose down -v` deletes them permanently.

## Local Development

- Backend (`backend/`): Flask + rqalpha, port 54321; `DB_TYPE=sqlite` for a lightweight start (Docker defaults to MariaDB). API docs: `backend/README.md`. Tests: `python -m unittest discover -s tests` (989).
- Frontend (`frontend/`): Vue 3 + vue-cli + vitest; `npm run serve` / `build` / `lint` / `test:unit` (605). API base via `VUE_APP_API_BASE` at build time or `public/config.js` at runtime.
- Migrating a legacy install (old database/home dir): `scripts/migrate-to-meridian.sh` (idempotent, `--dry-run`, per-table row checks; pass the source DB name via `OLD_DB`; see CHANGELOG).

## Repository Layout

```
backend/            Flask backend (api, batch, paper, agent, market_data, report) + RQAlpha + tests
frontend/           Vue 3 frontend (pages/components/lib + vitest unit tests)
scripts/            Data import & ops scripts (US equity / futures / minute import, rename migration, quotes)
deploy/             NAS auto-deploy (cron.sh / deploy.sh / sync-github.sh)
docs/               Feature docs (batch, paper trading, reports, data management, Jupyter, AI) + archive
docker-compose.yml  mariadb + db-init + backend + jupyter + frontend (nginx)
```

## License

Apache-2.0. See `LICENSE`.
