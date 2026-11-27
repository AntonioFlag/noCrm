from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Nom des champs par défaut d'un compte noCRM (anglais). À adapter via NOCRM_FIELD_MAP.
DEFAULT_FIELD_MAP = {
    "firstname": "Firstname",
    "lastname": "Lastname",
    "email": "Email",
    "phone": "Phone",
    "mobile": "Mobile",
    "address": "Address",
    "url": "Web",
    "job": "Department",
    "vat": "VAT",
}


class Settings(BaseSettings):
    """Configuration lue depuis l'environnement (ou un fichier .env).
    Les clés API sont des SecretStr : elles n'apparaissent jamais dans les logs."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # noCRM.io
    nocrm_subdomain: str
    nocrm_api_key: SecretStr
    nocrm_default_user_id: int | None = None
    nocrm_default_step: str | None = None
    nocrm_erp_id_field: str | None = "ID Dolivold"
    nocrm_field_map: dict[str, str] = {}

    # Dolivold / Dolibarr
    dolibarr_url: str
    dolibarr_api_key: SecretStr

    # Règles
    sync_roles: str = "prospect,customer"
    assign_by_sales_rep: bool = True
    sync_start: str | None = None

    # Service
    webhook_token: SecretStr
    poll_interval_seconds: int = 300
    db_path: str = "./data/sync.sqlite3"

    @property
    def field_map(self) -> dict[str, str]:
        return {**DEFAULT_FIELD_MAP, **self.nocrm_field_map}

    @property
    def roles(self) -> set[str]:
        return {r.strip() for r in self.sync_roles.split(",") if r.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
