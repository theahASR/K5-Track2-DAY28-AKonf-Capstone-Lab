PYTHON ?= python
.DEFAULT_GOAL := help
COMPOSE ?= docker compose

.PHONY: help init-env models up test verify stop status cp1-test seed load-data register-cdc migrate cp2-test cp3-test cp3-unit-test cp4-unit-test cp4-test cp5-unit-test cp5-test

help:
	@$(PYTHON) scripts/make_help.py

init-env:
	@$(PYTHON) scripts/init_env.py

models:
	@$(PYTHON) scripts/download_model.py

airflow-up:
	@$(COMPOSE) up -d airflow-init airflow-webserver airflow-scheduler

up:
	@$(PYTHON) scripts/up.py

cp1-test:
	@$(PYTHON) tests/cp1_core.py

seed:
	@$(PYTHON) data/generate.py --out data/generated

load-data: seed
	@$(PYTHON) data/load.py

register-cdc:
	@$(COMPOSE) run --rm register-cdc

migrate:
	@$(PYTHON) scripts/apply_migrations.py

cp2-test:
	@$(PYTHON) -c "import os,subprocess; e=os.environ.copy(); e['RUN_INTEGRATION']='1'; raise SystemExit(subprocess.call([r'$(PYTHON)','-m','unittest','discover','-s','tests','-p','test_cdc.py','-v'],env=e))"

cp3-unit-test:
	@$(PYTHON) -m unittest discover -s tests -p 'test_pipeline_unit.py' -v

cp4-unit-test:
	@$(PYTHON) -m unittest discover -s tests -p 'test_mcp_unit.py' -v

cp4-test:
	@$(PYTHON) -c "import os,subprocess; e=os.environ.copy(); e['RUN_MCP_INTEGRATION']='1'; raise SystemExit(subprocess.call([r'$(PYTHON)','-m','unittest','discover','-s','tests','-p','test_mcp_integration.py','-v'],env=e))"

cp5-unit-test:
	@$(PYTHON) -m unittest discover -s tests -p 'test_agent_unit.py' -v

cp5-test:
	@$(PYTHON) -c "import os,subprocess; e=os.environ.copy(); e['RUN_AGENT_INTEGRATION']='1'; raise SystemExit(subprocess.call([r'$(PYTHON)','-m','unittest','discover','-s','tests','-p','test_agent_integration.py','-v'],env=e))"

verify:
	@$(PYTHON) scripts/verify.py

cp3-test:
	@$(PYTHON) -c "import os,subprocess; e=os.environ.copy(); e['RUN_PIPELINE_INTEGRATION']='1'; raise SystemExit(subprocess.call([r'$(PYTHON)','-m','unittest','discover','-s','tests','-p','test_pipeline_integration.py','-v'],env=e))"

test: cp1-test
	@$(PYTHON) -m unittest discover -s tests -p 'test_*.py' -v

stop:
	@$(COMPOSE) down

status:
	@$(COMPOSE) ps
