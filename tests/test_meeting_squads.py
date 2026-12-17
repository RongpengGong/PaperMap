"""Squads live in the meeting room: one sidebar entry, one start box, one list of conversations."""

import re

from papermap import remote_web
from papermap.squad import store

from .test_squad import _token, check_script, lib, use  # noqa: F401 - fixture


def test_squads_are_part_of_the_meeting_room(lib, registry):  # noqa: F811
    web, pipe, pid, qid = lib
    use(pipe, check_script(pid, qid))
    side = web.get("/meetings").text.split('class="sidebar"')[1].split("</aside>")[0]
    assert 'href="/meetings"' in side and 'href="/squads"' not in side
    home = web.get("/meetings?way=squad&topic=%22CAF%22%20niches").text
    assert 'value="squad"' in home and 'data-topic="&#34;CAF&#34; niches"' in home
    assert f'name="question" value="{qid}"' in home and '<option value="check"' in home
    assert re.search(r'<option value="triage"[^>]* disabled', home)  # no new candidates here
    r = web.post("/api/squads/start", json={"csrf": _token(web), "template": "check", "question_ids": [qid], "cap_usd": 0}).json()
    assert r["ok"]
    pipe_run = store.get_run(registry, r["id"])
    for page in ("/meetings", r["url"]):
        html = web.get(page).text
        assert f'href="/squad/{r["id"]}"' in html and pipe_run["title"] in html
    run = web.get(r["url"]).text
    assert 'class="mr-chat on"' in run and 'href="/squads/settings"' in run
    assert re.search(r'class="active"[^>]*href="/meetings"|href="/meetings"[^>]*class="active', run)
    phone = {remote_web.HEADER: remote_web.SECRET, remote_web.MEMBER_HEADER: remote_web.MEMBER_SECRET}
    assert "mr-squad" not in web.get(r["url"], headers=phone).text
