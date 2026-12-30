import asyncio

from alembic import context
from inferencegrid.config import load_settings
from inferencegrid.persistence.database import make_engine
from inferencegrid.persistence.models import Base
from sqlalchemy.engine import Connection


def apply(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def migrate() -> None:
    engine = make_engine(load_settings())
    try:
        async with engine.connect() as connection:
            await connection.run_sync(apply)
    finally:
        await engine.dispose()


migrate_connection = context.config.attributes.get("connection")
if migrate_connection is not None:
    apply(migrate_connection)
else:
    asyncio.run(migrate())
