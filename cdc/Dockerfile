FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir requests==2.32.5
COPY register.py /app/register.py
USER 65534:65534
ENTRYPOINT ["python", "/app/register.py"]
