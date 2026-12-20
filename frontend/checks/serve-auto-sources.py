"""Serve the built UI and real API with an isolated, synthetic client adapter."""

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--backend', required=True, type=Path)
parser.add_argument('--state', required=True, type=Path)
parser.add_argument('--dist', required=True, type=Path)
parser.add_argument('--port', required=True, type=int)
parser.add_argument('--unavailable', action='store_true')
args = parser.parse_args()
state = args.state.resolve()
database = state / 'synthetic.db'
marker = state / 'synthetic-auto-http.marker'
if not state.is_dir() or not (args.dist / 'index.html').is_file():
    parser.error('Use a dedicated temporary directory and build the frontend first')
if database.exists() and not marker.is_file():
    parser.error('Refusing an existing database without the synthetic harness marker')
marker.write_text('Synthetic HTTP harness only\n', encoding='utf-8')
sys.path.insert(0, str(args.backend.resolve()))

# Imports must never load the selected checkout's local credential file.
with patch('dotenv.load_dotenv', return_value=False):
    from app.config import Settings
    from app.main import create_app

from app.auto_sources import AutoSourceError, set_auto_reader
from app.db import SHANGHAI
from app.extraction_adapter import set_extractor
from fastapi.staticfiles import StaticFiles
import uvicorn


def reader(source_type, config, settings, *, allowed_folders=None):
    folders = ['notice@chatroom', 'other@chatroom'] if source_type == 'wechat' else ['R:notice', 'R:other']
    selected = folders if allowed_folders is None else [folder for folder in folders if folder in allowed_folders]
    with (state / 'reader.jsonl').open('a', encoding='utf-8') as audit:
        audit.write(json.dumps({'source_type': source_type, 'allowed': allowed_folders, 'delivered': selected}) + '\n')
    deadline = time.monotonic() + 30
    mode = (state / 'reader-mode').read_text(encoding='utf-8').strip()
    while mode == 'blocked':
        if time.monotonic() >= deadline:
            raise AutoSourceError('CLIENT_NOT_RUNNING', 'Synthetic reader gate timed out')
        time.sleep(0.05)
        mode = (state / 'reader-mode').read_text(encoding='utf-8').strip()
    if mode == 'offline':
        raise AutoSourceError('CLIENT_NOT_RUNNING', 'Synthetic client unavailable')
    rows = [{
        'folder': folder, 'external_id': 'synthetic-stable-1',
        'channel_label': '合成通知群' if index == 0 else '合成旁听群',
        'subject': '', 'sent_at': datetime.now(SHANGHAI).isoformat(), 'received_at': None,
        'body_text': '合成自动读取通知，仅用于隔离 HTTP 联调。',
        'links': [], 'coverage_note': 'synthetic HTTP adapter',
    } for index, folder in enumerate(selected)]
    return rows, {'messages_seen': len(rows)}, dict(zip(folders, ['合成通知群', '合成旁听群']))


settings = Settings(
    mode='real', db_path=database, imap_host='', imap_port=993,
    mail_address=None, mail_password=None, mail_folder='INBOX',
    lookback_days=1, max_messages=1, api_host='127.0.0.1', api_port=args.port,
    dispatch_seconds=0, sync_seconds=0,
)
if not args.unavailable:
    set_auto_reader(reader)
set_extractor(lambda mail: {'is_activity': False, 'events': []})
app = create_app(settings)
app.mount('/', StaticFiles(directory=args.dist.resolve(), html=True), name='synthetic-ui')
uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning', access_log=False)
