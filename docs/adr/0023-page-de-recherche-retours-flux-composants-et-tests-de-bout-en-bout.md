# 0023. Page de recherche : retours sur un classement, flux lu par `fetch`, composants maison, tests de bout en bout

- Statut : proposed
- Date : 2026-12-09
- Décideur(s) : mainteneur (étape S12 de la feuille de route)
- Précise : [ADR-0007](0007-frontend-nextjs.md) (frontend), [ADR-0018](0018-recherche-par-affirmation-api-en-flux-methode-limitation-conclusion-synthese.md) (flux), [ADR-0020](0020-contrat-openapi-versionne-et-evenements-du-flux-types.md) (contrat)

## Contexte

S12 construit la première page du site : choisir une personne, saisir une hypothèse, lire les colonnes « Pour » et
« Contre », la synthèse et la conclusion (ADR-0010). Six choix n'étaient pas fixés par les documents, ou s'écartent
de ce qu'ils annonçaient :

- le bouton « Ce classement me semble faux » écrit dans `stance_feedback`, table prête depuis la migration 0001 mais
  sans route, sans limite et sans purge (`docs/legal/retention.md` demandait la purge avant la première écriture) ;
- le prompt de S12 prévoyait `EventSource` pour lire le flux et shadcn/ui pour les composants ;
- il prévoyait un test Playwright « contre la pile Docker », alors que l'image de l'API ne contient pas les modèles
  (extra `ml`, absent de l'image jusqu'à S17) et que la CI ne paie aucun appel ;
- le critère « Lighthouse accessibilité ≥ 95 » n'a pas de contrôle automatique ;
- le navigateur doit joindre l'API, qui tourne sur une autre origine en développement.

## Options envisagées

**D1. Ce que le navigateur envoie pour un retour**

1. **`{query_id, passage_id, suggested_label, comment?}`, résolu par le serveur vers le classement** : la page ne
   connaît que ce qu'elle affiche ; le serveur vérifie que le passage appartient à la recherche et retrouve le
   classement sous la méthode de la recherche. Inconvénient : deux lectures de plus par retour.
2. Exposer l'identifiant du classement (`stance_judgment.id`) dans chaque carte : une lecture de moins, mais un
   identifiant interne de plus dans le contrat, et un retour possible sur un classement que la recherche n'a pas montré.

**D2. Limiter les abus sans compte utilisateur**

1. **Plafond par classement (50 retours), aucune donnée du client stockée** : pas d'empreinte IP de plus à purger ;
   un commentaire de 500 caractères au plus, sans caractère invisible, jamais renvoyé ni journalisé. Inconvénient :
   une seule personne peut remplir le plafond d'un classement.
2. Limite par client, avec l'empreinte IP hachée de `claim_query` : plus juste, mais une donnée personnelle de plus,
   une durée de conservation de plus, et le même travail à refaire avec les comptes (S15).
3. Aucune limite avant S15 : une table que n'importe qui peut remplir.

**D4. Lire le flux**

1. **`fetch` et un analyseur SSE écrit à la main** (`frontend/src/lib/sse.ts`, moins de cent lignes) : le code
   lit le statut et le corps `Problem` d'un refus (404, 409, 429 avec `Retry-After`, 503), et ferme le flux avec un
   `AbortSignal` quand la page est quittée.
2. `EventSource` : natif, mais il ne donne ni le statut ni le corps d'une réponse refusée, et il rouvre le flux tout
   seul après une coupure ; or chaque ouverture compte dans la limitation de débit (R07) et peut payer un classement.
3. Une bibliothèque (`@microsoft/fetch-event-source`, `eventsource-parser`) : une dépendance pour moins de cent lignes.

**D5. Composants**

1. **Tailwind seul et une liste déroulante écrite à la main** (modèle WAI-ARIA « combobox » à liste) : aucune
   dépendance d'exécution ajoutée ; quatre pages et une dizaine de composants ne demandent ni fenêtre modale ni menu.
2. shadcn/ui (Radix, `cmdk`) dès S12 : composants éprouvés, mais six à dix paquets pour un seul composant
   interactif, et un style à défaire.

**D6. Contre quoi tourne le test de bout en bout**

1. **Une API de test** (`backend/tests/e2e_server.py`) : la vraie application FastAPI, PostgreSQL en conteneur
   (testcontainers), toutes les migrations, la séance fictive des fixtures, des modèles factices (embedder par
   hachage, étiquettes et synthèse écrites d'avance). Playwright la démarre avec le site construit.
2. La pile Docker (`make up-full`) : plus proche de la production, mais sans modèles avant S17, et lente à
   construire en CI.
3. Simuler l'API dans le navigateur (`page.route`) : rapide, mais ne teste ni CORS, ni le flux, ni le contrat.

**D7. Contrôler l'accessibilité**

1. **axe dans le test Playwright** (`@axe-core/playwright`, règles WCAG 2.0 à 2.2, niveaux A et AA), bloquant en
   CI, **et Lighthouse lancé à la main** à la fin de l'étape.
2. Lighthouse CI : une dépendance et un Chrome de plus en CI pour un score qui repose sur les mêmes règles axe.

## Décision

D1.1, D2.1, D4.1, D5.1, D6.1 et D7.1.

- **Retours** : `POST /v1/stance-feedback` répond 204 sans corps ; 404 (recherche inconnue, ou passage hors de la
  recherche), 409 (passage sans classement sous la méthode de la recherche), 422 (étiquette inconnue, commentaire
  refusé), 429 sans `Retry-After` (plafond du classement atteint : attendre ne sert à rien). Le plafond se règle par
  `PAROLES_FEEDBACK_PER_LABEL_LIMIT`. Le compte et l'écriture se font sous un verrou du classement
  (`FOR NO KEY UPDATE`), qui ne gêne pas le classifieur. Le rôle de l'application peut lire et ajouter un retour,
  jamais le modifier ni le supprimer ; la purge supprime les retours de plus de 12 mois (migration 0020).
- **Page de résultat** : `/recherche/[id]` lit d'abord le résultat stocké (`GET /v1/claims/{id}`) et n'ouvre le
  flux que s'il reste un passage à classer ou si la synthèse manque. Un lien partagé d'une recherche terminée
  n'ouvre donc aucun flux. Un flux refusé laisse le résultat stocké à l'écran, avec un message.
- **Adresse de l'API** : le navigateur appelle l'API directement, à `NEXT_PUBLIC_API_URL` (fixée à la construction ;
  vide : la même origine que les pages, pour la production derrière le proxy).
- **« Signaler »** mène à une page d'attente (`/signaler`) jusqu'au formulaire de S15.
- **Lien vers la source** : sans horodatage, puisque le MVP n'a que des comptes rendus écrits (ADR-0011).

Preuves : sept tests Playwright (`frontend/tests/e2e/search.spec.ts`) dont le contrôle axe sur le formulaire, la
liste ouverte et le résultat avec contexte et retour ouverts ; Lighthouse 13.7.0, accessibilité 100 sur `/recherche`
et sur une page de résultat, mobile et bureau (9 décembre 2026, lancé à la main sur l'API de test).

## Conséquences

- Positives : aucune dépendance d'exécution ajoutée au frontend ; aucune donnée personnelle de plus (ni empreinte,
  ni identifiant de classement exposé) ; le parcours complet est testé en CI sans modèle ni appel payant ; une
  régression d'accessibilité casse la CI.
- Négatives / dettes :
  - shadcn/ui, annoncé par ADR-0007 et `docs/02-tech-study.md`, n'est pas installé ; la liste déroulante maison est
    à maintenir ;
  - le plafond par classement ne distingue pas les clients ;
  - les bornes de l'hypothèse (3 à 300 caractères) et du commentaire (500) sont écrites deux fois, dans l'API et
    dans le frontend ;
  - l'API de test (`create_app` avec des modèles factices) prépare elle-même sa base et son corpus : un changement
    des fixtures d'intégration qu'elle charge (`tests/conftest.py`, `tests/integration/conftest.py`) s'y reporte ;
  - Lighthouse reste un contrôle manuel.
- Suivi :
  - S15 (comptes, formulaire de signalement) : limite de retours par compte, puis revoir le plafond par classement ;
    remplacer la page d'attente `/signaler` ;
  - installer shadcn/ui quand une page demande une fenêtre modale, un menu ou un sélecteur de dates (S13 à S15) ;
  - S17 : quand l'image de l'API contient les modèles, ajouter un test de fumée contre la pile Docker ;
  - sources audio (après le MVP) : lien horodaté dans la carte de passage.
