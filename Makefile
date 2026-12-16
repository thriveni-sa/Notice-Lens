.PHONY: dev dev-waitress test init-db health

HOST ?= 127.0.0.1
PORT ?= 5082
PYTHON ?= python

dev:
	$(PYTHON) dev.py --host $(HOST) --port $(PORT)

dev-waitress:
	$(PYTHON) dev.py --host $(HOST) --port $(PORT) --waitress

test:
	$(PYTHON) dev.py --test

init-db:
	$(PYTHON) dev.py --init-db

health:
	$(PYTHON) dev.py --health --host $(HOST) --port $(PORT)
