# Mawid (موعد)

WhatsApp AI booking & follow-up agent for Jordanian SMBs. Full spec: see the
project brief. This repo currently implements **Phase 0** (dialect gauntlet
harness) and **Phase 1** (Business File format + sync/compiler) of the
roadmap — no WhatsApp/LLM wiring or booking engine yet.

## Phase 1 — Business File sync

One Markdown file per business in `businesses/<slug>.md` (front matter =
structured facts, body = free-text knowledge — see `businesses/city-dental.md`
for the annotated example). `manage.py sync` parses, validates, and compiles
a file into Postgres; any validation error aborts before the DB is touched.

```bash
pip install -r requirements.txt
psql -f schema.sql "$DATABASE_URL"        # apply the schema once

export DATABASE_URL=postgresql://mawid:mawid@localhost:5432/mawid_test
python3 manage.py sync businesses/city-dental.md
python3 manage.py sync --all
```

## Phase 0 — dialect gauntlet

```bash
python3 scripts/dialect_gauntlet.py --dry-run   # exercises the harness, no network

GEMMA_BASE_URL=... GEMMA_API_KEY=... python3 scripts/dialect_gauntlet.py \
    --model gemma-4-12b-it
```

Drop real recordings into `scripts/voice_notes/` (see its README) before
running the voice portion — missing files are reported `SKIPPED`, never
silently scored.

## Tests

```bash
pip install -r requirements.txt
export DATABASE_URL=postgresql://mawid:mawid@localhost:5432/mawid_test  # a real Postgres, sync tests hit it for real
psql -f schema.sql "$DATABASE_URL"
python3 -m pytest
```
