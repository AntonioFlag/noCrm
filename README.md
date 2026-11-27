# Dolivold → noCRM.io

Petit service qui envoie les **tiers de Dolivold (Dolibarr)** dans **noCRM.io** sous forme de leads.
Synchronisation à **sens unique** : rien n'est jamais écrit dans Dolivold.

## Ce qu'il fait

| Dans Dolivold | Dans noCRM |
|---|---|
| Nouveau tiers prospect et/ou client (actif) | Nouveau lead : titre = nom du tiers, champs (contact principal, e-mail, téléphones, adresse, site, TVA, SIRET…), tags `Dolivold` + `prospect`/`client`, lien vers la fiche Dolivold |
| Tiers ou contact modifié | Mise à jour du titre et des champs du lead (uniquement si quelque chose a changé) |
| Commercial affecté au tiers | Lead assigné à l'utilisateur noCRM ayant le même e-mail (à la création seulement) |
| Fournisseur seul, tiers clos | Ignoré |

Anti-doublons : avant de créer un lead, le service cherche un lead noCRM portant le même
« ID Dolivold », puis le même e-mail, et s'y rattache. Un lead supprimé dans noCRM est recréé
à la prochaine modification du tiers.

Déclenchement :
- **synchro périodique** (toutes les 5 min par défaut) des tiers et contacts modifiés ;
- **optionnel, temps réel** : module *Webhook* de Dolibarr qui appelle
  `POST https://<service>/webhooks/dolivold/<WEBHOOK_TOKEN>` sur `COMPANY_CREATE`,
  `COMPANY_MODIFY`, `CONTACT_CREATE`, `CONTACT_MODIFY`. Le contenu reçu n'est pas utilisé tel
  quel : le service relit le tiers via l'API.

Quota noCRM (2000 requêtes/jour) : 3 à 4 appels par nouveau tiers, 1 par tiers réellement modifié,
0 sinon.

## Mise en place

1. **Dolivold** : activer le module *API REST*, créer un utilisateur technique avec le droit de
   *lecture* des tiers et des contacts, et générer sa clé API.
2. **noCRM** : récupérer la clé API (Admin > Intégrations > API) et créer un champ de lead
   texte **`ID Dolivold`** (recommandé, pour éviter les doublons).
3. Copier `.env.example` en `.env` et le remplir. **Les clés ne vont que dans `.env`
   (ou dans les secrets de l'hébergeur), jamais dans le code ni dans Git.**
4. Vérifier : `pip install -r requirements.txt && python -m app.check`
   (liste les champs noCRM et signale ceux du mapping qui n'existent pas ; si vos champs
   sont en français, renseigner `NOCRM_FIELD_MAP`).
5. Lancer : `docker compose up -d` (ou `uvicorn app.main:app --port 8000`).

Pour envoyer aussi l'historique, mettre `SYNC_START=2024-01-01` (par exemple) avant le premier lancement.

## Appels manuels

```bash
curl -X POST -H "X-Webhook-Token: $WEBHOOK_TOKEN" https://<service>/sync                 # synchro complète maintenant
curl -X POST -H "X-Webhook-Token: $WEBHOOK_TOKEN" https://<service>/sync/thirdparty/42   # un tiers
```

## Tests

```bash
pip install -r requirements-dev.txt && pytest -q
```
