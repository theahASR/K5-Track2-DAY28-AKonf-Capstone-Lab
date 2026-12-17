FROM pgvector/pgvector:pg16
COPY init/001-core.sh /docker-entrypoint-initdb.d/001-core.sh
COPY migrations/002-app-schema-usage.sql /opt/day28/migrations/002-app-schema-usage.sql
RUN chmod 0755 /docker-entrypoint-initdb.d/001-core.sh
