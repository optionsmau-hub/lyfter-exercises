from sqlalchemy import insert, select, update, delete

from db import engine, contact_table


class ContactRepository:
    def __init__(self, engine):
        self.engine = engine

    def create(self, user_id, name, phone, email):
        stmt = (
            insert(contact_table)
            .values(user_id=user_id, name=name, phone=phone, email=email)
            .returning(contact_table)
        )
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            row = result.first()
            conn.commit()
            return row

    def get_all(self):
        stmt = select(contact_table)
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            return result.fetchall()

    def get_by_user_id(self, user_id):
        stmt = select(contact_table).where(contact_table.c.user_id == user_id)
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            return result.fetchall()

    def get_by_id(self, contact_id):
        stmt = select(contact_table).where(contact_table.c.id == contact_id)
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            return result.first()

    def update(self, contact_id, **fields):
        stmt = (
            update(contact_table)
            .where(contact_table.c.id == contact_id)
            .values(**fields)
            .returning(contact_table)
        )
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            row = result.first()
            conn.commit()
            return row

    def delete(self, contact_id):
        stmt = (
            delete(contact_table)
            .where(contact_table.c.id == contact_id)
            .returning(contact_table.c.id)
        )
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            row = result.first()
            conn.commit()
            return row


contact_repository = ContactRepository(engine)
