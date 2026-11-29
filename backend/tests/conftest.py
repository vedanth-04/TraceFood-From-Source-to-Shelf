from uuid import uuid4
import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from app.config import settings
from app.db.fixture import load


@pytest.fixture(scope='session')
def db():
    if make_url(settings.test_database_url).database!='tracefood_test':
        raise RuntimeError('Tests require the dedicated tracefood_test database')
    engine=create_engine(settings.test_database_url,hide_parameters=True)
    yield engine
    engine.dispose()


@pytest.fixture
def c(db):
    with db.connect() as c:
        tx=c.begin()
        yield c
        tx.rollback()


@pytest.fixture
def data(c):
    return load(c,uuid4().hex)
