from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from . import config

config.DATA_DIR.mkdir(parents=True, exist_ok=True)
engine = create_engine(config.DATABASE_URL, connect_args={"check_same_thread": False})


@event.listens_for(engine, "connect")
def _pragmas(dbapi_conn, _):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA journal_mode=WAL")
    cur.close()


def init_db() -> None:
    from . import models  # noqa: F401
    from .seed import seed

    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        seed(s)


def get_session():
    with Session(engine) as s:
        yield s
