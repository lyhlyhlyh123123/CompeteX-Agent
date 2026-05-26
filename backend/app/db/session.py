from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from app.config import settings


DATABASE_URL = settings.DATABASE_URL
if not DATABASE_URL.startswith(("postgresql", "postgres")):
    raise RuntimeError("CompeteX-Agent requires PostgreSQL. Please set DATABASE_URL to a PostgreSQL DSN.")

engine = create_engine(DATABASE_URL, echo=False, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db():
    from app.db.models import Base

    Base.metadata.create_all(bind=engine)
    _run_lightweight_migrations()


def _run_lightweight_migrations():
    inspector = inspect(engine)
    with engine.begin() as conn:
        if "tasks" in inspector.get_table_names():
            task_columns = {column["name"] for column in inspector.get_columns("tasks")}
            if "project_id" not in task_columns:
                conn.execute(text("ALTER TABLE tasks ADD COLUMN project_id VARCHAR DEFAULT 'default_project'"))
            conn.execute(text("UPDATE tasks SET project_id = 'default_project' WHERE project_id IS NULL OR project_id = ''"))

        conn.execute(text(
            "INSERT INTO projects (id, name, description, owner, status, created_at, updated_at) "
            "VALUES ('default_project', '默认竞品分析项目', '系统自动创建的默认项目，用于兼容历史分析任务。', "
            "'Admin User', 'active', now()::text, now()::text) "
            "ON CONFLICT (id) DO NOTHING"
        ))


def get_db():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
