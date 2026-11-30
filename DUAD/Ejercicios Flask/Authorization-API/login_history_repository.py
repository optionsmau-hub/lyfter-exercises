from datetime import datetime, timezone

from sqlalchemy import insert, select

from db import engine, login_history_table


class LoginHistoryRepository:
    def __init__(self, engine):
        self.engine = engine

    def create(self, username, ip_address, successful, user_id=None):
        stmt = (
            insert(login_history_table)
            .values(
                user_id=user_id,
                username=username,
                ip_address=ip_address,
                successful=successful,
                created_at=datetime.now(timezone.utc),
            )
            .returning(login_history_table)
        )
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            row = result.first()
            conn.commit()
            return row

    def get_all(self):
        stmt = select(login_history_table)
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            return result.fetchall()

    def get_by_user_id(self, user_id):
        stmt = select(login_history_table).where(login_history_table.c.user_id == user_id)
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            return result.fetchall()


login_history_repository = LoginHistoryRepository(engine)
