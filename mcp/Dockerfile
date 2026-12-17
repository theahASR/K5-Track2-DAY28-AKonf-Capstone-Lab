FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY mcp/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY mcp /app/mcp
USER 65534:65534
EXPOSE 8000
CMD ["uvicorn", "mcp.server:app", "--host", "0.0.0.0", "--port", "8000"]
