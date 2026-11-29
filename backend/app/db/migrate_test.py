"""Apply real migrations to the dedicated test database without resetting it."""
from sqlalchemy.engine import make_url
from alembic import command
from alembic.config import Config
from app.config import settings

if __name__=='__main__':
    if make_url(settings.test_database_url).database!='tracefood_test':
        raise SystemExit('Refusing non-test database')
    settings.migration_database_url=settings.test_database_url
    command.upgrade(Config('alembic.ini'),'head')
    print('tracefood_test migrated to head without reset')
