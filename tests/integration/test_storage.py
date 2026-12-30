from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from inferencegrid.config import Settings
from inferencegrid.persistence.database import make_engine
from inferencegrid.persistence.models import Base, User, Workflow
from psycopg import Error as PostgresError
from sqlalchemy import Connection, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker


def migration_cycle(connection: Connection) -> None:
    assert connection.scalar(text("SELECT current_database()")) == "inferencegrid_test"
    # Run DDL only inside a fresh, randomly named schema. The outer transaction
    # rolls back the schema itself, leaving all previously migrated data intact.
    schema = f"migration_{uuid4().hex}"
    connection.execute(text(f"CREATE SCHEMA {schema}"))
    connection.execute(text(f"SET LOCAL search_path TO {schema}"))
    config = Config(str(Path(__file__).parents[2] / "alembic.ini"))
    config.attributes["connection"] = connection
    expected = set(Base.metadata.tables) | {"alembic_version"}
    assert not inspect(connection).get_table_names(schema=schema)
    command.upgrade(config, "head")
    assert set(inspect(connection).get_table_names(schema=schema)) == expected
    command.downgrade(config, "base")
    assert inspect(connection).get_table_names(schema=schema) == ["alembic_version"]
    command.upgrade(config, "head")
    assert set(inspect(connection).get_table_names(schema=schema)) == expected


async def test_migration_from_empty_schema(settings: Settings) -> None:
    engine = make_engine(settings)
    try:
        async with engine.connect() as conn:
            await conn.run_sync(migration_cycle)
            await conn.rollback()
    finally:
        await engine.dispose()


async def test_constraint_failure_rolls_back_entire_transaction(settings: Settings) -> None:
    engine = make_engine(settings)
    sessions = async_sessionmaker(engine)
    email = f"{uuid4().hex}@example.org"
    try:
        with pytest.raises(IntegrityError) as exc:
            async with sessions.begin() as session:
                session.add(User(email_normalized=email, password_hash="unused"))
                await session.flush()
                session.add(User(email_normalized=email, password_hash="unused"))
        assert isinstance(exc.value.orig, PostgresError)
        assert exc.value.orig.sqlstate == "23505"
        async with sessions() as fresh:
            assert await fresh.scalar(select(User.id).where(User.email_normalized == email)) is None
    finally:
        await engine.dispose()


@pytest.mark.parametrize(("state", "code"), [("CREATED", "23503"), ("RUNNING", "23514")])
async def test_foreign_key_and_phase_state_constraints(
    settings: Settings, state: str, code: str
) -> None:
    engine = make_engine(settings)
    sessions = async_sessionmaker(engine)
    try:
        with pytest.raises(IntegrityError) as exc:
            async with sessions.begin() as session:
                session.add(
                    Workflow(
                        owner_id=uuid4(),
                        name="test",
                        definition={},
                        limits={},
                        state=state,
                        provider_mode="test",
                        failure_policy="fail_fast",
                        create_key="test",
                        create_digest="0" * 64,
                    )
                )
        assert isinstance(exc.value.orig, PostgresError)
        assert exc.value.orig.sqlstate == code
    finally:
        await engine.dispose()
