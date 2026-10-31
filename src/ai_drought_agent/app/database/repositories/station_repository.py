from sqlalchemy import select
from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Station


class StationRepository:
    def get_all(self, category: str = "weather", status: str = "active") -> list[Station]:
        if category not in ["weather", "stream", "all"]:
            raise ValueError("Invalid filter parameters. Category must be 'weather', 'stream', or 'all'.")

        if status not in ["active", "inactive", "all"]:
            raise ValueError("Invalid filter parameters. Status must be 'weather', 'stream', or 'all'.")

        stmnt = select(Station)

        if category != "all":
            stmnt = stmnt.where(Station.category==category)

        if status != "all":
            stmnt = stmnt.where(Station.status==status)

        with database.session() as session:
            return list(session.scalars(stmnt.order_by(Station.name)).all())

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