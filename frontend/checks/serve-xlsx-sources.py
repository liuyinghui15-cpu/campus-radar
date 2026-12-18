"""Exercise production MIME/XLSX parsing and source HTTP routes with generated mail."""

import argparse
import hashlib
import io
import json
import sys
import zipfile
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--backend', required=True, type=Path)
parser.add_argument('--state', required=True, type=Path)
parser.add_argument('--dist', required=True, type=Path)
parser.add_argument('--port', required=True, type=int)
args = parser.parse_args()
database = args.state.resolve() / 'synthetic-xlsx.db'
if database.exists() or not args.state.is_dir() or not (args.dist / 'index.html').is_file():
    parser.error('Use a fresh temporary state directory and build the frontend first')
sys.path.insert(0, str(args.backend.resolve()))
with patch('dotenv.load_dotenv', return_value=False):
    from app.config import FIXTURE_REFERENCE_NOW, Settings
    from app.main import create_app

from app.db import connect, init_db
from app.item_store import save_items_for_source
from app.mail.attachments import MAX_ATTACHMENT_BYTES, MAX_MAIL_ATTACHMENT_CHARS, MAX_TEXT_CHARS
from app.mail.reader import parse_message
from app.store import upsert_source
from fastapi.staticfiles import StaticFiles
import uvicorn

quote = '合成材料须在2099年1月15日18:00前提交'
unsafe_text = '<img src=x onerror="window.xlsxUnsafe=true">'
filename = '合成<课程>&材料.xlsx(1)'
namespace = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'


def workbook(*, empty=False, long_text=None, second_copy=False):
    first_text = '第二份同名附件' if second_copy else quote
    first_row = (
        '<c r="A1" t="s"><v>0</v></c><c r="B1"><v>46000</v></c>'
        '<c r="C1"><f>6*7</f><v>42</v></c><c r="D1"><f>999+999</f></c>'
        f'<c r="E1" t="inlineStr"><is><t>{escape(unsafe_text)}</t></is></c>'
    )
    if long_text is not None:
        first_row = f'<c r="A1" t="inlineStr"><is><t>{escape(long_text)}</t></is></c>'
    if empty:
        first_row = ''
    sheet = f'<worksheet xmlns="{namespace}"><sheetData><row r="1">{first_row}</row></sheetData></worksheet>'
    second_row = '' if empty else '<c r="A1" t="inlineStr"><is><t>合成报名说明</t></is></c>'
    files = {
        '[Content_Types].xml': '''<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
            <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
            <Default Extension="xml" ContentType="application/xml"/>
            <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
            <Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>
            <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
            <Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
        </Types>''',
        '_rels/.rels': '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
            <Relationship Id="workbook" Target="xl/workbook.xml"
                Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>
        </Relationships>''',
        'xl/workbook.xml': f'''<workbook xmlns="{namespace}"
            xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
            <sheets>
                <sheet name="截止&lt;&amp;表" sheetId="1" r:id="r1"/>
                <sheet name="报名说明" sheetId="2" r:id="r2"/>
            </sheets>
        </workbook>''',
        'xl/_rels/workbook.xml.rels': '''<Relationships
            xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
            <Relationship Id="r1" Target="worksheets/sheet1.xml"
                Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>
            <Relationship Id="r2" Target="worksheets/sheet2.xml"
                Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>
            <Relationship Id="sharedStrings" Target="sharedStrings.xml"
                Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings"/>
        </Relationships>''',
        'xl/sharedStrings.xml': f'''<sst xmlns="{namespace}">
            <si>
                <r><t>{escape(first_text[:4])}</t></r>
                <r><t>{escape(first_text[4:])}</t></r>
            </si>
        </sst>''',
        'xl/worksheets/sheet1.xml': sheet,
        'xl/worksheets/sheet2.xml': f'<worksheet xmlns="{namespace}"><sheetData><row r="1">{second_row}</row></sheetData></worksheet>',
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text.encode('utf-8'))
    return output.getvalue()


normal = workbook()
cases = [
    ('parsed', [(filename, normal), (filename, workbook(second_copy=True))]),
    ('parse_failed', [('损坏.xlsx', b'PK synthetic invalid archive')]),
    ('no_readable_text', [('空表.xlsx', workbook(empty=True))]),
    ('mail_text_limit', [('占用预算.txt', b'x' * (MAX_MAIL_ATTACHMENT_CHARS - 80)), ('预算外.xlsx', normal)]),
    ('text_limit', [('超长.xlsx', workbook(long_text='合' * (MAX_TEXT_CHARS + 1)))]),
    ('too_large', [('超大.xlsx', b'x' * (MAX_ATTACHMENT_BYTES + 1))]),
]
manifest = {'quote': quote, 'unsafe_text': unsafe_text, 'cases': []}
conn = connect(database)
try:
    init_db(conn, 'fixture')
    for index, (expected_status, files) in enumerate(cases, 1):
        mail = EmailMessage()
        mail['Subject'] = '[合成 XLSX 回归] ' + expected_status
        mail['Date'] = 'Tue, 01 Dec 2026 09:00:00 +0800'
        mail.set_content('本邮件和事项仅用于隔离展示回归。')
        for name, data in files:
            mime = 'text/plain' if name.endswith('.txt') else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            major, minor = mime.split('/')
            mail.add_attachment(data, maintype=major, subtype=minor, filename=name)
        parsed = parse_message(mail.as_bytes(), index, 1, None)
        assert parsed.attachments[-1]['status'] == expected_status
        source = upsert_source(
            conn, account='synthetic-xlsx@example.invalid', folder='synthetic-xlsx',
            uidvalidity=1, uid=index, subject=parsed.subject,
            sent_at=parsed.sent_at, received_at=parsed.received_at,
            body_text=parsed.body_text, links=parsed.links, attachments=parsed.attachments,
        )
        written, skipped = save_items_for_source(conn, source['source_id'], [{
            'kind': 'learning_task', 'relevance': 'action_required', 'title': parsed.subject,
            'summary': '合成事项，用于打开实际 MIME 解析后的来源。', 'category': '课程任务',
            'start_at': None, 'end_at': None, 'due_at': '2099-01-15T18:00:00+08:00',
            'venue': None, 'eligibility_text': None, 'action_url': None,
            'review_status': 'needs_review', 'review_reasons': ['合成联调，需核查原附件'],
            'evidence': [{'source_id': source['source_id'], 'field': 'due_at', 'quote': quote}],
            'change_info': None,
        }])
        assert (written, skipped) == (1, 0)
        item = conn.execute('SELECT item_id FROM item_sources WHERE source_id=?', (source['source_id'],)).fetchone()
        manifest['cases'].append({
            'status': expected_status, 'source_id': source['source_id'], 'item_id': item['item_id'],
            'body_sha256': hashlib.sha256(parsed.body_text.encode('utf-8')).hexdigest(),
            'attachments': sorted([{
                **{key: attachment[key] for key in ('id', 'name', 'mime', 'size', 'status')},
                'locations': [segment['location'] for segment in attachment['segments']],
            } for attachment in parsed.attachments], key=lambda attachment: attachment['id']),
        })
finally:
    conn.close()
(args.state / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
settings = Settings(
    mode='fixture', db_path=database, imap_host='', imap_port=993,
    mail_address=None, mail_password=None, mail_folder='INBOX', lookback_days=1, max_messages=1,
    api_host='127.0.0.1', api_port=args.port, demo_reference_at=FIXTURE_REFERENCE_NOW,
    dispatch_seconds=0, sync_seconds=0,
)
app = create_app(settings)
app.mount('/', StaticFiles(directory=args.dist.resolve(), html=True), name='synthetic-xlsx-ui')
uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning', access_log=False)
