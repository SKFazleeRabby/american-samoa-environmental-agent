from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from ai_drought_agent.app.config.settings import settings


class Database:
    def __init__(self):
        url = make_url(settings.database_url)
        connect_args = {}
        if url.get_backend_name() == "postgresql":
            if url.drivername == "postgresql":
                url = url.set(drivername="postgresql+psycopg")
            connect_args = {
                "connect_timeout": settings.database_connect_timeout_seconds,
                "options": f"{url.query.get('options', '')} -c statement_timeout={max(1, settings.query_timeout_seconds) * 1000}".strip(),
            }
        self.engine = create_engine(url, pool_pre_ping=True, connect_args=connect_args)
        self.SessionLocal = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)

    def session(self):
        return self.SessionLocal()


database = Database()
