"""Vérifie la configuration : connexion aux deux API et correspondance des champs.

Usage : python -m app.check
"""

from .main import build_service


def main() -> None:
    svc = build_service()
    print("noCRM : champs du compte")
    names = {f["name"] for f in svc.nocrm.list_fields()}
    for n in sorted(names):
        print("  -", n)
    wanted = set(svc.s.field_map.values()) | ({svc.s.nocrm_erp_id_field} if svc.s.nocrm_erp_id_field else set())
    missing = sorted(wanted - names)
    if missing:
        print("\nChamps attendus absents dans noCRM (à créer ou à renommer dans NOCRM_FIELD_MAP) :")
        for n in missing:
            print("  !", n)

    print("\nDolivold : lecture des tiers…", end=" ")
    rows = svc.doli._get("/thirdparties", limit=1) or []
    print("OK" if rows else "aucun tiers lisible (droits de l'utilisateur API ?)")


if __name__ == "__main__":
    main()
