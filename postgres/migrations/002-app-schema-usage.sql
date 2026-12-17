-- Idempotent permission fix for roles created before/after CP4. This script runs
-- on every `make up`; GRANTs are safe to apply repeatedly.
GRANT USAGE ON SCHEMA crm, erp, serving TO agent_app;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests, serving.account_features TO agent_app;
GRANT INSERT ON erp.credit_requests TO agent_app;
GRANT USAGE ON SCHEMA erp TO ingest;
GRANT SELECT, INSERT, UPDATE, DELETE ON serving.account_features TO ingest;
GRANT USAGE ON SCHEMA crm, erp TO cdc;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests TO cdc;
