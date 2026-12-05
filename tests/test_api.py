from fastapi.testclient import TestClient
from api.index import app
c=TestClient(app)

def test_check_api_offsets():
    r=c.post('/api/v1/check/text',json={"text":"Install the side guide.","language":"en-US"})
    assert r.status_code==200
    data=r.json(); assert data["findings_count"]==1
    assert data["findings"][0]["start_offset"]==12
    assert data["findings"][0]["end_offset"]==22

def test_search():
    r=c.get('/api/v1/terms/search',params={"q":"locking bolt"})
    assert r.json()["results"][0]["status"]=="forbidden"

def test_search_returns_related_status_and_language():
    data=c.get('/api/v1/terms/search',params={"q":"sideguide","language":"en-US"}).json()
    assert data["results"][0]["related"]
    assert {"text","status","language"}<=data["results"][0]["related"][0].keys()

def test_search_matches_related_term_across_languages():
    data=c.get('/api/v1/terms/search',params={"q":"sideguide","language":"de-CH"}).json()
    assert any(x["concept"]=="Seitenführung" for x in data["results"])

def test_import_preview_compares_records():
    from api.engine import DATA_PATH
    with DATA_PATH.open('rb') as source:
        data=c.post('/api/v1/imports/preview',files={"file":("terms.csv",source,"text/csv")}).json()
    assert data["changes"]["new"]==0
    assert data["changes"]["modified"]==0
    assert data["changes"]["unchanged"]==315
