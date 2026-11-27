"""Client minimal (lecture seule) pour l'API REST de Dolibarr (Dolivold).

Prérequis côté Dolivold : module « API REST » activé et un utilisateur technique
avec une clé API et le droit de lecture sur les tiers et les contacts.
"""

import httpx

# Champ `client` d'un tiers Dolibarr
CLIENT_NONE, CLIENT_CUSTOMER, CLIENT_PROSPECT, CLIENT_BOTH = 0, 1, 2, 3


def roles_of(thirdparty: dict) -> set[str]:
    code = int(thirdparty.get("client") or 0)
    roles = set()
    if code in (CLIENT_CUSTOMER, CLIENT_BOTH):
        roles.add("customer")
    if code in (CLIENT_PROSPECT, CLIENT_BOTH):
        roles.add("prospect")
    return roles


class DolibarrClient:
    PAGE = 100

    def __init__(self, base_url: str, api_key: str, client: httpx.Client | None = None):
        self.web_url = base_url.rstrip("/")
        self.api_url = self.web_url + "/api/index.php"
        self._api_key = api_key
        self._http = client or httpx.Client(timeout=30)

    def _get(self, path: str, **params):
        r = self._http.get(self.api_url + path, params=params, headers={"DOLAPIKEY": self._api_key, "Accept": "application/json"})
        if r.status_code == 404:
            return None  # Dolibarr renvoie 404 pour une liste vide ou un objet absent
        r.raise_for_status()
        return r.json()

    def _list(self, path: str, **params) -> list[dict]:
        out, page = [], 0
        while True:
            rows = self._get(path, limit=self.PAGE, page=page, **params) or []
            out.extend(rows)
            if len(rows) < self.PAGE:
                return out
            page += 1

    def thirdparties_modified_since(self, since: str) -> list[dict]:
        """`since` au format 'AAAA-MM-JJ HH:MM:SS' (heure du serveur Dolibarr)."""
        return self._list("/thirdparties", sortfield="t.tms", sortorder="ASC", sqlfilters=f"(t.tms:>=:'{since}')")

    def contacts_modified_since(self, since: str) -> list[dict]:
        return self._list("/contacts", sortfield="t.tms", sortorder="ASC", sqlfilters=f"(t.tms:>=:'{since}')")

    def get_thirdparty(self, socid: int) -> dict | None:
        return self._get(f"/thirdparties/{socid}")

    def main_contact(self, socid: int) -> dict | None:
        rows = self._get("/contacts", thirdparty_ids=socid, sortfield="t.rowid", sortorder="ASC", limit=1)
        return rows[0] if rows else None

    def sales_rep_emails(self, socid: int) -> list[str]:
        rows = self._get(f"/thirdparties/{socid}/representatives") or []
        return [r["email"] for r in rows if r.get("email")]

    def thirdparty_url(self, socid: int) -> str:
        return f"{self.web_url}/societe/card.php?socid={socid}"
