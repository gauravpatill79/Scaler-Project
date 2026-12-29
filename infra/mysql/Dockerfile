FROM python:3.11-slim
RUN pip install --no-cache-dir mysql-connector-python==26.10.0
WORKDIR /srv
COPY migrate.py .
ENTRYPOINT ["python", "migrate.py", "--root", "/ecommerce-platform"]
