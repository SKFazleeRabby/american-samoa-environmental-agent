from sqlalchemy import select
from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Variable


class VariableRepository:
    def get_all(self) -> list[Variable]:
        with database.session() as session:
            return list(
                session.scalars(
                    select(Variable).order_by(Variable.code)
                ).all()
            )

    def get_by_code(self, code: str) -> Variable | None:
        with database.session() as session:
            return session.scalar(
                select(Variable).where(Variable.code == code)
            )
