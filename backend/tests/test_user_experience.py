"""Synthetic regression coverage for local onboarding, attachments and group scope."""

import io
import json
import os
import sqlite3
import zipfile
from email.message import EmailMessage

import pytest
from dotenv import dotenv_values

from app.db import connect
from app.extraction import extract_items, reset_model_client, set_model_client
from app.extraction.errors import ExtractionValidationError
from app.extraction.normalize import normalize_source
from app.extraction.prompt import build_prompt
from app.mail import attachments
from app.mail.reader import parse_message
from app.source_groups import group_allowed, list_groups, register_group, save_groups
from app.store import pending_count, pending_sources, upsert_source, upsert_source_message


def _register(client):
    return client.post('/api/account/register', json={'display_name': '试用用户', 'password': 'synthetic-password'})


def _mail(data, filename, mime='application/octet-stream', disposition='attachment'):
    message = EmailMessage()
    message.set_content('合成邮件正文')
    major, minor = mime.split('/')
    message.add_attachment(data, maintype=major, subtype=minor, filename=filename, disposition=disposition)
    return parse_message(message.as_bytes(), 1, 1, None)


def _xlsx_bytes(overrides=None):
    files = {
        "xl/workbook.xml": '''<?xml version="1.0" encoding="UTF-8"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
 <sheets><sheet name="通知" sheetId="1" r:id="rId1"/></sheets>
</workbook>''',
        "xl/_rels/workbook.xml.rels": '''<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>''',
        "xl/sharedStrings.xml": '''<?xml version="1.0" encoding="UTF-8"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>合成表头</t></si><si><t>合成内容</t></si></sst>''',
        "xl/worksheets/sheet1.xml": '''<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
 <row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>合成通知</t></is></c></row>
 <row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"><v>2026-12-31</v></c></row>
</sheetData></worksheet>''',
    }
    if overrides:
        files.update(overrides)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as book:
        for name, content in files.items():
            book.writestr(name, content)
    return output.getvalue()


def test_xlsx_invalid_shared_string_indexes_are_not_used():
    sheet = '''<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
 <row r="1"><c r="A1" t="s"><v>-1</v></c><c r="B1" t="s"><v>99</v></c><c r="C1" t="inlineStr"><is><t>合成正常文本</t></is></c></row>
</sheetData></worksheet>'''
    parsed = _mail(_xlsx_bytes({"xl/worksheets/sheet1.xml": sheet}), "索引.xlsx")
    supplement = attachments.attachment_body(parsed.attachments)
    assert "A1=" not in supplement and "B1=" not in supplement
    assert "C1=合成正常文本" in supplement
    assert "合成内容" not in supplement


def test_xlsx_formula_cache_and_date_serial_are_output_as_values():
    sheet = '''<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
 <row r="1"><c r="C1"><f>1+1</f><v>2</v></c><c r="D1"><v>46000</v></c></row>
</sheetData></worksheet>'''
    parsed = _mail(_xlsx_bytes({"xl/worksheets/sheet1.xml": sheet}), "日期.xlsx")
    supplement = attachments.attachment_body(parsed.attachments)
    assert "C1=2" in supplement
    assert "D1=46000" in supplement


def test_xlsx_limits_fail_closed(monkeypatch):
    monkeypatch.setattr(attachments, "MAX_XLSX_EXPANDED_BYTES", 1)
    assert _mail(_xlsx_bytes(), "展开.xlsx").attachments[0]["status"] == "parse_failed"
    monkeypatch.setattr(attachments, "MAX_XLSX_EXPANDED_BYTES", 30_000_000)
    monkeypatch.setattr(attachments, "MAX_XLSX_ROWS", 1)
    assert _mail(_xlsx_bytes(), "行数.xlsx").attachments[0]["status"] == "parse_failed"
    monkeypatch.setattr(attachments, "MAX_XLSX_ROWS", 10_000)
    monkeypatch.setattr(attachments, "MAX_XLSX_CELLS", 1)
    assert _mail(_xlsx_bytes(), "单元格.xlsx").attachments[0]["status"] == "parse_failed"


def test_xlsx_doctype_and_entity_are_rejected():
    workbook = '''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE workbook [<!ENTITY xxe "合成">]>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
 <sheets><sheet name="通知" sheetId="1" r:id="rId1"/></sheets>
</workbook>'''
    assert _mail(_xlsx_bytes({"xl/workbook.xml": workbook}), "DOCTYPE.xlsx").attachments[0]["status"] == "parse_failed"
    shared = '''<?xml version="1.0" encoding="UTF-8"?>
<!ENTITY xxe "合成">
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>合成</t></si></sst>'''
    assert _mail(_xlsx_bytes({"xl/sharedStrings.xml": shared}), "ENTITY.xlsx").attachments[0]["status"] == "parse_failed"


def test_xlsx_attachment_reads_shared_inline_and_numeric_cells():
    parsed = _mail(_xlsx_bytes(), "成绩.xlsx(1)", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert parsed.attachments[0]["status"] == "parsed"
    supplement = attachments.attachment_body(parsed.attachments)
    assert "工作表 通知" in supplement
    assert "A1=合成表头" in supplement and "B1=合成通知" in supplement
    assert "A2=合成内容" in supplement and "B2=2026-12-31" in supplement


def _group(conn, folder='one@chatroom', body='合成讲座通知', source_type='wechat', account='synthetic'):
    return upsert_source_message(conn, source_type=source_type, account=account, folder=folder,
                                 external_id=body, channel_label=folder, subject='',
                                 sent_at='2026-12-17T10:00:00+08:00', received_at=None,
                                 body_text=body, links=[])


def test_single_owner_login_logout_and_api_gate(real_client):
    assert real_client.get('/api/account/status').json()['registered'] is False
    assert _register(real_client).status_code == 200
    assert real_client.get('/api/items').status_code == 200
    assert _register(real_client).status_code == 409
    assert real_client.post('/api/account/logout').status_code == 200
    assert real_client.get('/api/items').status_code == 401
    assert real_client.get('/api/account/config').status_code == 401
    assert real_client.post('/api/account/login', json={'password': 'wrong'}).status_code == 401
    assert real_client.post('/api/account/login', json={'password': 'synthetic-password'}).status_code == 200
    assert real_client.get('/api/items').status_code == 200
    profile = next(real_client.app.state.settings.db_path.parent.glob('.baymuse-owner-*.json')).read_text()
    assert 'synthetic-password' not in profile
    assert 'password_hash' in profile


def test_login_rate_limit(real_client):
    _register(real_client)
    real_client.post('/api/account/logout')
    for _ in range(8):
        assert real_client.post('/api/account/login', json={'password': 'wrong'}).status_code == 401
    assert real_client.post('/api/account/login', json={'password': 'wrong'}).status_code == 429


def test_registration_origin_and_password_boundaries(real_client):
    assert real_client.post('/api/account/register', json={'display_name': 'x', 'password': '12345678'},
                            headers={'Origin': 'https://external.invalid'}).status_code == 403
    assert real_client.post('/api/account/register', json={'display_name': 'x', 'password': 'short'}).status_code == 422


def test_fixture_does_not_create_owner(client):
    assert _register(client).status_code == 409


def test_configuration_write_only_literal_secrets_and_live_reload(real_client, tmp_path, monkeypatch):
    from app.local_account import CONFIG_KEYS

    for key in CONFIG_KEYS:
        monkeypatch.setenv(key, os.getenv(key, ''))
    target = tmp_path / 'local.env'
    monkeypatch.setenv('CAMPUS_RADAR_LOCAL_ENV', str(target))
    _register(real_client)
    payload = {'MAIL_ADDRESS': 'demo@example.invalid', 'MAIL_PASSWORD': 'test-${HOME}-value',
               'MAIL_IMAP_PORT': '993', 'MAIL_LOOKBACK_DAYS': '90', 'MAIL_MAX_MESSAGES': '500', 'CAMPUS_RADAR_LLM_API_KEY': 'synthetic-key', 'CAMPUS_RADAR_ASSISTANT': 'on'}
    assert real_client.put('/api/account/config', json=payload).status_code == 200
    values = real_client.get('/api/account/config').json()
    assert 'MAIL_PASSWORD' not in values['values']
    assert 'synthetic-key' not in json.dumps(values)
    assert values['secrets_configured']['MAIL_PASSWORD'] is True
    assert dotenv_values(target, interpolate=False)['MAIL_PASSWORD'] == payload['MAIL_PASSWORD']
    assert real_client.app.state.settings.mail_address == payload['MAIL_ADDRESS']
    assert real_client.app.state.settings.mode == 'real'
    assert real_client.app.state.settings.assistant_enabled is True
    assert real_client.app.state.settings.lookback_days == 90
    assert real_client.app.state.settings.max_messages == 500
    assert real_client.put('/api/account/config', json={'MAIL_PASSWORD': ''}).status_code == 200
    assert os.environ['MAIL_PASSWORD'] == payload['MAIL_PASSWORD']
    before = target.read_bytes()
    assert real_client.put('/api/account/config', json={'MAIL_IMAP_PORT': '0'}).status_code == 422
    assert real_client.put('/api/account/config', json={'UNKNOWN': 'x'}).status_code == 422
    assert real_client.put('/api/account/config', json={'CAMPUS_RADAR_LLM_BASE_URL': 'http://public.invalid'}).status_code == 422
    assert target.read_bytes() == before


def test_config_write_failure_rolls_back_environment(real_client, monkeypatch, tmp_path):
    import app.local_account as account

    _register(real_client)
    monkeypatch.setenv('MAIL_ADDRESS', 'before@example.invalid')
    monkeypatch.setenv('CAMPUS_RADAR_LOCAL_ENV', str(tmp_path / 'local.env'))
    monkeypatch.setattr(account, '_atomic_write', lambda *args: (_ for _ in ()).throw(OSError('synthetic')))
    assert real_client.put('/api/account/config', json={'MAIL_ADDRESS': 'after@example.invalid'}).status_code == 422
    assert os.environ['MAIL_ADDRESS'] == 'before@example.invalid'


def test_inline_text_attachment_is_labeled_once_and_links_traceable():
    message = _mail('附件通知：校园讲座 A101 https://example.invalid/notice'.encode(), '通知.txt', 'text/plain', 'inline')
    assert message.body_text.count('附件通知') == 1
    assert '【附件 通知.txt · 全文】' in message.body_text
    assert message.attachments[0]['status'] == 'parsed'
    assert 'https://example.invalid/notice' in message.links


def test_docx_paragraph_evidence():
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as document:
        document.writestr('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>合成讲座报名</w:t></w:r></w:p></w:body></w:document>')
    message = _mail(data.getvalue(), '通知.docx')
    assert message.attachments[0]['status'] == 'parsed'
    assert '第 1 段' in message.body_text
    assert '合成讲座报名' in message.body_text


def test_attachment_errors_are_visible_and_body_survives(monkeypatch):
    assert _mail(b'unsupported', 'archive.zip').attachments[0]['status'] == 'unsupported'
    assert _mail(b'invalid', 'notice.pdf').attachments[0]['status'] == 'parse_failed'
    monkeypatch.setattr(attachments, 'MAX_ATTACHMENT_BYTES', 5)
    message = _mail(b'too large', 'notice.txt')
    assert message.attachments[0]['status'] == 'too_large'
    assert '合成邮件正文' in message.body_text


def test_image_ocr_label_and_failure(monkeypatch):
    monkeypatch.setattr(attachments, '_ocr_image', lambda data: '海报合成讲座')
    message = _mail(b'synthetic-image', 'poster.png', 'image/png')
    assert '本机识别，需人工核对' in message.body_text
    assert message.attachments[0]['segments'][0]['method'] == 'ocr'
    monkeypatch.setattr(attachments, '_ocr_image', lambda *args: '')
    assert _mail(b'synthetic-image', 'poster.png').attachments[0]['status'] == 'no_readable_text'


@pytest.mark.parametrize('name,mime', [
    ('poster.jpg(1)', 'application/octet-stream'),
    ('poster.bin', 'image/jpeg'),
])
def test_image_attachment_uses_duplicate_suffix_or_declared_mime(monkeypatch, name, mime):
    monkeypatch.setattr(attachments, '_ocr_image', lambda data: '合成图片通知')
    message = _mail(b'synthetic-image', name, mime)
    assert message.attachments[0]['status'] == 'parsed'
    assert '本机识别，需人工核对' in message.body_text
    assert '合成图片通知' in message.body_text


def test_large_mail_image_is_resized_before_local_ocr(monkeypatch):
    from PIL import Image
    import app.wecom_local as local_ocr

    output = io.BytesIO()
    with Image.new('RGB', (4800, 2400), 'white') as image:
        image.save(output, format='JPEG')
    temporary_paths = []

    def recognize(paths):
        path = next(iter(paths.values()))
        temporary_paths.append(path)
        with Image.open(path) as image:
            assert image.format == 'PNG'
            assert max(image.size) <= attachments.MAX_OCR_IMAGE_EDGE
            assert image.width == image.height * 2
        return {'attachment': {'status': 'ok', 'text': '合成大图通知'}}

    monkeypatch.setattr(local_ocr, 'recognize_path_map', recognize)
    assert attachments._ocr_image(output.getvalue()) == '合成大图通知'
    from pathlib import Path
    assert all(not Path(path).exists() for path in temporary_paths)


def test_mail_image_pixel_limit_rejects_before_ocr(monkeypatch):
    from PIL import Image
    import app.wecom_local as local_ocr

    output = io.BytesIO()
    with Image.new('RGB', (10, 10), 'white') as image:
        image.save(output, format='PNG')
    monkeypatch.setattr(attachments, 'MAX_OCR_INPUT_PIXELS', 99)
    monkeypatch.setattr(local_ocr, 'recognize_path_map', lambda paths: pytest.fail('Pixel limit must skip OCR'))
    message = _mail(output.getvalue(), 'oversized.png', 'image/png')
    assert message.attachments[0]['status'] == 'parse_failed'
    assert message.attachments[0]['segments'] == []
    assert '合成邮件正文' in message.body_text


def test_partial_pdf_records_unreadable_page(monkeypatch):
    monkeypatch.setattr(attachments, '_pdf_segments', lambda data: [
        {'location': '第 1 页', 'text': '合成附件通知', 'method': 'text'},
        {'location': '第 2 页', 'text': '', 'method': 'ocr'},
    ])
    message = _mail(b'synthetic-pdf', 'notice.pdf', 'application/pdf')
    assert message.attachments[0]['status'] == 'parsed_partial'
    assert message.attachments[0]['unreadable_locations'] == ['第 2 页']


def test_attachment_metadata_saved_with_source_and_exposed(real_client):
    message = _mail('合成附件正文'.encode(), 'notice.txt', 'text/plain')
    conn = connect(real_client.app.state.settings.db_path)
    row = upsert_source(conn, account='synthetic', folder='INBOX', uidvalidity=1, uid=1,
                        subject='合成附件', sent_at=None, received_at=None,
                        body_text=message.body_text, links=[], attachments=message.attachments)
    response = real_client.get('/api/sources/' + row['source_id']).json()
    assert response['attachments'][0]['status'] == 'parsed'
    assert '合成附件正文' in response['body_text']
    conn.close()


def test_failed_attachment_write_rolls_back_source(db_conn):
    args = dict(account='synthetic', folder='INBOX', uidvalidity=1, uid=1, subject='合成附件',
                sent_at=None, received_at=None, links=[])
    row = upsert_source(db_conn, **args, body_text='old body', attachments=[])
    duplicate = {'id': 'same', 'name': 'synthetic.txt', 'segments': []}
    with pytest.raises(sqlite3.IntegrityError):
        upsert_source(db_conn, **args, body_text='new body', attachments=[duplicate, duplicate])
    db_conn.commit()
    assert db_conn.execute('SELECT body_text FROM sources WHERE source_id=?', (row['source_id'],)).fetchone()[0] == 'old body'
    assert db_conn.execute('SELECT COUNT(*) FROM mail_attachments').fetchone()[0] == 0


def test_mail_attachment_budget_counts_labels_separators_and_keeps_whole_files(monkeypatch):
    message = EmailMessage()
    message.set_content('保留邮件正文')
    for name, text in [('first.txt', b'A' * 30), ('large.txt', b'B' * 70), ('small.txt', b'C' * 5)]:
        message.add_attachment(text, maintype='text', subtype='plain', filename=name)
    monkeypatch.setattr(attachments, 'MAX_MAIL_ATTACHMENT_CHARS', 100)
    parsed = parse_message(message.as_bytes(), 1, 1, None)
    assert [file['status'] for file in parsed.attachments] == ['parsed', 'mail_text_limit', 'parsed']
    supplement = attachments.attachment_body(parsed.attachments)
    assert len(supplement) <= 100
    assert 'A' * 30 in parsed.body_text and 'C' * 5 in parsed.body_text
    assert 'B' * 70 not in parsed.body_text
    assert parsed.body_text.startswith('保留邮件正文')
    assert parsed.attachments[1]['segments'] == []


def test_exhausted_mail_attachment_budget_skips_later_ocr(monkeypatch):
    first = _mail(b'A' * 10, 'first.txt', 'text/plain').attachments[0]
    budget = len(attachments.attachment_body([first]))
    monkeypatch.setattr(attachments, 'MAX_MAIL_ATTACHMENT_CHARS', budget)
    monkeypatch.setattr(attachments, '_ocr_image', lambda *_args: pytest.fail('No remaining OCR budget'))
    message = EmailMessage()
    message.set_content('正文')
    message.add_attachment(b'A' * 10, maintype='text', subtype='plain', filename='first.txt')
    message.add_attachment(b'image', maintype='image', subtype='png', filename='poster.png')
    parsed = parse_message(message.as_bytes(), 1, 1, None)
    assert [file['status'] for file in parsed.attachments] == ['parsed', 'mail_text_limit']
    assert len(attachments.attachment_body(parsed.attachments)) == budget


def test_mail_attachment_budget_metadata_survives_storage(real_client, monkeypatch):
    monkeypatch.setattr(attachments, 'MAX_MAIL_ATTACHMENT_CHARS', 5)
    message = _mail(b'notification text', 'notice.txt', 'text/plain')
    conn = connect(real_client.app.state.settings.db_path)
    stored = upsert_source(conn, account='synthetic@example.invalid', folder='INBOX', uidvalidity=1, uid=1,
                           subject='预算回归', sent_at=None, received_at=None,
                           body_text=message.body_text, links=[], attachments=message.attachments)
    response = real_client.get('/api/sources/' + stored['source_id']).json()
    assert response['attachments'][0]['status'] == 'mail_text_limit'
    assert response['attachments'][0]['segments'] == []
    assert 'notification text' not in response['body_text']
    conn.close()


def test_group_selection_applies_to_pending_and_new_groups(db_conn):
    _group(db_conn)
    _group(db_conn, 'two@chatroom')
    groups = list_groups(db_conn)
    assert len(groups) == 2 and all(row['selected'] for row in groups)
    keep = groups[0]['id']
    save_groups(db_conn, [keep])
    assert pending_count(db_conn) == 1
    assert len(pending_sources(db_conn)) == 1
    assert pending_sources(db_conn)[0]['folder'] == groups[0]['label']
    register_group(db_conn, 'wechat', 'synthetic', 'new@chatroom', '新群')
    assert group_allowed(db_conn, 'wechat', 'synthetic', 'new@chatroom') is False
    with pytest.raises(ValueError):
        save_groups(db_conn, ['unknown'])
    assert pending_count(db_conn) == 1
    save_groups(db_conn, [])
    assert pending_count(db_conn) == 0


def test_group_accounts_do_not_share_scope(db_conn):
    _group(db_conn)
    save_groups(db_conn, [])
    _group(db_conn, account='second')
    assert group_allowed(db_conn, 'wechat', 'second', 'one@chatroom') is True
    assert pending_count(db_conn) == 1


def test_placeholder_skips_model_but_substantive_text_calls_it():
    calls = []
    set_model_client(lambda prompt: calls.append(prompt) or {'items': []})
    try:
        source = {'source_id': 'synthetic', 'source_type': 'wechat', 'body_text': '[微信图片消息]'}
        assert extract_items(source)['items'] == []
        assert calls == []
        source['body_text'] = '明天下午三点在A101举行数学讲座'
        assert extract_items(source)['items'] == []
        assert len(calls) == 1
        assert 'not an announcement' in calls[0]
    finally:
        reset_model_client()


def test_group_context_is_metadata_and_not_evidence():
    from app.extraction.validation import validate_payload

    source = normalize_source({'source_id': 'synthetic', 'source_type': 'wechat',
                               'body_text': '请查看通知', 'channel_label': '校园讲座群', 'coverage_note': '本机 OCR 识别'})
    assert '校园讲座群' in build_prompt(source)
    item = {'kind': 'general_notice', 'relevance': 'informational', 'title': '通知',
            'summary': '', 'category': '', 'start_at': None, 'end_at': None, 'due_at': None,
            'venue': None, 'eligibility_text': None, 'action_url': None, 'review_status': 'ready',
            'review_reasons': [], 'evidence': [{'source_id': 'synthetic', 'field': 'title', 'quote': '请查看通知'}], 'change_info': None}
    result = validate_payload({'items': [item]}, source)
    assert result['items'][0]['review_status'] == 'needs_review'
    item['evidence'][0]['quote'] = '校园讲座群'
    with pytest.raises(ExtractionValidationError):
        validate_payload({'items': [item]}, source)
