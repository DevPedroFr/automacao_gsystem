FROM python:3.11-slim

WORKDIR /app
ENV USERS_FILE_PATH=/data/users.json
VOLUME ["/data"]

# Install system dependencies for SSL/whois and network checks
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    whois \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

ENTRYPOINT ["sh", "/app/docker-entrypoint.sh"]
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
