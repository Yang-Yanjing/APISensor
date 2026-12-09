FROM python:3.10-slim-bookworm
WORKDIR /opt/apisensor
COPY requirements-lock.txt .
RUN pip install --no-cache-dir -r requirements-lock.txt
COPY . .
RUN pip install --no-deps .
WORKDIR /data
ENTRYPOINT ["apisensor"]
