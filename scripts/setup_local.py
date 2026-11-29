"""Create local credentials once, without printing them or overwriting existing settings."""
from pathlib import Path
from secrets import token_hex

root = Path(__file__).resolve().parents[1]
path = root / '.env'
if path.exists():
    raise SystemExit('Refusing to overwrite existing .env')
admin, migrator, app, nlp = [token_hex(24) for _ in range(4)]
def url(role, password, db='tracefood'):
    return f'postgresql+psycopg://{role}:{password}@127.0.0.1:5432/{db}'
path.write_text('\n'.join([
    f'POSTGRES_PASSWORD={admin}', 'POSTGRES_PORT=5432',
    f'BOOTSTRAP_DATABASE_URL={url("tracefood_admin", admin)}',
    f'MIGRATION_DATABASE_URL={url("tracefood_migrator", migrator)}',
    f'DATABASE_URL={url("tracefood_app", app)}',
    f'NLP_DATABASE_URL={url("tracefood_nlp", nlp)}',
    f'TEST_DATABASE_URL={url("tracefood_migrator", migrator, "tracefood_test")}',
    f'TRACEFOOD_MIGRATOR_PASSWORD={migrator}', f'TRACEFOOD_APP_PASSWORD={app}',
    f'TRACEFOOD_NLP_PASSWORD={nlp}', 'LLM_BASE_URL=', 'LLM_MODEL=', 'LLM_API_KEY=',
    f'ASSISTANT_SIGNING_SECRET={token_hex(32)}', ''
]), encoding='utf-8')
print('Created ignored local .env; no credentials printed.')
