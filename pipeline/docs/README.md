# Data lake conventions

Gold `confirmed_total_vnd` and `confirmed_order_count` count orders whose status is either `confirmed` or `paid`. `draft` orders are excluded. This definition is shared with the `DOC-ORDER-01` policy, the `serving.account_features` table, and the data MCP/agent responses.

Delta tables and manifests are stored in the MinIO `lake` bucket. Publication to Postgres occurs only after every Silver data contract check passes. A failed contract records a report in `contracts/` and quarantines the run without changing the last published Gold version.
