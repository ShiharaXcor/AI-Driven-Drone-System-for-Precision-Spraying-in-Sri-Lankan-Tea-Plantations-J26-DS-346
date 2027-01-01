import os

# Settings are read from environment variables (the .env file).
# The second value is the default, used if the variable is not set.
APP_ENV = os.getenv("APP_ENV", "development")
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")


# --- Database and file storage (set by docker-compose / .env) ---
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql+psycopg://teadrone:teadrone_dev@db:5432/teadrone"
)
STORAGE_DIR = os.getenv("STORAGE_DIR", "/app/storage")