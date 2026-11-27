"""Synchronisation à sens unique : tiers Dolivold (Dolibarr) -> leads noCRM.io.

Pour chaque tiers prospect et/ou client (selon SYNC_ROLES), actif :
- s'il n'a pas encore de lead : on cherche un lead existant (champ « ID Dolivold »,
  puis e-mail) pour éviter les doublons, sinon on crée le lead ;
- s'il en a un : on met à jour titre et champs, uniquement si les données ont changé.
Le commercial noCRM n'est fixé qu'à la création (le réassigner dans noCRM est respecté).
Rien n'est jamais écrit dans Dolivold.
"""

import hashlib
import json
import logging
import time
from datetime import datetime, timezone

import httpx

from .dolibarr import DolibarrClient, roles_of
from .nocrm import NoCrmClient
from .store import Store

log = logging.getLogger("sync")

# Marge de recouvrement de la fenêtre de synchro : couvre tout décalage de fuseau
# horaire du serveur Dolibarr. Les tiers inchangés ne coûtent aucun appel noCRM.
OVERLAP_SECONDS = 24 * 3600
ROLE_TAGS = {"prospect": "prospect", "customer": "client"}


def _s(v) -> str:
    return str(v).strip() if v not in (None, "", False) else ""


class SyncService:
    def __init__(self, nocrm: NoCrmClient, doli: DolibarrClient, store: Store, settings):
        self.nocrm, self.doli, self.store, self.s = nocrm, doli, store, settings
        self._user_cache: dict[str, int | None] = {}

    # ------------------------------------------------------------ mapping
    def build_lead(self, tp: dict, contact: dict | None) -> tuple[str, dict[str, str], list[str]]:
        fm = self.s.field_map
        c = contact or {}
        address = ", ".join(
            p for p in (_s(tp.get("address")).replace("\n", " "), " ".join(filter(None, (_s(tp.get("zip")), _s(tp.get("town"))))), _s(tp.get("country"))) if p
        )
        values = {
            "firstname": _s(c.get("firstname")),
            "lastname": _s(c.get("lastname")),
            "email": _s(c.get("email")) or _s(tp.get("email")),
            "phone": _s(c.get("phone_pro")) or _s(tp.get("phone")),
            "mobile": _s(c.get("phone_mobile")),
            "address": address,
            "url": _s(tp.get("url")),
            "job": _s(c.get("poste")),
            "vat": _s(tp.get("tva_intra")),
            "siret": _s(tp.get("idprof2")),
            "company": _s(tp.get("name")),
            "code_client": _s(tp.get("code_client")),
        }
        fields = {fm[k]: v for k, v in values.items() if v and k in fm}
        if self.s.nocrm_erp_id_field:
            fields[self.s.nocrm_erp_id_field] = str(tp["id"])
        tags = ["Dolivold"] + sorted(ROLE_TAGS[r] for r in roles_of(tp))
        return _s(tp.get("name")) or f"Tiers Dolivold {tp['id']}", fields, tags

    # ------------------------------------------------------------ un tiers
    def sync_thirdparty(self, socid: int, tp: dict | None = None) -> str:
        """Retourne 'created', 'updated', 'linked', 'unchanged' ou 'skipped'."""
        tp = tp or self.doli.get_thirdparty(socid)
        if not tp:
            return "skipped"
        if str(tp.get("status", "1")) == "0" or not (roles_of(tp) & self.s.roles):
            return "skipped"

        contact = self.doli.main_contact(socid)
        title, fields, tags = self.build_lead(tp, contact)
        digest = hashlib.sha256(json.dumps([title, fields], sort_keys=True).encode()).hexdigest()

        mapping = self.store.get(socid)
        if mapping and mapping["data_hash"] == digest:
            return "unchanged"

        if mapping:
            try:
                self.nocrm.update_lead(mapping["lead_id"], title, fields)
                self.store.upsert(socid, mapping["lead_id"], digest)
                return "updated"
            except httpx.HTTPStatusError as e:
                if e.response.status_code != 404:
                    raise
                log.info("lead %s supprimé dans noCRM, recréation pour le tiers %s", mapping["lead_id"], socid)
                self.store.delete(socid)

        existing = None
        if self.s.nocrm_erp_id_field:
            existing = self.nocrm.find_lead(field_key=self.s.nocrm_erp_id_field, field_value=str(socid))
        email = fields.get(self.s.field_map.get("email", ""), "")
        if not existing and email:
            existing = self.nocrm.find_lead(email=email)
        if existing:
            self.nocrm.update_lead(int(existing["id"]), title, fields)
            self.store.upsert(socid, int(existing["id"]), digest)
            return "linked"

        description = "\n".join(f"{k}: {v}" for k, v in fields.items())
        description += f"\n---\nFiche Dolivold : {self.doli.thirdparty_url(socid)}"
        lead = self.nocrm.create_lead(title, description, self._assignee(socid), tags, self.s.nocrm_default_step)
        lead_id = int(lead["id"])
        self.nocrm.update_lead(lead_id, title, fields)  # garantit les champs personnalisés
        self.store.upsert(socid, lead_id, digest)
        log.info("tiers %s -> nouveau lead noCRM %s", socid, lead_id)
        return "created"

    def _assignee(self, socid: int) -> int | None:
        if self.s.assign_by_sales_rep:
            for email in self.doli.sales_rep_emails(socid):
                key = email.lower()
                if key not in self._user_cache:
                    self._user_cache[key] = self.nocrm.find_user_id(email)
                if self._user_cache[key]:
                    return self._user_cache[key]
        return self.s.nocrm_default_user_id

    # ------------------------------------------------------------ synchro périodique
    def poll(self) -> dict[str, int]:
        started = time.time()
        wm = self.store.get_kv("watermark")
        if wm:
            base = float(wm)
        elif self.s.sync_start:
            base = datetime.fromisoformat(self.s.sync_start).replace(tzinfo=timezone.utc).timestamp() + OVERLAP_SECONDS
        else:
            base = started
        since = datetime.fromtimestamp(base - OVERLAP_SECONDS, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

        todo: dict[int, dict | None] = {int(tp["id"]): tp for tp in self.doli.thirdparties_modified_since(since)}
        for c in self.doli.contacts_modified_since(since):
            if c.get("socid"):
                todo.setdefault(int(c["socid"]), None)

        stats: dict[str, int] = {}
        errors = 0
        for socid, tp in todo.items():
            try:
                res = self.sync_thirdparty(socid, tp)
            except Exception:
                log.exception("échec de synchro du tiers %s", socid)
                res, errors = "error", errors + 1
            stats[res] = stats.get(res, 0) + 1
        if not errors:  # en cas d'erreur, la fenêtre sera rejouée au prochain passage
            self.store.set_kv("watermark", str(started))
        return stats
