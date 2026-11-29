"""Project-scoped role/bootstrap CLI. Never resets or deletes a database."""
import argparse
import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url
from app.config import settings


def run(phase, database):
    if database not in ('tracefood', 'tracefood_test', 'tracefood_demo', 'tracefood_seed_a', 'tracefood_seed_b', 'tracefood_refined', 'tracefood_refined_a', 'tracefood_refined_b', 'tracefood_commercial', 'tracefood_commercial_a', 'tracefood_commercial_b'):
        raise ValueError('Only dedicated TraceFood databases are allowed')
    url = make_url(settings.bootstrap_database_url)
    if url.database != 'tracefood':
        raise ValueError('Bootstrap must target the dedicated tracefood database')
    conninfo = url.set(drivername='postgresql').render_as_string(hide_password=False)
    with psycopg.connect(conninfo, autocommit=True) as c:
        if phase == 'roles':
            for role, password in [('tracefood_migrator', settings.tracefood_migrator_password),
                                   ('tracefood_app', settings.tracefood_app_password),
                                   ('tracefood_nlp', settings.tracefood_nlp_password)]:
                if not password:
                    raise ValueError('Configure local role passwords first')
                if not c.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', (role,)).fetchone():
                    c.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD {}').format(sql.Identifier(role), sql.Literal(password)))
            if database != 'tracefood' and not c.execute('SELECT 1 FROM pg_database WHERE datname=%s', (database,)).fetchone():
                c.execute(sql.SQL('CREATE DATABASE {} OWNER tracefood_migrator').format(sql.Identifier(database)))
        c.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(database)))
        c.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO tracefood_migrator,tracefood_app,tracefood_nlp').format(sql.Identifier(database)))
        c.execute(sql.SQL('GRANT CREATE ON DATABASE {} TO tracefood_migrator').format(sql.Identifier(database)))
    target = url.set(database=database, drivername='postgresql').render_as_string(hide_password=False)
    with psycopg.connect(target, autocommit=True) as c:
        c.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
        c.execute('GRANT USAGE,CREATE ON SCHEMA public TO tracefood_migrator')
        if phase == 'grants':
            c.execute('GRANT USAGE ON SCHEMA public TO tracefood_app')
            c.execute('GRANT SELECT ON ALL TABLES IN SCHEMA public TO tracefood_app')
            c.execute('GRANT INSERT ON participants,products,batches,transfers,production_events,production_inputs,price_observations TO tracefood_app')
            c.execute('GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO tracefood_app')
            c.execute('GRANT UPDATE(id) ON batches TO tracefood_app')
            c.execute('GRANT UPDATE(id) ON recipes TO tracefood_app')
            c.execute('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC')
            c.execute('GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO tracefood_app')
            c.execute('ALTER DEFAULT PRIVILEGES FOR ROLE tracefood_migrator IN SCHEMA public REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC')
            c.execute('GRANT USAGE ON SCHEMA nlp TO tracefood_nlp')
            c.execute('GRANT SELECT ON ALL TABLES IN SCHEMA nlp TO tracefood_nlp')
            c.execute("ALTER ROLE tracefood_nlp SET default_transaction_read_only = on")
            c.execute("ALTER ROLE tracefood_nlp SET statement_timeout = '3s'")
            c.execute("ALTER ROLE tracefood_nlp SET search_path = nlp, pg_catalog")
    print(f'{database}: {phase} completed (no data deleted)')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--phase', choices=['roles', 'grants'], required=True)
    p.add_argument('--database', default='tracefood')
    args = p.parse_args()
    run(args.phase, args.database)
