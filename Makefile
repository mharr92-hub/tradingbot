.PHONY: sync init backfill backtest v2 paper live dash test lint fmt up down logs

sync:       ; uv sync
init:       ; uv run scripts/init_db.py
backfill:   ; uv run scripts/seed_backfill.py --days 180

backtest:   ; uv run -m src.cli.run_books --all
v2:         ; uv run -m src.cli.run_v2
legacy-backtest: ; uv run -m src.cli.run_backtest --config config/strategy.yaml --configs A,B,C
paper:      ; HL_MODE=testnet uv run -m src.cli.run_paper
live:       ; HL_MODE=mainnet uv run -m src.cli.run_live
dash:       ; uv run streamlit run src/dashboard/app.py

test:       ; uv run pytest -q
lint:       ; uv run ruff check . && uv run mypy src
fmt:        ; uv run ruff format .

up:         ; docker compose up -d engine dashboard
down:       ; docker compose down
logs:       ; docker compose logs -f engine
