PYTHON ?= python
.DEFAULT_GOAL := help
COMPOSE ?= docker compose

.PHONY: help init-env models up test verify stop status cp1-test

help:
	@$(PYTHON) scripts/make_help.py

init-env:
	@$(PYTHON) scripts/init_env.py

models:
	@$(PYTHON) scripts/download_model.py

up:
	@$(PYTHON) scripts/up.py

cp1-test:
	@$(PYTHON) tests/cp1_core.py

verify:
	@$(PYTHON) tests/verify.py

test: cp1-test
	@$(PYTHON) -m unittest discover -s tests -p 'test_*.py' -v

stop:
	@$(COMPOSE) down

status:
	@$(COMPOSE) ps
