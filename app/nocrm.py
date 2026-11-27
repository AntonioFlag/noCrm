"""Client minimal pour l'API REST v2 de noCRM.io (https://www.nocrm.io/api).

Quota noCRM : 2000 requêtes / jour / compte. Le service n'écrit que lorsqu'un tiers
a réellement changé (empreinte des données mémorisée).
"""

import httpx


class NoCrmClient:
    def __init__(self, subdomain: str, api_key: str, client: httpx.Client | None = None):
        self._api_key = api_key
        self.base_url = f"https://{subdomain}.nocrm.io/api/v2"
        self._http = client or httpx.Client(timeout=30)

    def _req(self, method: str, path: str, **kw):
        headers = {"X-API-KEY": self._api_key, "Accept": "application/json"}
        r = self._http.request(method, self.base_url + path, headers=headers, **kw)
        r.raise_for_status()
        return r.json() if r.content else None

    def create_lead(self, title: str, description: str, user_id: int | None, tags: list[str], step: str | None) -> dict:
        data = {"title": title, "description": description, "tags": tags}
        if user_id:
            data["user_id"] = user_id
        if step:
            data["step"] = step
        return self._req("POST", "/leads", json=data)

    def update_lead(self, lead_id: int, title: str, fields: dict[str, str]) -> dict:
        # noCRM refuse description + fields dans le même appel : on ne met à jour que les champs.
        payload = {"title": title, "fields": [{"key": k, "value": v} for k, v in fields.items()]}
        return self._req("PUT", f"/leads/{lead_id}", json=payload)

    def get_lead(self, lead_id: int) -> dict | None:
        try:
            return self._req("GET", f"/leads/{lead_id}")
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return None
            raise

    def find_lead(self, field_key: str | None = None, field_value: str | None = None, email: str | None = None) -> dict | None:
        params: dict = {"limit": 1}
        if field_key and field_value:
            params.update(field_key=field_key, field_value=field_value)
        elif email:
            params["email"] = email
        else:
            return None
        rows = self._req("GET", "/leads", params=params) or []
        return rows[0] if rows else None

    def find_user_id(self, email: str) -> int | None:
        rows = self._req("GET", "/users", params={"email": email}) or []
        return int(rows[0]["id"]) if rows else None

    def list_fields(self) -> list[dict]:
        return self._req("GET", "/fields") or []
