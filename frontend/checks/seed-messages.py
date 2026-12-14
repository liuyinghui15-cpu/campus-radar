"""Create a new dedicated synthetic DB for A's HTTP checks; never reuse a DB."""
import argparse
import os
import sys
from pathlib import Path

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--backend',required=True,type=Path)
parser.add_argument('--db',required=True,type=Path)
args=parser.parse_args()
backend=args.backend.resolve();db=args.db.resolve()
if not (backend/'app'/'db.py').is_file():parser.error('--backend must point to this project backend/')
if db.exists():parser.error('The requested DB already exists; choose a new dedicated synthetic path')
os.environ['CAMPUS_RADAR_MODE']='fixture'
os.environ['CAMPUS_RADAR_DB']=str(db)
os.environ['CAMPUS_RADAR_DISPATCH_SECONDS']='0'
os.environ['CAMPUS_RADAR_SYNC_SECONDS']='0'
sys.path.insert(0,str(backend))
from app.db import connect,init_db
from app.fixtures import seed
from app.reminders import add_notification,create_reminder
from app.personal_time import create_schedule

conn=connect(db)
try:
    init_db(conn,'fixture');seed(conn)
    item_id='item_legacy_fixture-event-001'
    add_notification(conn,kind='system',title='[合成联调] 待核查通知',body='仅用于前端通知联调，不代表校园真实消息。',item_id=item_id)
    add_notification(conn,kind='system',title='[合成联调] 无关联通知',body='没有关联事项，不应猜测跳转目标。')
    create_reminder(conn,{'item_id':item_id,'item_revision':1,'channel':'in_app','due_at':'2099-01-01T10:00:00+08:00'})
    create_reminder(conn,{'item_id':item_id,'item_revision':1,'channel':'email','due_at':'2099-01-01T10:00:00+08:00'})
    create_schedule(conn,{'entry_type':'accepted_item','title':'[合成联调] 已保存安排','item_id':item_id,'item_revision':1,'start_at':'2026-12-02T19:00:00+08:00','end_at':'2026-12-02T20:30:00+08:00','reminders':[]})
finally:conn.close()
print(f'Created dedicated fixture DB: {db}')
print('No dispatch, synchronization, mailbox/model or sending was invoked. Keep both background switches at 0 when starting the test server.')
