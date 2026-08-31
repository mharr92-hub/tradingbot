# RUNBOOK.md

Operational procedures for `hype-vol-bot`. Audience: you, alone, at 03:00 with limited context. Every procedure is copy-pasteable. Assumes ops user `bot` on the VPS, repo at `/home/bot/hype-vol-bot`.

---

## 0. Triage cheat-sheet (read first when paged)

```bash
ssh bot@vps
cd ~/hype-vol-bot

docker compose ps                            # are containers up?
docker compose logs --since 10m engine | tail -200
docker compose exec engine uv run python scripts/healthcheck.py     # heartbeat alive?
sqlite3 data/hype.db "SELECT * FROM bot_state ORDER BY state_id DESC LIMIT 5;"
sqlite3 data/hype.db "SELECT * FROM risk_events ORDER BY event_id DESC LIMIT 10;"
```

Three questions, in order:
1. **Is the bot HALT or PANIC?** → `bot_state` last row.
2. **Is there an open position?** → `SELECT * FROM positions WHERE side IS NOT NULL;`
3. **Is the exchange-side stop still there?** → log into Hyperliquid UI directly and verify (do not trust local state).

If 2 = yes and 3 = no → **go to "Open position without stop"** below before anything else.

---

## 1. Daily ops

Once a day (or whenever you check in):

```bash
ssh bot@vps
cd ~/hype-vol-bot

# State + day PnL + trades
sqlite3 data/hype.db <<'SQL'
SELECT state, reason, datetime(ts_ms/1000, 'unixepoch') FROM bot_state ORDER BY state_id DESC LIMIT 1;
SELECT COUNT(*) AS trades_today, SUM(realized_pnl) AS pnl_today
FROM trades WHERE entry_ts_ms >= strftime('%s', 'now', 'start of day') * 1000;
SELECT pf, win_rate, max_dd, trades FROM metrics WHERE window='30d' ORDER BY ts_ms DESC LIMIT 1;
SQL

# Vol budget consumed today
sqlite3 data/hype.db "SELECT * FROM vol_budget_daily WHERE day_utc = strftime('%Y-%m-%d', 'now');"

# Any risk events in last 24h?
sqlite3 data/hype.db "SELECT kind, datetime(ts_ms/1000,'unixepoch'), detail_json
                       FROM risk_events WHERE ts_ms > strftime('%s','now','-1 day')*1000;"

# Disk
df -h /
du -sh data/ logs/
```

Or just open the dashboard:
```bash
ssh -L 8501:localhost:8501 bot@vps      # leave running, open http://localhost:8501
```

---

## 2. Deploy

Standard deploy = new image build, rolling restart of engine, dashboard restarts automatically.

```bash
ssh bot@vps
cd ~/hype-vol-bot

# 1. Pull or copy the new code (git pull / scp / rsync — your choice)
git fetch && git status

# 2. Pre-deploy gates (DO NOT SKIP)
docker compose run --rm --no-deps engine uv run ruff check .
docker compose run --rm --no-deps engine uv run mypy src
docker compose run --rm --no-deps engine uv run pytest -m "unit or integration"

# 3. Tag the current image as previous (rollback target)
docker tag hype-vol-bot:latest hype-vol-bot:previous

# 4. Build new image
docker compose build engine

# 5. Backup state BEFORE swap
ts=$(date -u +%Y%m%dT%H%M%SZ)
tar czf "../hvb-backup-${ts}.tgz" data config .env

# 6. Apply migrations if any (idempotent — safe to re-run)
docker compose run --rm --no-deps engine uv run python scripts/init_db.py

# 7. Rolling restart
docker compose up -d engine dashboard

# 8. Post-deploy verification (within 2 minutes)
sleep 30
docker compose ps
docker compose logs --since 2m engine | grep -E "boot|sync|READY|error|panic" -i
docker compose exec engine uv run python scripts/healthcheck.py
sqlite3 data/hype.db "SELECT state, reason, datetime(ts_ms/1000,'unixepoch')
                       FROM bot_state ORDER BY state_id DESC LIMIT 3;"

# Expected: last state ∈ {SYNC, READY}, no PANIC, heartbeat fresh (<60s).
```

**Hard rule:** never deploy with an open position. If `positions.side IS NOT NULL`, either wait for it to close or use the **flatten before deploy** procedure (§ 5.2).

---

## 3. Rollback

If a deploy looks bad (panic loop, signing errors, unexpected behavior), roll back immediately.

```bash
ssh bot@vps
cd ~/hype-vol-bot

# 1. Stop new container
docker compose stop engine

# 2. Tag swap: previous → latest
docker tag hype-vol-bot:latest hype-vol-bot:bad
docker tag hype-vol-bot:previous hype-vol-bot:latest

# 3. Restart with old image
docker compose up -d engine dashboard

# 4. Verify
docker compose logs --since 2m engine | tail -100
sqlite3 data/hype.db "SELECT state, reason FROM bot_state ORDER BY state_id DESC LIMIT 3;"
```

If the rollback also fails (very rare — would mean state-file incompatibility), restore from backup:

```bash
docker compose down
tar xzf ../hvb-backup-<TIMESTAMP>.tgz
docker compose up -d engine dashboard
```

**After rollback, do not redeploy until root-cause is in the journal/logs.** Use `/halt` via Telegram while investigating.

---

## 4. Upgrade

### 4.1 Dependency upgrade (non-breaking)

```bash
cd ~/hype-vol-bot
uv lock --upgrade                          # regenerate uv.lock
# inspect diff; commit lockfile
git add uv.lock && git commit -m "deps: upgrade"
# follow standard Deploy procedure (§ 2)
```

### 4.2 Python or Hyperliquid SDK major version bump

```bash
# 1. Branch
git checkout -b upgrade/<thing>

# 2. Bump in pyproject.toml; uv lock
uv lock --upgrade-package <pkg>

# 3. Run FULL test suite including replay + chaos
docker compose build engine
docker compose run --rm engine uv run pytest -m "unit or integration or replay or chaos"

# 4. Run backtest, confirm OOS PF unchanged ±0.1
docker compose run --rm engine uv run python -m src.cli.run_backtest \
    --config config/strategy.yaml --start "2025-01-01" --end "2026-05-01"

# 5. Paper-trade testnet for ≥48h with new build
HL_MODE=testnet docker compose up -d engine
# Watch for: signing failures, decoding errors, latency regressions.

# 6. Only then merge + deploy mainnet (§ 2).
```

### 4.3 Schema migration

Adding columns / tables only; never DROP or rename in place.

```bash
# 1. New file in migrations/, e.g. migrations/002_add_thing.sql
# 2. Bump SCHEMA_VERSION constant in src/data/schema.py
# 3. Test migration applies cleanly on a copy of prod data:
cp data/hype.db /tmp/hvb-test.db
DB_PATH=/tmp/hvb-test.db docker compose run --rm --no-deps engine uv run python scripts/init_db.py
sqlite3 /tmp/hvb-test.db ".schema thing"
# 4. Standard Deploy (§ 2) — apply_migrations runs at boot too, idempotent.
```

---

## 5. Panic shutdown

### 5.1 Soft halt (preferred — keeps any open position with its stop in place)

```telegram
/halt
```

or equivalently:

```bash
ssh bot@vps
cd ~/hype-vol-bot
docker compose exec engine uv run python -c "
from src.bot.state import BotState
from src.data.store import Store, BotStateRow
import os, time, ulid
store = Store(os.environ['DB_PATH'])
store.set_bot_state(BotStateRow(int(time.time()*1000), 'HALT', 'manual via runbook', os.environ.get('BOOT_ID','manual')))
"
```

Effect: no new entries; open position + its exchange stop remain. Re-arm with `/resume` (full reconcile required to pass).

### 5.2 Flatten (close open position market, then halt)

```telegram
/flatten
```

or, exchange-direct:

```bash
# Use this if Telegram or engine is unresponsive.
docker compose exec engine uv run python scripts/flatten.py --confirm
```

`scripts/flatten.py` (Phase 1 will implement): reads positions from exchange, cancels all open orders, places opposite-side IOC market for full size, waits for fill, writes journal entry, sets bot_state to HALT.

### 5.3 Container stop (last resort — leaves exchange state untouched)

```bash
docker compose stop engine
# Open position + exchange stop remain on Hyperliquid. SL still protects you.
```

### 5.4 Total kill (engine + dashboard down, do not auto-restart)

```bash
docker compose down                        # stop both, keep state
# OR for absolute paranoia:
docker compose down && systemctl stop docker
# Then manually verify on Hyperliquid UI: position size, open stops/TPs.
```

### 5.5 Emergency env-var halt (no SSH? use this prior path)

If you keep `RISK_OVERRIDE_DISABLE_TRADING=true` in `.env` and `docker compose up -d engine`, the engine refuses every new entry on the next loop tick. Useful when you've prepared the override ahead of time but lost shell access.

---

## 6. Common incidents

### 6.1 PANIC: API unreachable

**Symptom:** Telegram alert "PANIC: hl client unhealthy >60s". Container exited non-zero.

**Investigate:**
```bash
docker compose logs --since 30m engine | grep -i "hl\|panic\|error" | tail -100
curl -s -o /dev/null -w "%{http_code}\n" https://api.hyperliquid.xyz/info
ping -c 3 api.hyperliquid.xyz
```

**Resolve:**
- If Hyperliquid is genuinely down → wait, do not redeploy. Open position (if any) is still protected by exchange-side SL.
- If only your VPS lost network → check `ufw status`, `systemctl status systemd-networkd`. Once restored, `docker compose up -d engine` boots → SYNC → reconciles. If exchange shows divergence, engine goes HALT — investigate per § 6.4.

### 6.2 PANIC: clock drift

**Symptom:** signing failures, "invalid signature timestamp", PANIC.

**Resolve:**
```bash
systemctl status chrony
chronyc tracking                            # check System time offset
sudo chronyc makestep                       # force-step
date -u
# Once drift < 1s, restart:
docker compose up -d engine
```

### 6.3 PANIC: db corrupt

**Symptom:** `database disk image is malformed` in logs.

**Resolve:**
```bash
docker compose stop engine
cp data/hype.db data/hype.db.broken
sqlite3 data/hype.db.broken ".recover" | sqlite3 data/hype.db.recovered
mv data/hype.db data/hype.db.broken_keep
mv data/hype.db.recovered data/hype.db
docker compose up -d engine
```

If recover fails, restore from latest `hvb-backup-*.tgz`. Trades after the backup must be reconstructed from exchange fill history + journal logs.

### 6.4 Open position without exchange-side stop (CRITICAL)

**Symptom:** reconcile reports `discrepancies: ["position EXISTS but no reduce-only stop found"]`, bot goes HALT.

**Resolve manually — DO NOT rely on bot to fix itself:**
1. Open Hyperliquid UI, verify position size, side, mark price.
2. Decide: close manually, or place a manual stop matching `config/strategy.yaml` rules.
3. Once exchange state matches what the bot's reconciler expects (position + stop), issue `/resume`.

### 6.5 HALT: daily loss cap hit

**Symptom:** `bot_state.state = HALT`, `reason = 'daily_loss_cap'`.

**Resolve:** *Do nothing.* This is by design. Auto-resume happens at next UTC midnight when daily counter resets. If you want to disable trading for longer, leave HALT and re-arm manually when ready with `/resume`.

### 6.6 HALT: vol budget exhausted

**Symptom:** `risk_events.kind = 'vol_budget_exhausted'`.

**Resolve:** Same as 6.5 — design behavior. Vol budget resets at UTC midnight. Review the day's trades in the journal; if the budget exhausted on losers, consider whether `max_daily_vol_budget` should be tightened.

### 6.7 WS feed lag warning

**Symptom:** `kill_switch:ws_age` events, but bot stays in READY (kill switch trips → next-tick cooldown, not HALT).

**Resolve:**
```bash
docker compose logs --since 5m engine | grep -i ws
docker compose restart engine               # forces WS reconnect
```

If recurring, check VPS network or upstream Hyperliquid WS health.

### 6.8 Telegram bot not responding

**Symptom:** `/status` no reply.

**Resolve:**
```bash
docker compose logs --since 10m engine | grep -i telegram
# Common causes: token rotated, user id not in TELEGRAM_ALLOWED_USER_IDS, Telegram API outage.
# Verify token:
curl -s "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/getMe"
```

Telegram non-functional ≠ bot non-functional. Engine keeps trading. Investigate Telegram separately.

### 6.9 Backtest result diverges from live

**Symptom:** Live PF significantly below backtest PF.

**Investigate:**
1. Compare slippage: `sqlite3 data/hype.db "SELECT AVG(slippage_bps) FROM trades WHERE exit_ts_ms IS NOT NULL;"` vs your cost model.
2. Compare regime distribution: `SELECT regime, COUNT(*) FROM trades GROUP BY regime;` vs backtest counts.
3. Funding paid: `SELECT SUM(CAST(funding_paid AS REAL)) FROM trades;`

**Resolve:** recalibrate `CostsConfig` in `src/backtest/costs.py` to match observed live numbers, re-run backtest, decide whether strategy still passes the OOS PF gate.

---

## 7. Recovery from PANIC

PANIC is **terminal** — Docker does not auto-restart from PANIC by design (restart policy is `unless-stopped`, but engine exits non-zero on PANIC and we *want* you to look at it).

```bash
# 1. Engine container is stopped with exit code 1
docker compose ps

# 2. Read the PANIC reason
docker compose logs --tail 200 engine | grep -i panic -A 5

# 3. Look at the last bot_state + last risk_event
sqlite3 data/hype.db "SELECT * FROM bot_state ORDER BY state_id DESC LIMIT 3;"
sqlite3 data/hype.db "SELECT * FROM risk_events ORDER BY event_id DESC LIMIT 5;"

# 4. Check exchange state directly via UI. Confirm:
#    - position size matches positions table
#    - any open orders are expected (or cancel manually)
#    - if a stop is missing on an open position → place one manually before restarting

# 5. Address root cause:
#    - clock drift   → § 6.2
#    - API outage   → wait
#    - db corrupt   → § 6.3
#    - signing fail → rotate API key, update .env
#    - unhandled exc → fix code, redeploy

# 6. Restart
docker compose up -d engine
# Engine boots → SYNC → reconciles → READY (or HALT if it still finds divergence).
```

---

## 8. Quarterly hygiene

- Rotate Hyperliquid API key (UI → revoke → create new → update `.env` → redeploy).
- Verify withdraw permission still **disabled** on API key.
- Verify Telegram allowed-user list still correct (remove any old ids).
- Take a manual backup, store off-VPS (`scp hvb-backup-*.tgz local:~/backups/`).
- Re-run backtest with latest 30 days appended; confirm OOS PF still ≥ 1.5.
- Vacuum SQLite: `docker compose exec engine sqlite3 /app/data/hype.db "VACUUM;"`.
- Review every `risk_events` row from the quarter; tighten caps if any breach was avoidable.
- Re-read this RUNBOOK and the ARCHITECTURE.md — the deploy you wrote 3 months ago is now operated by someone with most of your context paged out (yourself).
