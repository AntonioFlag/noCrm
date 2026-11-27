import json

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.config import Settings
from app.dolibarr import DolibarrClient
from app.main import create_app
from app.nocrm import NoCrmClient
from app.store import Store
from app.sync import SyncService

DOLI = "https://erp.test/api/index.php"
NOCRM = "https://acme.nocrm.io/api/v2"

TP = {
    "id": "42", "name": "Boulangerie Martin", "client": "2", "status": "1",
    "email": "contact@martin.fr", "phone": "0102030405", "address": "3 rue du Four",
    "zip": "75001", "town": "Paris", "country": "France", "tva_intra": "FR123", "idprof2": "12345678900012",
}
CONTACT = {"id": "7", "firstname": "Jeanne", "lastname": "Martin", "email": "jeanne@martin.fr", "poste": "Gérante"}


@pytest.fixture
def svc():
    s = Settings(
        nocrm_subdomain="acme", nocrm_api_key="k", dolibarr_url="https://erp.test", dolibarr_api_key="d",
        webhook_token="tok", poll_interval_seconds=0, db_path=":memory:", nocrm_default_user_id=5,
    )
    return SyncService(NoCrmClient("acme", "k"), DolibarrClient("https://erp.test", "d"), Store(":memory:"), s)


def mock_doli(tp=TP, contact=CONTACT, reps=()):
    respx.get(f"{DOLI}/thirdparties/42").respond(json=tp)
    respx.get(f"{DOLI}/contacts").respond(json=[contact] if contact else [])
    respx.get(f"{DOLI}/thirdparties/42/representatives").respond(json=list(reps))


@respx.mock
def test_creates_lead_then_skips_unchanged_then_updates(svc):
    mock_doli(reps=[{"email": "paul@acme.fr"}])
    respx.get(f"{NOCRM}/leads").respond(json=[])
    respx.get(f"{NOCRM}/users").respond(json=[{"id": 9}])
    create = respx.post(f"{NOCRM}/leads").respond(json={"id": 100})
    update = respx.put(f"{NOCRM}/leads/100").respond(json={"id": 100})

    assert svc.sync_thirdparty(42) == "created"
    body = json.loads(create.calls[0].request.content)
    assert body["title"] == "Boulangerie Martin"
    assert body["user_id"] == 9  # commercial Dolivold retrouvé dans noCRM
    assert body["tags"] == ["Dolivold", "prospect"]
    fields = {f["key"]: f["value"] for f in json.loads(update.calls[0].request.content)["fields"]}
    assert fields["Firstname"] == "Jeanne" and fields["Email"] == "jeanne@martin.fr"
    assert fields["Address"] == "3 rue du Four, 75001 Paris, France"
    assert fields["ID Dolivold"] == "42"
    # la clé API passe en en-tête, jamais dans l'URL
    assert create.calls[0].request.headers["X-API-KEY"] == "k" and "k" not in str(create.calls[0].request.url.params)

    assert svc.sync_thirdparty(42) == "unchanged"
    assert update.call_count == 1

    respx.get(f"{DOLI}/thirdparties/42").respond(json={**TP, "phone": "0999999999"})
    respx.get(f"{DOLI}/contacts").respond(json=[{**CONTACT, "phone_pro": None}])
    assert svc.sync_thirdparty(42) == "updated"
    assert create.call_count == 1 and update.call_count == 2


@respx.mock
def test_links_existing_lead_instead_of_duplicating(svc):
    mock_doli()
    respx.get(f"{NOCRM}/leads", params={"field_key": "ID Dolivold"}).respond(json=[{"id": 55}])
    create = respx.post(f"{NOCRM}/leads")
    respx.put(f"{NOCRM}/leads/55").respond(json={"id": 55})
    assert svc.sync_thirdparty(42) == "linked"
    assert not create.called
    assert svc.store.get(42)["lead_id"] == 55


@respx.mock
def test_skips_suppliers_and_closed(svc):
    mock_doli(tp={**TP, "client": "0"})
    assert svc.sync_thirdparty(42) == "skipped"
    respx.get(f"{DOLI}/thirdparties/42").respond(json={**TP, "status": "0"})
    assert svc.sync_thirdparty(42) == "skipped"


@respx.mock
def test_recreates_lead_deleted_in_nocrm(svc):
    mock_doli()
    svc.store.upsert(42, 100, "old")
    respx.put(f"{NOCRM}/leads/100").respond(404)
    respx.get(f"{NOCRM}/leads").respond(json=[])
    respx.post(f"{NOCRM}/leads").respond(json={"id": 101})
    respx.put(f"{NOCRM}/leads/101").respond(json={"id": 101})
    assert svc.sync_thirdparty(42) == "created"
    assert svc.store.get(42)["lead_id"] == 101


@respx.mock
def test_poll_picks_modified_thirdparties_and_contacts(svc):
    respx.get(f"{DOLI}/thirdparties").respond(json=[TP])
    respx.get(f"{DOLI}/contacts").mock(
        side_effect=lambda req: httpx.Response(
            200, json=[{"id": 1, "socid": 43}] if "sqlfilters" in req.url.params else [CONTACT]
        )
    )
    respx.get(f"{DOLI}/thirdparties/43").respond(json={**TP, "id": "43", "client": "4"})  # fournisseur
    respx.get(f"{DOLI}/thirdparties/42/representatives").respond(json=[])
    respx.get(f"{NOCRM}/leads").respond(json=[])
    respx.post(f"{NOCRM}/leads").respond(json={"id": 100})
    respx.put(f"{NOCRM}/leads/100").respond(json={"id": 100})
    assert svc.poll() == {"created": 1, "skipped": 1}
    assert svc.store.get_kv("watermark")


@respx.mock
def test_poll_keeps_watermark_on_error(svc):
    respx.get(f"{DOLI}/thirdparties").respond(json=[TP])
    respx.get(f"{DOLI}/contacts").respond(json=[])
    respx.get(f"{DOLI}/thirdparties/42/representatives").respond(json=[])
    respx.get(f"{NOCRM}/leads").respond(500)
    assert svc.poll() == {"error": 1}
    assert svc.store.get_kv("watermark") is None


@respx.mock
def test_webhook_requires_token_and_refetches(svc):
    mock_doli()
    respx.get(f"{NOCRM}/leads").respond(json=[])
    respx.post(f"{NOCRM}/leads").respond(json={"id": 100})
    respx.put(f"{NOCRM}/leads/100").respond(json={"id": 100})
    with TestClient(create_app(svc, start_poller=False)) as c:
        assert c.post("/webhooks/dolivold/wrong", json={"id": 42}).status_code == 404
        r = c.post("/webhooks/dolivold/tok", json={"triggercode": "COMPANY_MODIFY", "object": {"id": 42, "name": "faux"}})
        assert r.json() == {"socid": 42, "result": "created"}
        r = c.post("/webhooks/dolivold/tok", json={"triggercode": "CONTACT_MODIFY", "object": {"id": 7, "socid": 42}})
        assert r.json()["result"] == "unchanged"
