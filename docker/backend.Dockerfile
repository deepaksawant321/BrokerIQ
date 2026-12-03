FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl gnupg unixodbc-dev gcc g++ libgomp1 \
 && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc | gpg --dearmor -o /usr/share/keyrings/msprod.gpg \
 && echo "deb [signed-by=/usr/share/keyrings/msprod.gpg] https://packages.microsoft.com/debian/12/prod bookworm main" > /etc/apt/sources.list.d/mssql.list \
 && apt-get update && ACCEPT_EULA=Y apt-get install -y msodbcsql18 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY alembic.ini alembic.ini
COPY backend backend
COPY ai-services ai-services
COPY ml-engine ml-engine
COPY data-engineering data-engineering
RUN useradd -m app && chown -R app /app
USER app
EXPOSE 8000
# Apply schema migrations, then start the API (alembic.ini and backend/ are resolved from /app).
CMD ["sh", "-c", "alembic -c alembic.ini upgrade head && uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000"]
