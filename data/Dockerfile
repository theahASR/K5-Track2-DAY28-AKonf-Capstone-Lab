FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir "psycopg[binary]==3.2.10"
COPY generate.py load.py /app/
ENV PG_HOST=postgres PG_PORT=5432 PG_DATABASE=capstone PG_USER=postgres
ENTRYPOINT ["/bin/sh", "-ec", "python /app/generate.py --seed \"${DATA_SEED:-28028}\" --out /tmp/generated; python /app/load.py --host \"${PG_HOST}\" --port \"${PG_PORT}\" --user \"${PG_USER}\" --database \"${PG_DATABASE}\" --password \"${PG_PASSWORD}\" --data-dir /tmp/generated"]
