"""Real TLS and scoped mobile API, confined to a mocked loopback interface."""
import base64
import hashlib
import ipaddress
import os
import socket
import ssl
import uuid
from types import SimpleNamespace

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from papermap import mobile_lan


@pytest.fixture
def lan(config, registry, pdfs, monkeypatch):
    for key in ('paper', 'refs_only'):
        pdf = pdfs[key]
        doc_id = registry.create_paper(title=key, status='done')
        registry.upsert_file(hashlib.sha256(pdf.read_bytes()).hexdigest(), str(pdf),
                             pdf.stat().st_size, pdf.stat().st_mtime, doc_id)
    monkeypatch.setattr(mobile_lan, '_networks', lambda: {'127.0.0.1': ipaddress.IPv4Network('127.0.0.0/8')})
    sharing = mobile_lan.MobileLan(config, registry)
    try:
        yield sharing
    finally:
        sharing.stop()


def trusted(pair):
    return ssl.create_default_context(cadata=pair['ca'])


def client(pair):
    return httpx.Client(base_url=pair['url'], verify=trusted(pair), trust_env=False, timeout=3,
                        headers={'Authorization': 'Bearer ' + pair['token']})


def test_lan_addresses_bind_only_private_active_interfaces(monkeypatch):
    def record(ip, netmask):
        return SimpleNamespace(address=ip, netmask=netmask, family=socket.AF_INET)
    monkeypatch.setattr(mobile_lan.psutil, 'net_if_addrs', lambda: {
        'up': [record('192.168.88.2', '255.255.255.0'), record('0.0.0.0', '0.0.0.0'),
               record('203.0.113.7', '255.255.255.0'), record('127.0.0.1', '255.0.0.0')],
        'down': [record('10.1.1.1', '255.0.0.0')]})
    monkeypatch.setattr(mobile_lan.psutil, 'net_if_stats', lambda: {
        'up': SimpleNamespace(isup=True), 'down': SimpleNamespace(isup=False)})
    assert mobile_lan.addresses() == ['192.168.88.2']
    assert mobile_lan._networks()['192.168.88.2'] == ipaddress.ip_network('192.168.88.0/24')


def test_the_library_crosses_the_tls_session_except_deleted_papers(lan, pdfs, registry):
    assert lan.status() == {'active': False}
    with pytest.raises(ValueError):
        lan.pairing()
    with pytest.raises(ValueError):
        lan.start('0.0.0.0')
    folder = registry.create_collection('Liver')
    sub = registry.create_collection('HCC', folder)
    registry.add_to_collection(sub, [2])
    pair = lan.start('127.0.0.1')
    assert pair == lan.pairing() and lan.status() == {'active': True, 'address': '127.0.0.1', 'papers': 2}
    port = int(pair['url'].rsplit(':', 1)[1])
    with socket.create_connection(('127.0.0.1', port), timeout=3) as tcp:
        with trusted(pair).wrap_socket(tcp, server_hostname='127.0.0.1') as tls:
            leaf = x509.load_der_x509_certificate(tls.getpeercert(binary_form=True))
            spki = leaf.public_key().public_bytes(serialization.Encoding.DER,
                                                   serialization.PublicFormat.SubjectPublicKeyInfo)
            assert base64.b64encode(hashlib.sha256(spki).digest()).decode() == pair['pin']
    with httpx.Client(trust_env=False, timeout=3) as unpaired, pytest.raises(httpx.ConnectError):
        unpaired.get(pair['url']+'/v1/papers')
    # An idle handshake must not block other phones or shutdown.
    with socket.create_connection(('127.0.0.1', port), timeout=3), client(pair) as web:
        assert web.get('/v1/papers', headers={'Authorization': 'Bearer incorrect'}).status_code == 401
        assert web.get('/v1/papers', headers={'Origin': 'https://elsewhere.test'}).status_code == 403
        assert web.get('/v1/papers', headers={'Host': 'elsewhere.test'}).status_code == 403
        listing = web.get('/v1/papers').json()
        assert listing['libraryId'] == pair['libraryId'] and listing['v'] == 1
        assert [p['id'] for p in listing['papers']] == [1, 2]  # the whole library; the phone picks
        # the desktop's folders come along so the phone can show the same grouping
        assert [p['collections'] for p in listing['papers']] == [[], [sub]]
        assert {(c['id'], c['name'], c['parent']) for c in listing['collections']} == {(folder, 'Liver', None),
                                                                                    (sub, 'HCC', folder)}
        assert listing['desktop']['version'] and 'updateAvailable' in listing['desktop']  # shown on the phone
        revision = listing['papers'][0]['revision']
        base = '/v1/papers/1/' + revision
        other = '/v1/papers/2/' + [p for p in listing['papers'] if p['id'] == 2][0]['revision']
        assert web.get(other).status_code == 200
        registry.execute("UPDATE papers SET status='ignored' WHERE id=2")  # deleted on the computer
        assert [p['id'] for p in web.get('/v1/papers').json()['papers']] == [1]
        for path in ('/settings', '/mcp', '/api/state', '/docs', '/v1/papers/', other, other + '/pdf',
                     other + '/companion'):
            assert web.get(path).status_code == 404
        assert web.get('/v1/papers/1/' + '0' * 64).status_code == 409
        paper = web.get(base).json()
        assert paper['revision'] == revision
        companion = web.get(base + '/companion').json()
        assert companion == {'id': 1, 'revision': revision, 'card': '', 'notes': '', 'noteCards': [],
                             'version': listing['papers'][0]['companionVersion'],
                             'translation': {'state': 'missing', 'paragraphs': []}}
        assert paper['companionVersion'] == companion['version']
        pdf = pdfs['paper'].read_bytes()
        assert web.get(base+'/pdf').content == pdf
        for header, start, end in [('bytes=0-31', 0, 31), ('bytes=32-', 32, len(pdf)-1),
                                   ('bytes=-8', len(pdf)-8, len(pdf)-1)]:
            chunk = web.get(base+'/pdf', headers={'Range': header})
            assert chunk.status_code == 206 and chunk.content == pdf[start:end+1]
            assert chunk.headers['Content-Range'] == f'bytes {start}-{end}/{len(pdf)}'
        for header in ('bytes=-0', 'bytes=99-22', 'bytes=0-3,5-6', f'bytes={len(pdf)}-'):
            resp = web.get(base+'/pdf', headers={'Range': header})
            assert resp.status_code == 416 and resp.headers['Content-Range'] == f'bytes */{len(pdf)}'
        segments = web.get(base+'/pages/1').json()['segments']
        note = {'id': str(uuid.uuid4()), 'page': 1, 'segmentId': segments[0]['id'], 'note': 'Phone'}
        changes = {'progress': {'baseVersion': paper['progress']['version'], 'page': 1, 'offset': 0}, 'notes': [note]}
        result = web.post(base+'/changes', json=changes)
        assert result.status_code == 200 and result.json()['acknowledgedNoteIds'] == [note['id']]
        assert web.get(base).json()['notes'][0]['quote'] == segments[0]['text']
        assert web.post(base+'/changes', json=changes).json() == result.json()
        assert web.post(base+'/changes', content=b'{}', headers={'Content-Type':'text/plain'}).status_code == 415
        assert web.post(base+'/changes', json=['invalid']).status_code == 400
        try:
            assert web.post(base+'/changes', json={'x':'a'*mobile_lan._MAX_BODY}).status_code == 413
        except httpx.RemoteProtocolError:
            # Windows resets the connection when the server refuses a body it did not read, so the
            # 413 can be lost; the oversized body is still refused
            assert os.name == 'nt'
        with pdfs['paper'].open('ab') as doc:
            doc.write(b'\n% revised\n')
        next_revision = hashlib.sha256(pdfs['paper'].read_bytes()).hexdigest()
        fresh = web.get('/v1/papers').json()['papers']  # the new version is offered by itself
        assert [p['id'] for p in fresh] == [1] and fresh[0]['revision'] == next_revision != revision
        assert web.get('/v1/papers/1/'+next_revision+'/pdf').status_code == 200
        assert web.get(base+'/pdf').status_code == 409
        assert web.get(base+'/companion').status_code == 409
        lan.stop()
        assert lan.status() == {'active': False}
        with pytest.raises(httpx.ConnectError):
            web.get('/v1/papers')
    # Sharing again keeps the pairing: the phone's saved address, CA, pin and token still work.
    again = lan.start('127.0.0.1')
    assert (again['url'], again['token'], again['pin'], again['libraryId']) == (
        pair['url'], pair['token'], pair['pin'], pair['libraryId'])
    with client(pair) as web:
        assert [p['id'] for p in web.get('/v1/papers').json()['papers']] == [1]
    lan.revoke()
    replacement = lan.start('127.0.0.1')
    assert replacement['libraryId'] == pair['libraryId']
    assert replacement['token'] != pair['token'] and replacement['pin'] != pair['pin']
    with client(replacement) as web:
        assert web.get('/v1/papers', headers={'Authorization': 'Bearer ' + pair['token']}).status_code == 401
        assert [p['id'] for p in web.get('/v1/papers').json()['papers']] == [1]
    lan.stop()
    lan.stop()


def test_a_share_on_at_quit_reopens_with_the_same_pairing(lan, config, registry, monkeypatch):
    monkeypatch.setattr(mobile_lan, '_RESUME_EVERY', 0.05)
    pair = lan.start('127.0.0.1', inbox=True)
    saved = config.data_dir / 'mobile_pairing.json'
    if os.name != 'nt':  # Windows has no POSIX modes; the file lives in the user's own profile
        assert saved.stat().st_mode & 0o077 == 0  # the token and keys are readable by this user only
    lan.close()  # PaperMap quits
    assert lan.remembered()['active'] is True
    registry.execute("UPDATE papers SET status='ignored' WHERE id=2")  # gone since; resumes without it
    restarted = mobile_lan.MobileLan(config, registry)
    try:
        restarted.resume()
        restarted._resumer.join(5)
        assert restarted.status() == {'active': True, 'address': '127.0.0.1', 'papers': 1, 'inbox': True}
        with client(pair) as web:  # the phone's stored pairing, untouched
            assert [p['id'] for p in web.get('/v1/papers').json()['papers']] == [1]
        restarted.stop()  # the user closes it: no reopening on the next start
        assert restarted.remembered()['active'] is False
    finally:
        restarted.close()
    later = mobile_lan.MobileLan(config, registry)
    later.resume()
    assert later._resumer is None and later.status() == {'active': False}


def test_resume_waits_for_the_address_and_a_taken_port_is_given_up(lan, config, registry, monkeypatch):
    monkeypatch.setattr(mobile_lan, '_RESUME_EVERY', 0.05)
    pair = lan.start('127.0.0.1')
    port = int(pair['url'].rsplit(':', 1)[1])
    lan.close()
    nets = {}
    monkeypatch.setattr(mobile_lan, '_networks', lambda: dict(nets))
    blocker = socket.socket()
    blocker.bind(('127.0.0.1', port))
    blocker.listen()
    restarted = mobile_lan.MobileLan(config, registry)
    try:
        restarted.resume()
        restarted._resumer.join(0.2)
        assert restarted.status() == {'active': False}  # still on another network
        nets['127.0.0.1'] = ipaddress.IPv4Network('127.0.0.0/8')
        restarted._resumer.join(5)
        status = restarted.status()
        assert status['active'] and status['movedPort']
        moved = restarted.pairing()
        assert moved['url'] != pair['url'] and (moved['token'], moved['pin']) == (pair['token'], pair['pin'])
    finally:
        blocker.close()
        restarted.close()


def test_a_damaged_or_foreign_pairing_file_starts_a_new_pairing(lan, config):
    first = lan.start('127.0.0.1')
    lan.stop()
    saved = config.data_dir / 'mobile_pairing.json'
    data = __import__('json').loads(saved.read_text('utf-8'))
    saved.write_text(__import__('json').dumps({**data, 'libraryId': str(uuid.uuid4())}), 'utf-8')
    second = lan.start('127.0.0.1')
    assert second['token'] != first['token'] and second['pin'] != first['pin']
    lan.stop()
    saved.write_text('{not json', 'utf-8')
    third = lan.start('127.0.0.1')
    assert third['token'] not in (first['token'], second['token'])


def test_vpn_and_tunnels_are_not_offered_and_wifi_comes_first(monkeypatch):
    import socket
    from types import SimpleNamespace as NS

    from papermap import mobile_lan

    addr = lambda a, m, ptp=None: NS(family=socket.AF_INET, address=a, netmask=m, ptp=ptp)  # noqa: E731
    monkeypatch.setattr(mobile_lan.psutil, "net_if_addrs", lambda: {
        "utun4": [addr("172.21.41.75", "255.255.0.0", "172.21.41.75")],   # school VPN, point-to-point
        "ppp0": [addr("10.8.0.2", "255.255.255.255")],
        "en5": [addr("172.20.10.3", "255.255.255.240")],                  # phone hotspot
        "en0": [addr("192.168.178.30", "255.255.255.0")],                 # home Wi-Fi
        "lo0": [addr("127.0.0.1", "255.0.0.0")],
    })
    monkeypatch.setattr(mobile_lan.psutil, "net_if_stats", lambda: {n: NS(isup=True) for n in ("utun4", "ppp0", "en5", "en0", "lo0")})
    assert mobile_lan.addresses() == ["192.168.178.30", "172.20.10.3"]


def test_inbox_is_opt_in_and_files_suggestions_away(lan, registry):
    from papermap import tracking

    tracking.ensure_schema(registry)
    registry.execute(
        "INSERT INTO track_candidates (doi, title, title_key, journal, authors_json, score, status, created_at, updated_at) "
        "VALUES ('10.1038/s41586-026-00001-1', 'A spatial atlas of the liver', 'a spatial atlas of the liver', "
        "'Nature', '[\"Ada Lovelace\"]', 7.5, 'new', '2026-11-24', '2026-11-24')")
    registry.execute("UPDATE papers SET status='doi_unverified' WHERE id=2")

    pair = lan.start('127.0.0.1')
    with client(pair) as web:
        assert web.get('/v1/papers').json()['inbox'] is False
        assert web.get('/v1/inbox').status_code == 403
    lan.stop()

    pair = lan.start('127.0.0.1', inbox=True)
    assert lan.status()['inbox'] is True
    with client(pair) as web:
        assert web.get('/v1/papers').json()['inbox'] is True
        box = web.get('/v1/inbox').json()
        [new] = box['newPapers']
        assert new['title'] == 'A spatial atlas of the liver' and new['url'] == 'https://doi.org/10.1038/s41586-026-00001-1'
        assert new['authors'] == ['Ada Lovelace']
        assert [(r['kind'], r['title']) for r in box['review']] == [('doi', 'refs_only')]
        # A paper waiting for DOI review is listed for review only, never offered for download.
        assert [p['id'] for p in web.get('/v1/papers').json()['papers']] == [1]
        bad = web.post(f"/v1/inbox/new/{new['id']}", json={'action': 'take_in'})
        assert bad.status_code == 400
        assert web.post(f"/v1/inbox/new/{new['id']}", json={'action': 'dismissed'}).json() == {'ok': True}
        assert web.get('/v1/inbox').json()['newPapers'] == []
        # A decision the phone queued while offline does not undo what the computer decided meanwhile.
        registry.execute("UPDATE track_candidates SET status='imported' WHERE id=?", (new['id'],))
        late = web.post(f"/v1/inbox/new/{new['id']}", json={'action': 'later'}).json()
        assert late == {'ok': True, 'state': 'already', 'status': 'imported'}
        assert registry.one("SELECT status FROM track_candidates WHERE id=?", (new['id'],))['status'] == 'imported'
        assert web.post("/v1/inbox/new/999999", json={'action': 'later'}).status_code == 404


def test_pairing_names_the_computer_and_the_share_is_remembered(lan, config, monkeypatch):
    monkeypatch.setattr(mobile_lan, 'computer_name', lambda: 'Lab Mac')
    assert lan.remembered() == {}
    pair = lan.start('127.0.0.1', inbox=False)
    assert pair['name'] == 'Lab Mac'
    lan.stop()
    last = lan.remembered()
    assert 'paperIds' not in last and last['address'] == '127.0.0.1'
    assert last['inbox'] is False and last['processing'] is False and last['at']
    (config.data_dir / 'mobile_share.json').write_text('[1]', 'utf-8')
    assert lan.remembered() == {}


def test_computer_name_has_no_control_characters(monkeypatch):
    monkeypatch.setattr(mobile_lan.sys, 'platform', 'linux')
    monkeypatch.setattr(mobile_lan.socket, 'gethostname', lambda: 'ws-12.local\n')
    monkeypatch.delenv('COMPUTERNAME', raising=False)
    assert mobile_lan.computer_name() == 'ws-12'


def test_phone_excerpts_are_relocated_by_text_and_the_model_only_on_request(lan, registry):
    pair = lan.start('127.0.0.1')
    with client(pair) as web:
        paper = web.get('/v1/papers').json()['papers'][0]
        base = f"/v1/papers/{paper['id']}/{paper['revision']}"
        seg = web.get(base + '/pages/1').json()['segments'][0]
        # A changed line break and hyphenation still find the same paragraph without any model.
        quote = seg['text'][:120].replace(' ', '\n', 2)
        hit = web.post(base + '/match', json={'quote': quote, 'page': 0}).json()
        assert hit['found'] and hit['by'] == 'text' and hit['segmentId'] == seg['id'] and hit['page'] == 1
        miss = web.post(base + '/match', json={'quote': 'Zebrafish fins regenerate within days.', 'page': 1}).json()
        assert miss['found'] is False
        # The model needs the "use the computer's services" permission of this pairing.
        assert web.post(base + '/match', json={'quote': 'x y z', 'page': 0, 'model': True}).status_code == 403
        assert web.post(base + '/match', json={'quote': '', 'page': 0}).status_code == 400


def test_the_model_chooses_among_the_closest_paragraphs(config, registry, pdfs):
    from papermap import mobile_match

    pdf = pdfs['paper']
    pid = registry.create_paper(title='paper', status='done')
    registry.upsert_file(hashlib.sha256(pdf.read_bytes()).hexdigest(), str(pdf), pdf.stat().st_size, pdf.stat().st_mtime, pid)
    revision = hashlib.sha256(pdf.read_bytes()).hexdigest()

    class Model:
        asked = []

        def chat_json(self, system, user, validate, purpose, paper_id=None, max_tokens=0):
            self.asked.append(user)
            assert validate({'choice': 0}) == [] and validate({'choice': 99})
            return SimpleNamespace(data={'choice': 0, 'reason': '意思相同'})

    model = Model()
    out = mobile_match.suggest(config, registry, pid, revision, 'The cohort was followed for longer than planned.', 0, model)
    assert out['found'] and out['by'] == 'model' and out['reason'] == '意思相同' and len(model.asked) == 1


def test_sidebar_shows_whether_the_phone_has_been_in_touch(lan):
    assert lan.sidebar() == {'active': False, 'resuming': False}
    pair = lan.start('127.0.0.1')
    assert lan.sidebar() == {'active': True, 'papers': 2, 'minutesAgo': None}
    with client(pair) as web:
        web.get('/v1/papers')
    assert lan.sidebar()['minutesAgo'] == 0


def test_phone_settles_review_items_only_when_the_share_allows_it(config, registry, pdfs, monkeypatch):
    from papermap import tracking
    from papermap.pipeline import Pipeline

    from .conftest import FakeMetadata

    monkeypatch.setattr(mobile_lan, '_networks', lambda: {'127.0.0.1': ipaddress.IPv4Network('127.0.0.0/8')})
    pipe = Pipeline(config, registry, metadata=FakeMetadata())
    pipe.taxonomy()
    slugs = [f['slug'] for f in registry.active_fields()]
    labelled = registry.create_paper(title='Needs a label', status='done')
    registry.set_paper_field(labelled, registry.field_by_slug(slugs[0])['id'], status='suggested', confidence=0.4)
    registry.update_paper(labelled, needs_review=1)
    unsure = registry.create_paper(title='Which DOI', status='doi_unverified')
    rejected = registry.create_pending('odd-field', 'method', '怪学科', 'Odd field', 'x', [])
    merged = registry.create_pending('near-field', 'method', '近学科', 'Near field', 'y', [])
    tracking.ensure_schema(registry)
    cid = registry.execute(
        "INSERT INTO track_candidates (doi, title, title_key, journal, authors_json, score, status, created_at, updated_at) "
        "VALUES ('10.1/x', 'Open paper', 'open paper', 'J', '[]', 9, 'new', '2026-11-24', '2026-11-24')").lastrowid
    taken = []
    monkeypatch.setattr(tracking, 'take_in', lambda p, c, dest=None: taken.append(c) or {'ok': True, 'downloaded': True})

    lan = mobile_lan.MobileLan(config, registry, pipe)
    try:
        pair = lan.start('127.0.0.1', inbox=True)
        with client(pair) as web:
            box = web.get('/v1/inbox').json()
            assert box['actions'] is False and 'fields' not in box
            assert box['totals'] == {'newPapers': 1, 'review': 4}
            assert web.post('/v1/review', json={'kind': 'field', 'id': rejected, 'action': 'reject'}).status_code == 403
            assert web.post(f'/v1/inbox/new/{cid}', json={'action': 'take'}).status_code == 400
        lan.stop()

        pair = lan.start('127.0.0.1', inbox=True, review=True)
        assert lan.status()['review'] is True and lan.remembered()['review'] is True
        with client(pair) as web:
            assert web.get('/v1/papers').json()['reviewActions'] is True
            box = web.get('/v1/inbox').json()
            assert box['actions'] is True and slugs[0] in {f['slug'] for f in box['fields']}
            items = {(i['kind'], i['id']): i for i in box['review']}
            assert items[('doi', unsure)]['actions'] == []
            assert items[('label', labelled)]['actions'] == ['accept', 'keep']
            assert items[('label', labelled)]['labels'][0]['suggested'] is True

            def act(**body):
                return web.post('/v1/review', json=body)

            assert act(kind='doi', id=unsure, action='use').status_code == 404  # still decided on the computer
            assert act(kind='label', id=labelled, action='accept').json() == {'ok': True, 'state': 'done'}
            assert registry.get_paper(labelled)['needs_review'] == 0
            assert [r['status'] for r in registry.paper_field_rows(labelled)] == ['accepted']
            assert act(kind='label', id=labelled, action='accept').status_code == 404  # settled already
            assert act(kind='field', id=rejected, action='reject').json()['ok'] is True
            assert registry.pending_by_id(rejected)['status'] == 'rejected'
            assert act(kind='field', id=merged, action='merge', target='no-such-field').status_code == 400
            assert act(kind='field', id=merged, action='merge', target=slugs[0]).json()['ok'] is True
            assert registry.pending_by_id(merged)['status'] == 'merged'
            assert web.post(f'/v1/inbox/new/{cid}', json={'action': 'take'}).json() == {'ok': True, 'state': 'importing', 'dest': ''}
            assert taken == [cid]
    finally:
        lan.close()


def test_phone_backups_are_kept_beside_the_library_and_restored(lan, config, registry, monkeypatch):
    import json as _json
    from papermap import mobile_backup

    pdf = b'%PDF-1.7\n' + b'x' * (mobile_backup.CHUNK + 300) + b'\n%%EOF'
    rev = hashlib.sha256(pdf).hexdigest()
    pair = lan.start('127.0.0.1', inbox=True)
    papers_before = registry.one("SELECT count(*) AS n FROM papers")["n"]
    with client(pair) as web:
        assert web.get('/v1/papers').json()['backups'] is True
        assert web.get('/v1/backups').json()['backups'] == []
        assert web.post(f'/v1/backups/{rev}', json={'byteSize': len(pdf)}).json() == {'offset': 0}
        first = pdf[:mobile_backup.CHUNK]
        octet = {'Content-Type': 'application/octet-stream'}
        assert web.post(f'/v1/backups/{rev}/chunks/0', content=first, headers=octet).json()['offset'] == len(first)
        # Reconnecting resumes where the copy stopped; a wrong offset is refused.
        assert web.post(f'/v1/backups/{rev}', json={'byteSize': len(pdf)}).json() == {'offset': len(first)}
        assert web.post(f'/v1/backups/{rev}/chunks/0', content=first, headers=octet).status_code == 409
        web.post(f'/v1/backups/{rev}/chunks/{len(first)}', content=pdf[len(first):], headers=octet)
        meta = {'title': 'Phone paper', 'pageCount': 3, 'notes': [{'quote': 'q'}], 'ink': {'v': 1, 'strokes': []}}
        assert web.post(f'/v1/backups/{rev}/finish', json=meta).json() == {'ok': True}
        [item] = web.get('/v1/backups').json()['backups']
        assert item['title'] == 'Phone paper' and item['byteSize'] == len(pdf) and item['pageCount'] == 3
        assert web.get(f'/v1/backups/{rev}/pdf').content == pdf
        assert web.get(f'/v1/backups/{rev}/meta').json()['notes'] == [{'quote': 'q'}]
        # A second backup of the same PDF only refreshes the notes.
        assert web.post(f'/v1/backups/{rev}', json={'byteSize': len(pdf)}).json()['done'] is True
        # Bytes that do not match the revision are thrown away.
        bad = hashlib.sha256(b'other').hexdigest()
        web.post(f'/v1/backups/{bad}', json={'byteSize': 5})
        web.post(f'/v1/backups/{bad}/chunks/0', content=b'%PDF!', headers=octet)
        assert web.post(f'/v1/backups/{bad}/finish', json=meta).status_code == 409
        assert web.get(f'/v1/backups/{bad}/pdf').status_code == 404
        monkeypatch.setattr(mobile_backup, 'MAX_TOTAL', len(pdf) + 10)
        other = hashlib.sha256(b'third').hexdigest()
        assert web.post(f'/v1/backups/{other}', json={'byteSize': 100}).status_code == 507
    assert registry.one("SELECT count(*) AS n FROM papers")["n"] == papers_before  # never imported
    assert (config.data_dir / 'phone_backup' / rev / 'paper.pdf').read_bytes() == pdf


def test_new_papers_and_my_notes_reach_the_phone_without_sharing_again(lan, registry, config, tmp_path):
    import pymupdf as fitz

    pair = lan.start('127.0.0.1')
    stem = 'paper_x'
    folder = config.knowledge_dir / 'papers' / stem
    folder.mkdir(parents=True)
    (folder / f'{stem}.md').write_text('## 一句话结论\n\nA.\n', 'utf-8')
    notes = folder / f'{stem}.notes.md'
    notes.write_text('## 与我相关的点\n\n- first thought\n', 'utf-8')
    registry.execute("UPDATE papers SET kb_path=? WHERE id=1", (f'papers/{stem}/{stem}.md',))
    with client(pair) as web:
        listed = {p['id']: p for p in web.get('/v1/papers').json()['papers']}
        assert set(listed) == {1, 2}
        base = f"/v1/papers/1/{listed[1]['revision']}"
        companion = web.get(base + '/companion').json()
        # read-only on the phone: the note cards as plain Markdown, each with its time
        assert companion['notes'].startswith('*20') and companion['notes'].endswith('\n\n- first thought\n')
        assert 'pm-note' not in companion['notes']
        [card] = companion['noteCards']
        assert card['body'].endswith('- first thought') and card['created'].startswith('20') and card['draft'] is False
        # Editing the notes on the computer changes the version the phone checks on each sync.
        notes.write_text('## 与我相关的点\n\n- first thought\n- second thought\n', 'utf-8')
        again = {p['id']: p for p in web.get('/v1/papers').json()['papers']}
        assert again[1]['companionVersion'] != listed[1]['companionVersion']
        assert 'second thought' in web.get(base + '/companion').json()['notes']
        # A paper imported after the share started is offered by itself.
        pdf = tmp_path / 'later.pdf'
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), 'Imported later')
            doc.save(pdf)
        pid = registry.create_paper(title='later', status='done')
        registry.upsert_file(hashlib.sha256(pdf.read_bytes()).hexdigest(), str(pdf), pdf.stat().st_size,
                             pdf.stat().st_mtime, pid)
        assert pid in {p['id'] for p in web.get('/v1/papers').json()['papers']}


def test_phone_sees_new_papers_like_the_computer_and_settles_the_newer_review_items(config, registry, pdfs, monkeypatch):
    """Translated titles, reasons that link into the library, AI scores, a take-in destination; trial
    papers flagged; translation gaps, stale trial papers and squad proposals in the review list."""
    from papermap import screening, tracking, translation_audit, trial
    from papermap.pipeline import Pipeline
    from papermap.squad import store as squad_store

    from .conftest import FakeMetadata

    monkeypatch.setattr(mobile_lan, '_networks', lambda: {'127.0.0.1': ipaddress.IPv4Network('127.0.0.0/8')})
    pipe = Pipeline(config, registry, metadata=FakeMetadata())
    pdf = pdfs['paper']
    cited = registry.create_paper(title='Cited paper', status='done', first_author='Smith', year=2020,
                                  openalex_id='W1')
    registry.upsert_file(hashlib.sha256(pdf.read_bytes()).hexdigest(), str(pdf), pdf.stat().st_size,
                         pdf.stat().st_mtime, cited)
    tracking.ensure_schema(registry)
    cid = registry.execute(
        "INSERT INTO track_candidates (doi, title, title_key, journal, authors_json, score, status, created_at, "
        "updated_at, title_tr, abstract_tr, abstract, lib_refs_json) VALUES ('10.1/y', 'Liver atlas', 'liver atlas', 'J', "
        "'[]', 8, 'new', '2026-12-01', '2026-12-01', '肝脏图谱', '中文摘要', 'English abstract', '[\"W1\"]')").lastrowid
    screening.ensure_schema(registry)
    lid = screening.save_lens(registry, {'kind': 'custom', 'name': 'My project', 'description': 'liver', 'keywords': 'liver'})
    sig = screening.signature(registry, screening.get(registry, lid))
    registry.execute("INSERT INTO track_lens_scores (lens_id, candidate_id, score, reason, sig, scored_at) "
                     "VALUES (?, ?, 8.5, 'fits the project', ?, '2026-12-01')", (lid, cid, sig))
    # a trial paper left undecided for weeks, a translation with suspected gaps, a squad proposal
    old = registry.create_paper(title='Old trial paper', status='done')
    registry.update_paper(old, trial=1, trial_at='2026-01-01T00:00:00+00:00')
    gap = registry.create_paper(title='Gappy translation', status='done')
    translation_audit.ensure_schema(registry)
    registry.execute("INSERT INTO translation_audits (paper_id, signature, pages_json, checked_at) "
                     "VALUES (?, 's', '[2, 3]', '2026-12-01')", (gap,))
    run = squad_store.create_run(registry, 'review', 'Squad on liver', 'goal', {}, 0.5, 0.1)
    registry.execute("INSERT INTO squad_proposals (run_id, kind, payload_json, dedupe, status, created_at) "
                     "VALUES (?, 'gap', '{}', 'd1', 'pending', '2026-12-01')", (run,))
    dests = []
    monkeypatch.setattr(tracking, 'take_in', lambda p, c, dest=None: dests.append(dest) or
                        {'ok': True, 'downloaded': False, 'awaiting': True, 'dest': dest or 'trial'})

    lan = mobile_lan.MobileLan(config, registry, pipe)
    try:
        pair = lan.start('127.0.0.1', inbox=True, review=True)
        with client(pair) as web:
            box = web.get('/v1/inbox').json()
            [new] = box['newPapers']
            assert new['titleTr'] == '肝脏图谱' and new['abstractTr'] == '中文摘要'
            [why] = new['reasonLinks']
            assert why['kind'] == 'cites' and why['papers'] == [{'id': cited, 'label': 'Smith 2020'}]
            assert new['ai'] == [{'lens': lid, 'score': 8.5, 'reason': 'fits the project'}]
            assert box['lenses'] == [{'id': lid, 'name': 'My project'}] and box['takeTo'] == ['library', 'trial']
            items = {(i['kind'], i['id']): i for i in box['review']}
            assert items[('translation', gap)]['actions'] == ['patch', 'dismissed'] and '2' in items[('translation', gap)]['detail']
            assert items[('trial', old)]['actions'] == ['keep', 'drop'] and items[('trial', old)]['evidence'] == 0
            assert items[('squad', run)]['actions'] == []
            assert box['totals']['review'] == 3
            # the trial paper is flagged in the catalog
            assert [p['trial'] for p in web.get('/v1/papers').json()['papers'] if p['id'] == cited] == [False]
            registry.update_paper(cited, trial=1)
            assert [p['trial'] for p in web.get('/v1/papers').json()['papers'] if p['id'] == cited] == [True]
            registry.update_paper(cited, trial=0)

            took = web.post(f'/v1/inbox/new/{cid}', json={'action': 'take', 'dest': 'library'}).json()
            assert took == {'ok': True, 'state': 'needs_pdf', 'awaiting': True, 'dest': 'library'}
            assert dests == ['library']
            # an unknown destination falls back to the computer's setting
            assert web.post(f'/v1/inbox/new/{cid}', json={'action': 'take', 'dest': 'elsewhere'}).json()['dest'] == 'trial'
            assert dests == ['library', None]

            def act(**body):
                return web.post('/v1/review', json=body)

            submitted = []
            monkeypatch.setattr(pipe, "submit_translation", lambda pid, sid, *, reuse: submitted.append((pid, sid, reuse)))
            assert act(kind='translation', id=gap, action='patch').status_code == 400
            assert act(kind='translation', id=gap, action='patch', confirm=True).json()['state'] == 'working'
            assert submitted == [(gap, "", True)]
            assert act(kind='translation', id=gap, action='dismissed').json()['ok'] is True
            assert translation_audit.flagged(registry) == []
            assert act(kind='squad', id=run, action='accept').status_code == 404  # proposals stay on the computer
            assert act(kind='trial', id=old, action='keep').json()['ok'] is True
            assert registry.get_paper(old)['trial'] == 0
            assert trial.stale(registry) == []
    finally:
        lan.close()


def test_phone_first_screen_waiting_done_and_summary(config, registry, pdfs, monkeypatch):
    """The phone's home: waiting counts only with the inbox allowed, today/week/month/all by project, the
    newest saved summary, and a summary by the computer's model only when the pairing allows it."""
    from papermap import notecards, projects, takeaways
    from papermap.llm import LLMResult
    from papermap.pipeline import Pipeline

    from .conftest import FakeMetadata

    monkeypatch.setattr(mobile_lan, '_networks', lambda: {'127.0.0.1': ipaddress.IPv4Network('127.0.0.0/8')})
    pipe = Pipeline(config, registry, metadata=FakeMetadata())
    proj = projects.create(registry, 'Niches')
    notecards.add_jot(config.knowledge_dir, f'Plan for [[projects/{proj}|Niches]]: stain CAF markers')
    registry.create_paper(title='No PDF yet', status='awaiting_pdf')

    asked = []

    class LLM:
        def chat_text(self, system, user, purpose='', max_tokens=0, paper_id=None):
            asked.append((system, user, purpose, paper_id))
            raw = 'APOL4 marks CAF-1 [p.3]' if purpose.startswith('chat') else '- stain CAFs next [R1]'
            return LLMResult(data=None, raw=raw, model='m', prompt_tokens=1, completion_tokens=1, cost_usd=0.0)

    pipe.llm = LLM()
    monkeypatch.setattr(config, 'model_ready', lambda: True)
    lan = mobile_lan.MobileLan(config, registry, pipe)
    try:
        pair = lan.start('127.0.0.1')  # nothing beyond reading
        with client(pair) as web:
            home = web.get('/v1/home').json()
            assert home['scope'] == 'today' and home['pending'] == [] and home['summarize']['available'] is False
            group = home['done']['groups'][0]
            assert group['name'] == 'Niches' and group['items'][0]['kind'] == 'jot'
            assert web.post('/v1/home/summary', json={'scope': 'week'}).status_code == 403
            assert web.post('/v1/ask', json={'instruction': 'x', 'input': 'y'}).status_code == 403
        lan.stop()
        pair = lan.start('127.0.0.1', inbox=True, review=True)
        with client(pair) as web:
            home = web.get(f'/v1/home?scope=week&project={proj}').json()
            assert home['projectName'] == 'Niches' and home['summarize'] == {
                'available': True, 'records': 1, 'cost': home['summarize']['cost'], 'subscription': False}
            assert any(w['kind'] == 'awaiting_pdf' and w['n'] == 1 for w in home['pending'])
            made = web.post('/v1/home/summary', json={'scope': 'week', 'project': proj}).json()
            assert made['ok'] and made['text'].startswith('- stain CAFs next (')
            assert web.post('/v1/home/summary/save', json={'scope': 'week', 'project': proj,
                                                          'text': made['text']}).json()['ok']
            again = web.get(f'/v1/home?scope=week&project={proj}').json()
            assert again['summary']['text'].startswith('- stain CAFs next') and again['summary']['period']
            assert takeaways.latest(config, 'week', 'Niches')
            assert web.get('/v1/home?scope=all').json()['summary'] is None
            # Paper questions from the phone's reader, answered by the computer's model (cost on the computer).
            pid = registry.create_paper(title='APOL4', status='done')
            ans = web.post('/v1/ask', json={'instruction': 'Answer from the paper.', 'input': '[p.3] text\nQ: what?',
                                            'purpose': 'chat', 'paperId': pid}).json()
            assert ans == {'ok': True, 'text': 'APOL4 marks CAF-1 [p.3]', 'model': 'm'}
            assert asked[-1] == ('Answer from the paper.', '[p.3] text\nQ: what?', 'chat', pid)
            web.post('/v1/ask', json={'instruction': 'Sum up.', 'input': 'talk', 'purpose': 'evil', 'paperId': 999})
            assert asked[-1][2:] == ('chat', None)
            assert web.post('/v1/ask', json={'instruction': 'x', 'input': ' '}).status_code == 400
    finally:
        lan.close()


def test_changing_options_keeps_the_pairing_so_the_phone_needs_no_new_scan(lan, pdfs):
    pair = lan.start('127.0.0.1', inbox=True)
    again = lan.change(inbox=True, web=True)
    assert (again['url'], again['pin'], again['token']) == (pair['url'], pair['pin'], pair['token'])
    assert lan.status()['web'] and lan.status()['inbox']
    lan.stop()
    with pytest.raises(ValueError):
        lan.change(inbox=True)


def test_phone_star_persists_to_library_and_catalog(lan, registry):
    lan.pipeline = SimpleNamespace()
    pair = lan.start('127.0.0.1', inbox=True, review=True)
    with client(pair) as phone:
        paper = phone.get('/v1/papers').json()['papers'][0]
        pid, rev = paper['id'], paper['revision']
        route = f'/v1/papers/{pid}/{rev}/organize'
        assert paper['starred'] is False
        for selected in (True, True, False):
            response = phone.post(route, json={'action': 'star', 'starred': selected})
            assert response.json() == {'ok': True, 'starred': selected}
            assert bool(registry.get_paper(pid)['starred']) is selected
            papers = phone.get('/v1/papers').json()['papers']
            assert next(p for p in papers if p['id'] == pid)['starred'] is selected


def test_paired_chat_routes_model_and_effort(lan, config, monkeypatch):
    from papermap.squad import models
    rows = [dict(key="chatgpt_plan|test-gpt", label="ChatGPT 订阅", ready=True, effort="", efforts=["low", "high"])]
    monkeypatch.setattr(models, "choices", lambda config, probe=False: rows)
    calls = []

    def answer(system, user, **kwargs):
        calls.append(kwargs["eff"])
        return SimpleNamespace(raw="OK", model="test-gpt")

    with client(lan.start("127.0.0.1")) as web:
        assert web.get("/v1/ask/models").status_code == 403
        monkeypatch.setattr(mobile_lan._Handler, "_home_llm", lambda self: SimpleNamespace(chat_text=answer))
        listing = web.get("/v1/ask/models").json()["models"]
        assert [(r["key"], r["efforts"]) for r in listing] == [(rows[0]["key"], ["low", "high"])]
        assert "api_key" not in listing[0]
        body = dict(instruction="Answer briefly", input="hello", modelKey=rows[0]["key"], effort="low")
        assert web.post("/v1/ask", json=body).json()["ok"]
        assert (calls[0]["provider"], calls[0]["model"], calls[0]["reasoning_effort"]) == ("chatgpt_plan", "test-gpt", "low")
        assert not web.post("/v1/ask", json=dict(body, effort="unknown")).json()["ok"]
        assert not web.post("/v1/ask", json=dict(body, modelKey="removed")).json()["ok"]
        assert len(calls) == 1


def test_phone_asks_computer_with_the_selected_desktop_figure(lan, registry, config, monkeypatch):
    from papermap import figures
    calls = []
    def answer(system, text, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(raw="mock response", model="fixture")
    monkeypatch.setattr(mobile_lan._Handler, '_home_llm', lambda self: SimpleNamespace(chat_text=answer))
    with client(lan.start('127.0.0.1')) as web:
        catalog = web.get('/v1/papers').json()
        paper = catalog['papers'][0]
        pid, rev = paper['id'], paper['revision']
        figures.ensure_schema(registry)
        registry.execute("INSERT INTO figures_state VALUES (?,?)",(pid,rev))
        registry.execute("INSERT INTO figures(paper_id,label,page,x0,y0,x1,y1,legend) VALUES(?,'Fig. 1',0,20,20,150,80,'A and B')",(pid,))
        base = f'/v1/papers/{pid}/{rev}'
        fig, = web.get(base+'/companion').json()['figures']
        assert web.get(base+f"/figures/{fig['id']}").json()['asset'] == fig['asset']
        query = dict(paperId=pid, instruction='discuss', input='Fig. 1 [p.1] A and B')
        payload = dict(query, figureId=fig['id'], revision=rev, asset=fig['asset'], figureModel=catalog['figureModel'])
        assert web.post('/v1/ask', json=payload).json()['ok']
        assert calls[-1]['images'][0].startswith(b'\x89PNG')
        assert web.post('/v1/ask', json=query).json()['ok']
        assert 'images' not in calls[-1]
        assert web.post('/v1/ask', json=dict(payload, asset='bad')).status_code == 409
        assert not web.post('/v1/ask', json=dict(payload,figureModel='changed')).json()['ok']
        assert len(calls) == 2


def test_mobile_library_evidence_permissions_and_page_anchor(lan, registry):
    from papermap import evidence

    route = "/v1/library-page"
    body = {"section": "/evidence", "key": ""}
    pair = lan.start("127.0.0.1")
    with client(pair) as phone:
        assert phone.post(route, json=body).status_code == 403
    lan.stop()
    question = evidence.create_question(registry, "样本来自哪里？")
    evidence.add_entry(registry, question, "", 1, 2, "fixture", [[1, 2, 3, 4]], "study cohort", "native",
                       "supports", "核实入组时间")
    pair = lan.start("127.0.0.1", web=True)
    with client(pair) as phone:
        rows = phone.post(route, json=body).json()["rows"]
        assert rows[0]["key"] == str(question)
        entry = phone.post(route, json={**body, "key": rows[0]["key"]}).json()["rows"][-1]
        assert entry["paper"] == 1 and entry["page"] == 2 and entry["quote"] == "study cohort"
        assert "核实入组时间" in entry["text"]


def test_handbook_native_paragraphs_preserve_markdown_selection_offsets(lan, registry, config):
    from papermap import mobile_library
    directory = config.knowledge_dir/"handbooks"
    directory.mkdir(exist_ok=True)
    path=directory/"example.md"
    content="---\nslug: example\n---\n# 手册\n\n## 标题\n\n😀 **重点** 和 ==线索==、<u>下划线</u>。[来源](https://example.org)\n\n> 引言\n\n- 项目"
    path.write_text(content)
    row=mobile_library.page(config,registry,dict(section="/handbooks",key="example"))["rows"][0]
    blocks=row["blocks"]
    assert [b["kind"] for b in blocks]==["h1","h2","p","quote","list"]
    para=blocks[2]
    assert "slug" not in para["value"]
    spans={s["style"]:s for s in para["spans"]}
    assert (spans["bold"]["start"],spans["bold"]["end"])==(3,5)
    assert spans["link"]["href"]=="https://example.org" and {"underline","highlight"} <= spans.keys()
    path.write_text(content.replace("## 标题","不同的前言\n\n## 标题"))
    revised=mobile_library.page(config,registry,dict(section="/handbooks",key="example"))["rows"][0]
    assert revised["scope"]==row["scope"] and revised["blocks"][3]["key"]==para["key"]
