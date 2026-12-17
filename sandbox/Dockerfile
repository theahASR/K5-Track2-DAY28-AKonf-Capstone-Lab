FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY sandbox/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY sandbox /app/sandbox
# This service needs root inside its own container to access the Docker socket.
# Caller code never runs in this container; it only launches hardened disposable child containers.
USER 0:0
EXPOSE 8000
CMD ["uvicorn", "sandbox.runner:app", "--host", "0.0.0.0", "--port", "8000"]
