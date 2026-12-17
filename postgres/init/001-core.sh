#!/bin/bash
set -Eeuo pipefail

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=ON_ERROR_STOP=1 \
  --set=CDC_PASSWORD="$CDC_PASSWORD" \
  --set=INGEST_DB_PASSWORD="$INGEST_DB_PASSWORD" \
  --set=APP_DB_PASSWORD="$APP_DB_PASSWORD" \
  --set=AIRFLOW_DB_PASSWORD="$AIRFLOW_DB_PASSWORD" \
  --set=LITELLM_DB_PASSWORD="$LITELLM_DB_PASSWORD" \
  --set=LANGFUSE_DB_PASSWORD="$LANGFUSE_DB_PASSWORD" \
  --set=AGENT_DB_PASSWORD="$AGENT_DB_PASSWORD" <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;

CREATE ROLE cdc LOGIN REPLICATION PASSWORD :'CDC_PASSWORD';
CREATE ROLE ingest LOGIN PASSWORD :'INGEST_DB_PASSWORD';
CREATE ROLE agent_app LOGIN PASSWORD :'APP_DB_PASSWORD';
CREATE ROLE airflow LOGIN PASSWORD :'AIRFLOW_DB_PASSWORD';
CREATE ROLE litellm LOGIN PASSWORD :'LITELLM_DB_PASSWORD';
CREATE ROLE langfuse LOGIN PASSWORD :'LANGFUSE_DB_PASSWORD';
CREATE ROLE agent_state LOGIN PASSWORD :'AGENT_DB_PASSWORD';

CREATE DATABASE capstone OWNER postgres;
CREATE DATABASE airflow OWNER airflow;
CREATE DATABASE litellm OWNER litellm;
CREATE DATABASE langfuse OWNER langfuse;
CREATE DATABASE agent OWNER agent_state;

\connect capstone
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS crm;
CREATE SCHEMA IF NOT EXISTS erp;
CREATE SCHEMA IF NOT EXISTS serving;

CREATE TABLE crm.accounts (
  id text PRIMARY KEY CHECK (id ~ '^C-[0-9]+$'),
  display_name text NOT NULL CHECK (length(trim(display_name)) > 0),
  region text NOT NULL,
  segment text NOT NULL CHECK (segment IN ('sme', 'mid', 'enterprise')),
  status text NOT NULL CHECK (status IN ('active', 'paused', 'pending')),
  credit_vnd bigint NOT NULL CHECK (credit_vnd >= 0),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT accounts_credit_ceiling CHECK (
    (segment = 'sme' AND credit_vnd <= 400000000) OR
    (segment = 'mid' AND credit_vnd <= 2000000000) OR
    (segment = 'enterprise' AND credit_vnd <= 10000000000)
  )
);

CREATE TABLE erp.orders (
  id text PRIMARY KEY CHECK (id ~ '^O-[0-9]+$'),
  account_id text NOT NULL REFERENCES crm.accounts(id),
  amount_vnd bigint NOT NULL CHECK (amount_vnd >= 0),
  status text NOT NULL CHECK (status IN ('draft', 'confirmed', 'paid')),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE erp.credit_requests (
  id text PRIMARY KEY CHECK (id ~ '^R-[0-9]+$'),
  account_id text NOT NULL REFERENCES crm.accounts(id),
  requested_vnd bigint NOT NULL CHECK (requested_vnd > 0 AND requested_vnd <= 5000000000),
  reason text NOT NULL CHECK (length(trim(reason)) > 0),
  status text NOT NULL CHECK (status IN ('submitted', 'approved', 'rejected')),
  idempotency_key text NOT NULL UNIQUE CHECK (length(idempotency_key) BETWEEN 8 AND 80),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE serving.account_features (
  account_id text PRIMARY KEY,
  display_name text NOT NULL,
  region text NOT NULL,
  segment text NOT NULL,
  status text NOT NULL,
  credit_vnd bigint NOT NULL,
  confirmed_order_count bigint NOT NULL,
  confirmed_total_vnd bigint NOT NULL,
  open_credit_request_count bigint NOT NULL,
  gold_version bigint NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);

GRANT USAGE ON SCHEMA crm, erp, serving TO cdc;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests TO cdc;
GRANT USAGE ON SCHEMA crm, erp, serving TO agent_app;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests, serving.account_features TO agent_app;
GRANT INSERT ON erp.credit_requests TO agent_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA erp TO agent_app;
GRANT USAGE ON SCHEMA serving TO ingest;
GRANT INSERT, UPDATE, DELETE, SELECT ON serving.account_features TO ingest;

CREATE PUBLICATION day28_publication FOR TABLE crm.accounts, erp.orders, erp.credit_requests;
SQL
