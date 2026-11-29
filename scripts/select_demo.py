"""Select the validated M2 demo in ignored settings, preserving M1/test/bootstrap."""
import sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'backend'))
from app.seed import engine,audit,realism_audit,OUT,TARGET
from sqlalchemy.engine import make_url
with engine(TARGET).begin() as c:
    import json
    metadata=json.loads((OUT/TARGET/'generation.json').read_text(encoding='utf-8'))
    result=audit(c)
    realism_audit(c,metadata)
    if result['counts']['batches']<5000:
        raise SystemExit('Refusing incomplete M2 target')
path=root/'.env'
lines=[]
for line in path.read_text().splitlines():
    key,sep,value=line.partition('=')
    if key in {'DATABASE_URL','MIGRATION_DATABASE_URL','NLP_DATABASE_URL'}:
        value=make_url(value).set(database=TARGET).render_as_string(hide_password=False)
    lines.append(key+sep+value)
path.write_text('\n'.join(lines)+'\n')
print('Selected validated tracefood_commercial; bootstrap/test settings preserved. Restart API to reload.')
