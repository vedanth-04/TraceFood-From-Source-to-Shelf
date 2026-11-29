"""Isolated browser test runner. Appends fixtures ONLY to tracefood_test."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from app.config import settings
from app.db.fixture import load

if make_url(settings.test_database_url).database != 'tracefood_test':
    raise RuntimeError('Browser tests require tracefood_test')

seed_engine = create_engine(settings.test_database_url, hide_parameters=True)
with seed_engine.begin() as c:
    context = load(c, 'Browser-' + uuid4().hex[:10], datetime.now(timezone.utc) - timedelta(days=2))
seed_engine.dispose()
# Exercise the same least-privilege writer as the production API, in the test DB.
settings.database_url = make_url(settings.database_url).set(database='tracefood_test').render_as_string(hide_password=False)
settings.nlp_database_url = make_url(settings.nlp_database_url).set(database='tracefood_test').render_as_string(hide_password=False)
settings.llm_base_url=''
settings.llm_model=''
from app.main import app

@app.get('/api/test-context', include_in_schema=False)
def test_context():
    from app.main import encode
    return encode(context)
