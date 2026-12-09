# Cite Columbus -- common tasks.
#
# Everything assumes the venv at .venv, which `make setup` creates and installs
# the package into (editable mode), so `cite` and plain `pytest` just work.

# `make setup` needs Python 3.11+. macOS ships 3.9 as `python3`, so prefer the
# newest versioned interpreter on PATH and fall back to plain python3.
PYTHON ?= $(shell for p in python3.14 python3.13 python3.12 python3.11 python3; do \
	command -v $$p >/dev/null 2>&1 && $$p -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null \
	&& echo $$p && break; done)

PY   := .venv/bin/python
PIP  := .venv/bin/pip
CITE := .venv/bin/cite

.PHONY: help setup web-setup up down fetch fetch-reddit corpus-export corpus-import corpus-download \
        index reindex ingest \
        reddit-check ask api web web-build dev serve test lint eval eval-set \
        eval-embedders eval-leak \
        test-data status clean

help:
	@echo "Setup"
	@echo "  make setup         create the venv and install the package"
	@echo "  make up            start Elasticsearch (docker compose)"
	@echo "  make down          stop Elasticsearch"
	@echo ""
	@echo "Data  (fetch = network -> data/raw/ ; index = data/raw/ -> Elasticsearch)"
	@echo "  make fetch         download every source to data/raw/ (several hours, once)"
	@echo "  make corpus-download get the shared corpus and unpack it (~10 MB)"
	@echo "  make corpus-export   publish a new corpus snapshot for the team"
	@echo "  make index         (re)build the search index from data/raw/ (fast)"
	@echo "  make reindex       rebuild the index from scratch, offline"
	@echo "  make ingest        fetch + index in one go"
	@echo "  make reddit-check  verify which Reddit backend is live"
	@echo "  make status        show index + provider status"
	@echo ""
	@echo "Use"
	@echo "  make dev           run API + web UI with hot reload  <- start here"
	@echo "  make serve         build the UI and serve everything on :8000"
	@echo "  make ask Q='...'   ask a question from the CLI"
	@echo "  make api           API only (port 8000)"
	@echo "  make web           web UI only (port 5173, proxies to :8000)"
	@echo ""
	@echo "Quality"
	@echo "  make test          run the test suite"
	@echo "  make lint          ruff check"
	@echo "  make eval-set      (re)build the retrieval eval question set"
	@echo "  make eval          Recall@5 / MRR / precision: bm25 vs knn vs hybrid"
	@echo "  make eval-embedders compare embedding models (one index each, slow)"
	@echo "  make eval-leak     how often each LLM states a rumor as fact (slow)"

# ---------------------------------------------------------------- setup
setup: web-setup
	@test -n "$(PYTHON)" || { echo "Python 3.11+ is required (brew install python@3.12)."; exit 1; }
	$(PYTHON) -m venv .venv
	$(PIP) install --upgrade pip
	$(PIP) install -e "./server[dev]"
	@echo ""
	@echo "Installed. Next:  make up && make corpus-download && make index && make dev"

web-setup:
	cd web && npm install

up:
	docker compose up -d
	@echo "Waiting for Elasticsearch..."
	@until curl -fs http://localhost:9200/_cluster/health >/dev/null 2>&1; do sleep 2; done
	@echo "Elasticsearch is up."

down:
	docker compose down

# ---------------------------------------------------------------- data
# Fetching is slow and rate-limited; do it once. Re-running only pulls what is
# missing, so it is safe to repeat and cheap to resume after an interruption.
fetch:
	$(CITE) fetch --sources legistar --since 2024-01-01 --limit 2700
	$(CITE) fetch --sources coldata  --since 2024-01-01 --limit 800
	$(CITE) fetch --sources permits  --since 2024-01-01 --limit 2000
	$(CITE) fetch --sources liquor   --since 2024-01-01 --limit 2000
	$(CITE) fetch --sources inspections --limit 5000
	$(CITE) fetch --sources commissions
	$(CITE) fetch --sources reddit   --subreddits Columbus OSU --limit 800
	$(CITE) fetch --sources violations
	@if [ -f data/zoning/columbus-title-33-34.pdf ]; then \
		$(CITE) fetch --sources zoning_code; \
	else \
		echo "Skipping zoning_code: save Title 33 from Municode to data/zoning/columbus-title-33-34.pdf (see README)."; \
	fi

# The whole corpus compresses to ~10 MB, so the slow fetch is a one-person
# job: whoever runs it exports a snapshot and everyone else imports it.
corpus-export:
	@tar czf cite-columbus-corpus.tar.gz data/raw
	@echo "Wrote cite-columbus-corpus.tar.gz ($$(du -h cite-columbus-corpus.tar.gz | cut -f1)) -- share this."
	@echo "Teammate runs: make corpus-import && make index"

# Accepts the archive wherever it landed:
#   make corpus-import
#   make corpus-import FILE=~/Downloads/cite-columbus-corpus.tar.gz
CORPUS ?= cite-columbus-corpus.tar.gz
FILE ?= $(CORPUS)

# Public, anyone-with-the-link. Swap this id if the corpus is re-uploaded.
CORPUS_URL ?= https://drive.google.com/uc?export=download&id=16Yt_YHMLiF3oBJpuxlMdSWs2luyy3F1f

corpus-download:
	@echo "Downloading corpus..."
	@curl -fsSL "$(CORPUS_URL)" -o $(CORPUS)
	@tar tzf $(CORPUS) >/dev/null 2>&1 || { \
		echo "Downloaded file is not a valid archive -- check the link in the Makefile."; \
		rm -f $(CORPUS); exit 1; }
	@echo "Got $(CORPUS) ($$(du -h $(CORPUS) | cut -f1))"
	@$(MAKE) --no-print-directory corpus-import

corpus-import:
	@f="$(FILE)"; \
	if [ ! -f "$$f" ]; then \
		for c in cite-columbus-corpus.tar.gz columbus-corpus.tar.gz \
		         ~/Downloads/cite-columbus-corpus.tar.gz ~/Downloads/columbus-corpus.tar.gz \
		         ~/Desktop/cite-columbus-corpus.tar.gz ~/Desktop/columbus-corpus.tar.gz; do \
			[ -f "$$c" ] && f="$$c" && break; \
		done; \
	fi; \
	if [ ! -f "$$f" ]; then \
		echo "Corpus archive not found."; \
		echo "  Easiest:  make corpus-download"; \
		echo "  Or point at a file you already have:"; \
		echo "    make corpus-import FILE=~/Downloads/cite-columbus-corpus.tar.gz"; \
		echo "  Or fetch everything from source (several hours):  make fetch"; \
		exit 1; \
	fi; \
	echo "Unpacking $$f"; \
	tar xzf "$$f"
	@$(CITE) status 2>/dev/null | sed -n '/Raw store/,/Embedder/p' || true
	@echo "Next: make index"

fetch-reddit:
	$(CITE) fetch --sources reddit --subreddits Columbus OSU --limit 800

# Indexing is local and deterministic -- seconds, and no network at all. This is
# what you re-run after changing chunking, the embedder, or the ES mapping.
index:
	$(CITE) index

reindex:
	$(CITE) index --recreate

ingest:
	$(CITE) ingest --sources legistar --since 2024-01-01 --limit 400

reddit-check:
	$(CITE) reddit-check

status:
	$(CITE) status

# ---------------------------------------------------------------- use
ask:
	@$(CITE) ask "$(Q)"

api:
	.venv/bin/uvicorn cite.api:app --reload --port 8000

web:
	cd web && npm run dev

web-build:
	cd web && npm run build

# Both processes, one terminal. Ctrl-C stops both.
dev:
	@echo "API on :8000, UI on http://localhost:5173"
	@trap 'kill 0' EXIT INT TERM; \
		.venv/bin/uvicorn cite.api:app --reload --port 8000 & \
		(cd web && npm run dev) & \
		wait

# Production-ish: one origin, no CORS, no Vite.
serve: web-build
	@echo "http://localhost:8000"
	.venv/bin/uvicorn cite.api:app --port 8000

# ---------------------------------------------------------------- quality
test:
	cd server && ../$(PY) -m pytest

lint:
	$(PY) -m ruff check server/src server/tests
	cd web && npx tsc --noEmit && npx oxlint --deny-warnings

test-data:
	curl -sL https://raw.githubusercontent.com/minimaxir/big-list-of-naughty-strings/master/blns.txt \
		-o server/tests/blns.txt

eval-set:
	$(CITE) eval-set --n 75

eval:
	$(CITE) eval --k 5

eval-embedders:
	$(CITE) eval-embedders --json eval/results/embedders.json

LEAK_MODELS ?= qwen3:8b qwen3.5:9b
eval-leak:
	$(CITE) eval-leak --models $(LEAK_MODELS) --repeats 3 --json eval/results/leak-neutral.json
	$(CITE) eval-leak --models $(LEAK_MODELS) --repeats 3 --variant leading --json eval/results/leak-leading.json

clean:
	rm -rf .pytest_cache .ruff_cache **/__pycache__ web/dist
