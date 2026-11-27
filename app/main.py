"""Service HTTP : synchro périodique Dolivold -> noCRM, plus un webhook optionnel
pour la synchro immédiate (module « Webhook » de Dolibarr).

Lancement : uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

import asyncio
import contextlib
import hmac
import logging

from fastapi import FastAPI, Header, HTTPException, Request

from .config import get_settings
from .dolibarr import DolibarrClient
from .nocrm import NoCrmClient
from .store import Store
from .sync import SyncService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("app")


def build_service(settings=None) -> SyncService:
    s = settings or get_settings()
    return SyncService(
        NoCrmClient(s.nocrm_subdomain, s.nocrm_api_key.get_secret_value()),
        DolibarrClient(s.dolibarr_url, s.dolibarr_api_key.get_secret_value()),
        Store(s.db_path),
        s,
    )


def create_app(service: SyncService | None = None, start_poller: bool = True) -> FastAPI:
    state: dict = {}

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        state["svc"] = service or build_service()
        state["lock"] = asyncio.Lock()
        task = None
        if start_poller and state["svc"].s.poll_interval_seconds > 0:
            task = asyncio.create_task(_poller(state))
        yield
        if task:
            task.cancel()

    app = FastAPI(title="Dolivold -> noCRM", lifespan=lifespan)

    def _svc(token: str) -> SyncService:
        svc: SyncService = state["svc"]
        if not hmac.compare_digest(token.encode(), svc.s.webhook_token.get_secret_value().encode()):
            raise HTTPException(404)
        return svc

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.post("/webhooks/dolivold/{token}")
    async def dolivold_webhook(token: str, request: Request):
        """Appelé par le module Webhook de Dolibarr (COMPANY_CREATE, COMPANY_MODIFY, CONTACT_*).
        Le contenu n'est pas pris pour argent comptant : seul l'id est lu, le tiers est relu via l'API."""
        svc = _svc(token)
        body = await request.json()
        obj = body.get("object") or body
        trigger = str(body.get("triggercode", ""))
        socid = obj.get("socid") if trigger.startswith("CONTACT") else obj.get("id", obj.get("socid"))
        if not socid:
            return {"ignored": trigger}
        async with state["lock"]:
            res = await asyncio.to_thread(svc.sync_thirdparty, int(socid))
        return {"socid": int(socid), "result": res}

    @app.post("/sync")
    async def manual_sync(x_webhook_token: str = Header(...)):
        svc = _svc(x_webhook_token)
        async with state["lock"]:
            return await asyncio.to_thread(svc.poll)

    @app.post("/sync/thirdparty/{socid}")
    async def manual_thirdparty(socid: int, x_webhook_token: str = Header(...)):
        svc = _svc(x_webhook_token)
        async with state["lock"]:
            return {"result": await asyncio.to_thread(svc.sync_thirdparty, socid)}

    return app


async def _poller(state: dict):
    svc: SyncService = state["svc"]
    while True:
        try:
            async with state["lock"]:
                stats = await asyncio.to_thread(svc.poll)
            log.info("synchro Dolivold -> noCRM : %s", stats)
        except Exception:
            log.exception("échec de la synchro périodique")
        await asyncio.sleep(svc.s.poll_interval_seconds)


app = create_app()
