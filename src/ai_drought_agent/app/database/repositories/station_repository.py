from sqlalchemy import select
from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Station


class StationRepository:
    def get_all(self) -> list[Station]:
        with database.session() as session:
            return list(
                session.scalars(
                    select(Station).order_by(Station.name)
                ).all()
            )

    def get_by_code(self, code:str) -> Station | None:
        with database.session() as session:
            return session.scalars(
                select(Station).where(Station.code==code)
            )

    def get_active(self) -> list[Station]:
        with database.session() as session:
            return list(
                session.scalars(
                    select(Station).where(Station.status=="active").order_by(Station.name)
                ).all()
            )

    def get_by_type(self, category:str="weather") -> list[Station]:
        with database.session() as session:
            return list(
                session.scalars(
                    select(Station).where(Station.category==category).order_by(Station.name)
                ).all()
            )