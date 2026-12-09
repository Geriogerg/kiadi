# 0020. Contrat d'API : document OpenAPI versionné, erreurs `Problem` et événements du flux typés

- Statut : accepted
- Date : 2026-12-08
- Décideur(s) : mainteneur

Complète ADR-0007 (frontend Next.js, types générés par openapi-typescript) et ADR-0018 (API en flux de la recherche par affirmation).

## Contexte
ADR-0007 prévoit un client TypeScript généré depuis le schéma OpenAPI du backend, sans logique métier côté frontend. La revue du 8 décembre 2026 (`docs/reviews/2026-12-backend.md`, constats M-12 et m-08) a montré que le document ne permettait pas encore de le générer utilement :
- le flux SSE de `GET /v1/claims/{id}/stream` était décrit comme un événement générique (`event` et `data` en chaîne) : openapi-typescript n'en tire qu'`unknown`, et `ProgressOut`, `DoneOut`, `ErrorOut` n'apparaissaient pas dans les composants ;
- les routes ne déclaraient que 200/202 et le 422 de FastAPI (`HTTPValidationError`, `application/json`), alors que l'API répond en `application/problem+json` avec un autre corps ;
- deux modèles `SourceOut` sortaient sous les noms `paroles__api__claims__SourceOut` et `paroles__api__statements__SourceOut` ; les identifiants d'opération étaient longs (`search_claim_v1_claims_search_post`) ;
- aucune cible `make gen-api`, et rien ne vérifiait que le client suive le code ;
- une erreur perdait `X-Robots-Tag: noindex`, un navigateur d'une autre origine ne pouvait pas lire `Retry-After`, et une exception dans le flux coupait la connexion sans événement.

Vérifié sur la version installée : FastAPI 0.165 écrit l'`itemSchema` (mot-clé d'OpenAPI 3.2) d'un flux SSE dans un document 3.1 ; openapi-typescript 7.13.0 ignore `itemSchema` (le contenu `text/event-stream` devient `unknown`).

## Options envisagées
1. **Mettre le nom de l'événement dans le JSON** (`data: {"event": "progress", "data": {…}}`) et laisser FastAPI typer le flux par l'annotation du générateur — aucune étape propre ; mais le format du flux change (plus de ligne `event:`, plus d'`addEventListener` par nom), et `itemSchema` reste ignoré par le générateur.
2. **Union nommée dans les composants, format du flux inchangé (retenue)** — un modèle par événement (`{event: Literal[…], data: Modèle}`), réunis en `ClaimStreamEvent` discriminée par `event` ; une petite étape (`api/openapi.py`, sous-classe de `FastAPI`) ajoute aux composants ce que FastAPI ne voit pas (`Problem`, l'union) et pointe l'`itemSchema` du flux vers l'union. Le frontend type ses événements par le composant. Inconvénient : une étape maison dans la génération du document, à surveiller aux mises à jour de FastAPI.
3. **Écrire le document à la main** — liberté totale ; mais il divergerait du code sans qu'aucun outil ne le voie, ce qu'ADR-0007 veut éviter.
4. **Un générateur de client complet** (fonctions d'appel, client SSE) — plus de code fourni ; mais du code d'exécution généré dans le frontend, une dépendance plus lourde, et ADR-0007 a retenu des types seuls.

## Décision
Option 2, avec :
- **un document versionné** : `docs/schemas/openapi.json`, exporté par `python -m paroles.api.contract` ; `make gen-api` l'exporte puis génère `frontend/src/lib/api/schema.d.ts` (openapi-typescript 7.13.0, épinglé, dépendance de développement du frontend). Deux contrôles : un test backend compare le document au code, la CI régénère le client et échoue à la moindre différence ; un test de types (`frontend/tests/unit/api-contract.test.ts`, vérifié par `tsc`) exige un type propre, jamais `any`, pour chaque événement et pour `Problem` ;
- **les erreurs** : un modèle `Problem` (RFC 9457) qui construit tous les corps d'erreur, déclaré route par route avec les seuls statuts que la route peut rendre (409 seulement là où la méthode peut avoir changé) ; `X-Robots-Tag: noindex` sur toute erreur ; `retry_after_s` dans le corps d'un 429 ; CORS expose `Retry-After`, `X-Method-Version` et `Location` ;
- **le flux** : format inchangé (nom sur la ligne `event:`, JSON sur la ligne `data:`, `null` pour une conclusion absente) ; le flux construit chaque événement depuis l'union, donc ce qui part est ce qui est déclaré ; toute exception imprévue termine le flux par `error{code: "internal"}`, sans son texte ;
- **des noms courts** : identifiant d'opération = nom de la fonction ; un seul `SourceOut` (celui d'une prise de parole), la carte d'un passage a son `PassageSourceOut`, qui porte la licence de la source ; codes de raison en listes fermées (`Literal`).

## Conséquences
- Positives :
  - le frontend (S12) reçoit un type par événement et par erreur, sans rien écrire à la main ;
  - un changement d'API non exporté, ou un client non régénéré, fait échouer un test ou la CI ;
  - les erreurs ne sont plus indexables et restent lisibles depuis le frontend ;
  - une panne imprévue du flux laisse au client ce qu'il a déjà reçu et une raison lisible.
- Négatives / dettes :
  - l'étape `ContractApp` dépend de la façon dont FastAPI décrit un flux : une mise à jour qui la change fera échouer le test du document (c'est voulu) ;
  - le document se dit OpenAPI 3.1 mais contient `itemSchema` (3.2), comme FastAPI l'écrit déjà ; un outil strict 3.1 peut l'ignorer ;
  - la variante de l'union décrit `data` une fois lu comme JSON, pas la chaîne transmise ; la description de `ClaimStreamEvent` le dit ;
  - le document contient la version du paquet : chaque changement de version demande `make gen-api` ;
  - une erreur 500 n'a toujours pas d'en-têtes CORS : Starlette la produit hors du middleware CORS (à traiter avant la mise en ligne, avec R14 ou R15).
- Suivi (conditions pour réviser cette décision) :
  - si openapi-typescript lit un jour `itemSchema`, vérifier que le type de la réponse du flux devient l'union, et simplifier ;
  - si FastAPI passe à OpenAPI 3.2, revoir l'étape `ContractApp` ;
  - si le frontend a besoin d'un client d'appel (et pas seulement de types), rouvrir ADR-0007.
