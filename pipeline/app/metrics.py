from prometheus_client import Counter, Gauge, Histogram

STEPS = Counter("day28_pipeline_steps_total", "Pipeline step completions", ["step", "outcome"])
PUBLISHED_VERSION = Gauge("day28_pipeline_gold_version", "Latest published Gold version")
PUBLISHED_SECONDS = Gauge("day28_pipeline_published_seconds", "Unix time of last Gold publish")
CDC_DELAY = Gauge("day28_pipeline_cdc_delay_seconds", "CDC delay of the most recent ingested event")
STEP_SECONDS = Histogram("day28_pipeline_step_seconds", "Duration of a pipeline step", ["step"])
CONTRACT_FAILURES = Counter("day28_pipeline_contract_failures_total", "Data contract violations", ["check"])


def record(step: str, outcome: str) -> None:
    STEPS.labels(step=step, outcome=outcome).inc()
