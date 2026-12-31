"""Environment-backed application configuration."""

import os
from urllib.parse import quote_plus

from dotenv import load_dotenv

load_dotenv()


class Config:
    SECRET_KEY = os.environ.get("FLASK_SECRET_KEY")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": int(os.environ.get("DB_POOL_RECYCLE_SECONDS", "280")),
    }
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() in {
        "1", "true", "yes"
    }
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    WTF_CSRF_TIME_LIMIT = 3600

    @staticmethod
    def _database_uri():
        explicit_uri = os.environ.get("SQLALCHEMY_DATABASE_URI") or os.environ.get("DATABASE_URL")
        if explicit_uri:
            return explicit_uri.replace("postgres://", "postgresql://", 1)

        required = ("DB_HOST", "DB_USER", "DB_PASSWORD", "DB_NAME")
        missing = [key for key in required if not os.environ.get(key)]
        if missing:
            raise RuntimeError(
                "Database configuration is incomplete; set DATABASE_URL or "
                + ", ".join(missing)
            )

        host = os.environ["DB_HOST"]
        port = os.environ.get("DB_PORT", "3306")
        user = quote_plus(os.environ["DB_USER"])
        password = quote_plus(os.environ["DB_PASSWORD"])
        database = os.environ["DB_NAME"]
        return f"mysql+pymysql://{user}:{password}@{host}:{port}/{database}?charset=utf8mb4"
