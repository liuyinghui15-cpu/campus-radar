import argparse,os,sys
from pathlib import Path
p=argparse.ArgumentParser(description='Create a new dedicated synthetic database for reminder UI HTTP checks.')
p.add_argument('--backend',required=True,type=Path);p.add_argument('--db',required=True,type=Path)
a=p.parse_args();backend=a.backend.resolve();db=a.db.resolve()
if db.exists():p.error('Database already exists; select a fresh dedicated path')
if not (backend/'app'/'db.py').is_file():p.error('Invalid backend path')
os.environ.update(CAMPUS_RADAR_MODE='fixture',CAMPUS_RADAR_DB=str(db),CAMPUS_RADAR_DISPATCH_SECONDS='0',CAMPUS_RADAR_SYNC_SECONDS='0')
sys.path.insert(0,str(backend))
from app.db import connect,init_db
from app.fixtures import seed
from app.store import upsert_source
from app.item_store import save_items_for_source
from app.personal_time import create_schedule
c=connect(db)
try:
 init_db(c,'fixture');seed(c)
 source=upsert_source(c,account='fixture-reminder-ui',folder='synthetic',uidvalidity=1,uid=20,subject='[合成提醒联调] 项目提交',sent_at='2026-12-01T09:00:00+08:00',received_at='2026-12-01T09:01:00+08:00',body_text='本条为合成联调数据。项目材料须在2099年1月15日18:00前提交。',links=[])
 save_items_for_source(c,source['source_id'],[{'kind':'learning_task','relevance':'action_required','title':'[合成提醒联调] 项目提交','summary':'仅用于前端提醒联调，不对应真实任务。','category':'课程任务','start_at':None,'end_at':None,'due_at':'2099-01-15T18:00:00+08:00','venue':None,'eligibility_text':None,'action_url':None,'review_status':'ready','review_reasons':[],'evidence':[{'source_id':source['source_id'],'field':'due_at','quote':'2099年1月15日18:00前提交'}],'change_info':None}])
 create_schedule(c,{'entry_type':'accepted_item','item_id':'item_legacy_fixture-event-001','item_revision':1,'title':'[合成提醒联调] 活动安排','start_at':'2026-12-02T19:00:00+08:00','end_at':'2026-12-02T20:30:00+08:00','reminders':[]})
finally:c.close()
print('Created dedicated synthetic DB:',db)
print('No dispatch, mailbox, model or sending; keep both background loops at 0.')
