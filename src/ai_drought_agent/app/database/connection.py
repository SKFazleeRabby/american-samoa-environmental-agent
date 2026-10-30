from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from ai_drought_agent.app.config.settings import settings


class Database:
    def __init__(self):
        self.engine = create_engine(settings.database_url, pool_pre_ping=True)
        self.SessionLocal = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)

    def session(self):
        return self.SessionLocal()


database = Database()
