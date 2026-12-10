# 0028. Observabilité, coûts et sécurité : erreurs vers GlitchTip sans collecte, traces Langfuse sans texte, en-têtes posés par les applications (S16)

- Statut : proposed
- Date : 2026-12-10
- Décideur(s) : mainteneur (étape S16 de la feuille de route ; plan et quatre recommandations approuvés le 2026-12-10)
- Précise : [ADR-0017](0017-classification-de-position-mistral-small-4-prompt-v2-nli-en-evaluation.md) (Langfuse reporté à S16, table `llm_usage`), [ADR-0018](0018-recherche-par-affirmation-api-en-flux-methode-limitation-conclusion-synthese.md) (limitation de débit par client), [ADR-0027](0027-signalements-moderation-et-droit-de-reponse.md) (clé `PAROLES_PII_KEY`, une seule clé jusqu'ici)

## Contexte

Avant la mise en ligne, une personne seule doit pouvoir répondre à trois questions sans lire les journaux à la main :
qu'est-ce qui a cassé, combien coûtent les appels au modèle, et le site résiste-t-il aux attaques courantes d'un
navigateur. Critères d'acceptation de S16 : une erreur volontaire apparaît dans GlitchTip avec l'identifiant de
requête ; un budget LLM simulé à 80 % déclenche l'alerte ; Mozilla Observatory donne au moins B+.

Constats au départ :

- les journaux structlog portent déjà un identifiant de requête et ne contiennent ni adresse ni hypothèse (R14) ;
- chaque appel payé au modèle écrit déjà une ligne dans `llm_usage` (ADR-0017) : le coût est connu, rien ne le lit ;
- aucune erreur ne quitte les journaux ; aucune trace des appels au modèle ; aucun en-tête de sécurité, ni sur l'API ni
  sur le site ;
- l'ancienne API d'ingestion de Langfuse Cloud est refusée depuis le 16 novembre 2026 ;
- `cacheComponents` (Next 16) est activé sur le site : les pages sont en partie rendues à la construction.

Contraintes :

- une hypothèse de recherche peut révéler une opinion politique : elle ne doit pas partir chez un tiers ;
- le nom, l'adresse e-mail et le texte de l'auteur d'un signalement ne sont jamais journalisés (ADR-0027) ; une erreur
  envoyée à un service d'erreurs ne doit pas les contenir non plus ;
- pas de nouvelle dépendance sans justification ; pas de second magasin de données (pas de Redis) ;
- les tests n'appellent aucun service réel.

## Options envisagées

### Erreurs

1. **`sentry_sdk.init()` et ses intégrations** — quelques lignes ; mais l'intégration ASGI joint à chaque erreur
   l'adresse de la requête, ses en-têtes, sa chaîne de requête, et les variables locales des piles d'appel, où se
   trouvent l'hypothèse ou le corps d'un signalement. Il faudrait tout retirer après coup, et une mise à jour du SDK
   peut ajouter une collecte.
2. **Un `sentry_sdk.Client` seul, sans `init`, appelé par notre intergiciel** (retenue) — aucune intégration, toutes les
   catégories de collecte coupées, et une liste blanche (`before_send`) des champs qui partent : type et message de
   l'exception, pile sans la valeur des variables, version, environnement, identifiant de requête, soit ce que les
   journaux contiennent déjà. Ce qui n'est pas dans la liste ne part pas, même si le SDK change. Inconvénients : pas de
   fil d'Ariane, pas de contexte de requête (l'identifiant de requête renvoie aux journaux) ; le message d'une
   exception part tel quel, comme dans les journaux : la règle « jamais de donnée personnelle dans un message d'erreur »
   (R14, ADR-0027) vaut donc aussi pour GlitchTip.
3. **Écrire le protocole Sentry à la main** — pas de dépendance ; mais il faut refaire l'enveloppe, la file d'envoi et
   la lecture des piles.

### Traces des appels au modèle

1. **SDK Langfuse** — l'API la plus simple ; mais il tire OpenTelemetry et une dizaine de paquets, et il est fait pour
   envoyer les messages et les réponses, ce que nous ne voulons pas.
2. **OTLP/HTTP en JSON, écrit par `httpx`** (retenue) — aucune dépendance (`httpx` est déjà là) ; l'adaptateur construit
   lui-même le peu qu'il envoie : modèle, version du prompt, jetons, durée, issue, coût en euros, identifiant de
   requête. **Aucun texte** : ni hypothèse, ni passage, ni réponse du modèle. Inconvénient : nous suivons nous-mêmes le
   format d'ingestion de Langfuse.
3. **Ne rien envoyer : `llm_usage` et les journaux suffisent** — le coût est déjà en base ; mais on ne voit pas les
   appels d'une même recherche ensemble, ni leur durée.

### Mesures

1. **`prometheus-client`, `GET /metrics` derrière un jeton** (retenue) — format standard ; compteur et durée des
   requêtes par méthode, route et statut. Sans jeton réglé, la route répond 404.
2. **Écrire le format d'exposition à la main** — possible pour deux mesures ; mais les histogrammes et l'échappement
   des étiquettes sont faciles à mal faire.

### En-têtes de sécurité

1. **Tout dans Caddy** — un seul endroit ; mais la politique de contenu (CSP) dépend de l'application (adresse de
   l'API, mode développement), et rien ne la teste avant le déploiement.
2. **Chaque application pose les siens ; Caddy n'ajoute que HSTS et la limite du corps** (retenue) — les en-têtes sont
   testés avec l'application (tests unitaires et de bout en bout) et valent aussi en local. HSTS reste au proxy : c'est
   lui qui termine TLS.

### Politique de contenu du site

1. **Nonce par requête** — interdit tout script en ligne non signé ; mais un nonce demande un rendu dynamique de chaque
   page, incompatible avec `cacheComponents`.
2. **Politique statique, `script-src 'self' 'unsafe-inline'`** (retenue) — compatible avec les pages rendues à la
   construction. Les scripts en ligne restent permis (Next en écrit pour l'hydratation) ; tout le reste est fermé :
   aucune origine tierce, `style-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`, `base-uri 'self'`,
   `form-action 'self'`, connexions vers le site et l'API seulement.
3. **Empreintes (`sha256-…`) des scripts en ligne** — stricte et statique ; mais Next n'en produit pas pour les pages
   rendues à la construction ⚠️ (fonction expérimentale, non essayée ici).

### Alerte de budget

1. **Vérifier à chaque appel au modèle** — immédiat ; mais ajoute une lecture et un envoi d'e-mail sur le chemin d'une
   recherche.
2. **Une commande, `paroles ops budget-alert`, à lancer chaque jour** (retenue) — hors du chemin des requêtes ; elle
   lit `llm_usage`, envoie un e-mail à partir de 80 % du budget du mois et l'inscrit au journal d'audit, ce qui
   empêche un second envoi le même mois. Inconvénient : l'alerte a jusqu'à un jour de retard ; le budget lui-même
   reste appliqué à chaque appel (ADR-0017).

### Recherches simultanées d'un même client

1. **Compteur en base ou verrou consultatif** — juste entre plusieurs processus ; mais une écriture de plus par flux,
   et un compteur à nettoyer après un arrêt brutal.
2. **Compteur en mémoire du processus** (retenue) — rien à nettoyer : une place est rendue quand le flux finit ou que
   le client part. Inconvénient : chaque processus compte les siens.

## Décision

1. **Erreurs** : `sentry-sdk` (3.1.0) utilisé comme simple client vers GlitchTip (`PAROLES_SENTRY_DSN` ; sans
   adresse, rien n'est envoyé). Seules les erreurs non prévues partent (pas les 4xx ni les 5xx que l'API répond
   elle-même), avec l'identifiant de requête en étiquette `request_id`.
2. **Traces** : chaque appel à Mistral de l'API (position, synthèse) est envoyé à Langfuse Cloud UE par OTLP/HTTP,
   hors du chemin de la requête, sans texte. Les appels d'une même requête partagent une trace. Une panne de Langfuse
   n'atteint jamais la recherche. Sans `PAROLES_LANGFUSE_SECRET_KEY` et `PAROLES_LANGFUSE_PROJECT_ID`, rien n'est
   envoyé.
3. **Mesures** : `prometheus-client` (0.26.0), `GET /metrics` derrière `PAROLES_METRICS_TOKEN`, hors du contrat
   OpenAPI ; le proxy ne la sert pas au public.
4. **Coûts** : `paroles ops costs [--month AAAA-MM]` lit `llm_usage` (par jour, usage et modèle) ;
   `paroles ops budget-alert` envoie l'alerte à 80 % à `PAROLES_ALERT_EMAIL`, exigée en production.
5. **En-têtes** : l'API pose `nosniff`, `Referrer-Policy: no-referrer` et une politique `default-src 'none'` sur chaque
   réponse ; le site pose sa politique statique et les autres en-têtes dans `next.config.ts` ; `deploy/security.caddy`
   ajoute HSTS (deux ans), la limite du corps et le refus de `/metrics`.
6. **Garde-fous** : corps de requête limité à 128 Kio par l'API et par le proxy ; CORS réduit aux méthodes et aux
   en-têtes que le site utilise, origines en https exigées en production ; documentation interactive coupée en
   production ; images sans utilisateur root (test) ; audit des deux fichiers de verrouillage à chaque poussée, non
   bloquant pour l'instant.
7. **Clé des adresses** : `PAROLES_PII_OLD_KEYS` garde les anciennes clés lisibles ; `paroles ops rotate-pii-key`
   réécrit chaque adresse sous la clé courante.
8. **Recherches simultanées** : deux flux ouverts au plus par client et par processus
   (`PAROLES_CLAIM_CONCURRENT_STREAMS`) ; au-delà, 429 avec un délai de quelques secondes, sans compter dans la limite
   horaire.

Deux nouvelles dépendances, justifiées ci-dessus : `sentry-sdk` et `prometheus-client`.

## Conséquences

- Positives :
  - une erreur de production est vue sans lire les journaux, et son identifiant de requête mène aux lignes de journal
    (`test_error_tracking.py::test_an_unhandled_error_is_reported_with_its_request_id`) ;
  - ce qui part chez GlitchTip et chez Langfuse est borné par du code testé
    (`test_a_reported_error_holds_nothing_of_the_request_or_its_sender`,
    `test_llm_tracing.py::test_a_trace_holds_no_text_of_the_exchange`) ;
  - l'alerte de budget est testée de bout en bout sur une vraie base
    (`test_llm_costs.py::test_a_budget_spent_at_80_percent_sends_one_alert`) ;
  - les en-têtes du site sont vérifiés sur le site construit, et aucune page ne viole sa propre politique
    (`frontend/tests/e2e/security-headers.spec.ts`) ; ceux du proxy le sont sur un vrai Caddy
    (`backend/tests/integration/test_deploy.py`).
- Négatives / dettes :
  - ⚠️ **non vérifié sur un vrai compte** : l'authentification de l'ingestion OTLP de Langfuse et le nom des clés de
    `usage_details` viennent de sa documentation ; la recherche par étiquette dans GlitchTip aussi. À vérifier à S17,
    avec le critère « une erreur volontaire apparaît dans GlitchTip » ;
  - ⚠️ **note de Mozilla Observatory non mesurée** : elle demande un site en https sur un nom public (S17). `'unsafe-inline'`
    dans `script-src` coûte des points ; l'estimation reste au-dessus de B+ (80 à 84), mais le barème par test n'a pas
    été vérifié ;
  - les scripts en ligne restent permis : une injection de HTML dans une page pourrait exécuter un script. Le site
    n'affiche aucun HTML venu d'un tiers (React échappe le texte ; les pages Markdown sont les nôtres) ;
  - les commandes hors de l'API (`paroles eval`, `paroles topics assign --arbitrate`) ne sont pas tracées dans
    Langfuse ; leur coût est bien dans `llm_usage` ;
  - les compteurs en mémoire (mesures, flux ouverts) valent par processus ; les lecteurs derrière une même adresse
    partagent les deux places ;
  - l'alerte et la purge ne servent que si elles sont lancées chaque jour (S17) ;
  - `uv audit` est une commande expérimentale d'uv ; elle peut changer.
- Suivi (conditions pour réviser cette décision) :
  - Next sait signer les scripts des pages rendues à la construction : retirer `'unsafe-inline'` ;
  - plusieurs processus de l'API : déplacer le compteur des flux ouverts (et relire les mesures par processus) ;
  - l'audit des dépendances devient bloquant avant la mise en ligne publique ;
  - un besoin de lire les messages envoyés au modèle pour déboguer : ne pas l'ajouter aux traces sans une décision sur
    la confidentialité des hypothèses.
