from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from inferencegrid.config import Settings
from inferencegrid.persistence.database import make_engine
from sqlalchemy import Connection, text


def upgrade(connection: Connection) -> None:
    assert connection.scalar(text("SELECT current_database()")) == "inferencegrid_test"
    schema = f"phase_two_{uuid4().hex}"
    connection.execute(text(f"CREATE SCHEMA {schema}"))
    connection.execute(text(f"SET LOCAL search_path TO {schema}"))
    config = Config(str(Path(__file__).parents[2] / "alembic.ini"))
    config.attributes["connection"] = connection
    command.upgrade(config, "0003")
    keys = {name: uuid4() for name in ("owner", "agent", "draft", "message", "task", "trace")}
    statements = [
        "INSERT INTO users(id,email_normalized,password_hash,session_epoch) VALUES(:owner,'test@example.org','unused',4)",
        """INSERT INTO agent_definitions(id,owner_id,name,description,version,role,current,builtin,enabled,config,tool_grants)
        VALUES(:agent,:owner,'planner','test',1,'planner',true,true,true,'{}','[]')""",
        "INSERT INTO agent_capabilities VALUES (:agent,'workflow.plan',1,'{}')",
        """INSERT INTO workflows(id,owner_id,name,state,definition,limits,provider_mode,failure_policy,create_key,create_digest,context_revision)
        VALUES(:draft,:owner,'Test','CREATED','{}','{}','test','fail_fast','key',repeat('a',64),1)""",
        """INSERT INTO agent_messages(message_id,workflow_id,owner_id,task_id,sender_agent_id,recipient_agent_id,message_type,protocol_version,seq,correlation_id,deadline,payload,digest)
        VALUES(:message,:draft,:owner,:task,:agent,:agent,'capability.discover','1.0',2,:trace,now()+interval '1 minute','{}',repeat('b',64))""",
    ]
    for statement in statements:
        connection.execute(text(statement), keys)
    rows = text("""SELECT u.id,u.session_epoch,d.id,d.context_revision,a.id,c.capability,m.message_id,m.task_id,m.digest
    FROM users u JOIN workflows d ON d.owner_id=u.id JOIN agent_definitions a ON a.owner_id=u.id
    JOIN agent_capabilities c ON c.agent_id=a.id JOIN agent_messages m ON m.workflow_id=d.id""")
    before = connection.execute(rows).one()
    for revision in ("0004", "0003", "head"):
        if revision == "0003":
            command.downgrade(config, revision)
        else:
            command.upgrade(config, revision)
        assert connection.execute(rows).one() == before


async def test_preserve_phase_two_history(settings: Settings) -> None:
    engine = make_engine(settings)
    try:
        async with engine.connect() as db:
            await db.run_sync(upgrade)
            await db.rollback()
    finally:
        await engine.dispose()


def populated(connection: Connection) -> None:
    upgrade(connection)
    config = Config(str(Path(__file__).parents[2] / "alembic.ini"))
    config.attributes["connection"] = connection
    command.downgrade(config, "0004")
    connection.execute(
        text("""INSERT INTO workflow_tasks(id,owner_id,workflow_id,node_key,agent_id,spec,priority,depth,state,remaining,generation)
    SELECT task_id,owner_id,workflow_id,'plan',sender_agent_id,'{}',5,0,'RUNNING',0,1 FROM agent_messages""")
    )
    connection.execute(
        text("""INSERT INTO execution_attempts(id,task_id,ordinal,generation,state,started_at,deadline,finished_at)
    SELECT message_id,task_id,1,1,'SUCCEEDED',now(),now()+interval '1 minute',now() FROM agent_messages""")
    )
    connection.execute(
        text(
            """UPDATE workflow_tasks SET state='SUCCEEDED',winner_id=(SELECT id FROM execution_attempts),result='{"ok": true}',result_digest=repeat('c',64)"""
        )
    )
    connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    query = text(
        "SELECT t.id,t.winner_id,t.result,a.state,w.context_revision FROM workflow_tasks t JOIN execution_attempts a ON a.id=t.winner_id JOIN workflows w ON w.id=t.workflow_id"
    )
    before = connection.execute(query).one()
    for version in ("0005", "0004", "head"):
        (command.downgrade if version == "0004" else command.upgrade)(config, version)
        assert connection.execute(query).one() == before


async def test_populated_phase_three(settings: Settings) -> None:
    engine = make_engine(settings)
    try:
        async with engine.connect() as db:
            await db.run_sync(populated)
            await db.rollback()
    finally:
        await engine.dispose()
