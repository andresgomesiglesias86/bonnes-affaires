import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="veille-test-")
os.environ["DATA_DIR"] = _tmp
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["APP_PASSWORD"] = ""
os.environ["AMAZON_CREDENTIAL_ID"] = ""
os.environ["TELEGRAM_BOT_TOKEN"] = ""

import pytest  # noqa: E402
from sqlmodel import Session, SQLModel  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    from app.db import engine, init_db
    from scrapers import http

    SQLModel.metadata.drop_all(engine)
    init_db()
    http.DELAY_RANGE = (0, 0)  # pas d'attente dans les tests
    yield


@pytest.fixture
def db():
    from app.db import engine

    with Session(engine) as s:
        yield s
