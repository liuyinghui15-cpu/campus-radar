import argparse,os,sys
from pathlib import Path
p=argparse.ArgumentParser(description='Create a fresh synthetic-only schedule HTTP database; never reuse an existing DB.')
p.add_argument('--backend',required=True,type=Path);p.add_argument('--db',required=True,type=Path)
a=p.parse_args();backend=a.backend.resolve();db=a.db.resolve()
if db.exists():p.error('Database exists; choose a new dedicated synthetic path')
if not (backend/'app'/'db.py').is_file():p.error('Invalid backend directory')
os.environ.update(CAMPUS_RADAR_MODE='fixture',CAMPUS_RADAR_DB=str(db),CAMPUS_RADAR_DISPATCH_SECONDS='0',CAMPUS_RADAR_SYNC_SECONDS='0')
sys.path.insert(0,str(backend))
from app.db import connect,init_db
from app.fixtures import seed
from app.personal_time import create_schedule
from app.reminders import create_reminder
c=connect(db)
try:
 init_db(c,'fixture');seed(c)
 item='item_legacy_fixture-event-001'
 accepted=create_schedule(c,{'entry_type':'accepted_item','title':'[合成日程联调] 讲座','item_id':item,'item_revision':1,'start_at':'2026-12-02T19:00:00+08:00','end_at':'2026-12-02T20:30:00+08:00','reminders':[]})['entry']
 for channel in ['in_app','email']:
  create_reminder(c,{'item_id':item,'item_revision':1,'schedule_id':accepted['id'],'channel':channel,'due_at':'2099-01-01T18:00:00+08:00'})
 for kind,hour in [('personal',15),('course',16)]:
  create_schedule(c,{'entry_type':kind,'title':'[合成日程联调] '+kind,'start_at':f'2026-12-02T{hour}:00:00+08:00','end_at':f'2026-12-02T{hour}:30:00+08:00','reminders':[]})
finally:c.close()
print('Created dedicated fixture DB:',db)
print('No mailbox/model/sending or dispatch. Keep both background loops at 0.')
