FROM pgvector/pgvector:pg16

COPY init/001-core.sh /docker-entrypoint-initdb.d/001-core.sh
RUN chmod 0755 /docker-entrypoint-initdb.d/001-core.sh
