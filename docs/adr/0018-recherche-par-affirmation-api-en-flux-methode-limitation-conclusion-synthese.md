# 0018. Recherche par affirmation : API en flux, méthode enregistrée, limitation de débit, conclusion et synthèse (S11)

- Statut : proposed
- Date : 2026-12-08
- Décideur(s) : mainteneur

## Contexte
L'étape S11 (`docs/05-roadmap.md`) ouvre la recherche par affirmation : une personne, une hypothèse, et en retour des passages classés « pour », « contre » ou « nuancé », une conclusion chiffrée et une synthèse (ADR-0010). Les briques existent : la recherche hybride et le reranker (S07, S09, ADR-0013, ADR-0016), le classement de la position avec son cache, son journal des coûts et son plafond mensuel (S10, ADR-0017).

Contraintes :
- tout ce qui est affiché repose sur des sources : la conclusion est calculée par le code, la synthèse ne cite que des passages affichés, mot pour mot (principe 2, ADR-0010) ;
- un lien de partage doit montrer ce que la recherche a montré, et rien qu'une recherche par défaut ne montrerait plus (principe 4, ADR-0009) ;
- un seul mainteneur, PostgreSQL comme seul stockage (ADR-0002) : pas de Redis ;
- l'API ne doit pas importer les adaptateurs ML (contrat import-linter) ;
- au 8 décembre 2026, pas de clé Mistral : rien n'a été appelé pour de vrai.

Preuves :
- conclusion sur des cas calculés à la main, égalité, arrondi et minimum compris : `backend/tests/unit/domain/test_conclusion.py` ;
- vérification des renvois et des citations de la synthèse, y compris par propriété : `backend/tests/unit/domain/test_summary.py` ;
- cas d'usage (ordre des événements, envoi lot par lot, cache, budget, plancher de confiance, statistiques, méthode changée, limitation de débit, lien de partage) : `backend/tests/unit/test_search_claim.py`, `backend/tests/unit/test_write_summary.py` ;
- API de bout en bout, en SSE, sous le rôle applicatif : `backend/tests/integration/test_api_claims.py` ; le second appel identique sort du cache en 0,30 s pour les deux recherches et leurs flux réunis, sans appel au classifieur (`test_a_second_identical_search_comes_from_the_cache_in_under_500_ms`, machine du mainteneur) ;
- stockage, cascade et verrou par client : `backend/tests/integration/test_claims_storage.py` ;
- prompt et rédacteur Mistral, sur un transport simulé : `backend/tests/unit/test_summary_prompt.py`, `backend/tests/unit/test_mistral_summary.py` ;
- ⚠️ latence non mesurée (premier résultat en moins de 4 s, tout en moins de 15 s) : ni VPS (S17) ni clé Mistral ; l'événement de journal `claim_streamed` (`first_result_ms`, `total_ms`) servira à la mesure ;
- ⚠️ qualité de la synthèse non mesurée : aucun jeu d'évaluation de synthèse.

## Options envisagées
**Découpage de l'API**
1. **Un seul `POST` qui répond en flux** : un aller-retour de moins, mais un flux qu'on ne peut pas rouvrir (reconnexion, partage) et une validation qui arrive après le début de la réponse.
2. **`POST` qui enregistre la recherche et ses passages, puis `GET …/stream` qui classe, et `GET /v1/claims/{id}` qui relit le stockage** : le `POST` fait tout ce qui peut échouer vite (validation, limitation de débit, recherche des passages) et répond 202 ; le flux ne fait que classer ; le lien de partage relit ce qui est stocké. Un aller-retour de plus.

**Limitation de débit par adresse IP**
1. **slowapi** (compteurs en mémoire ou Redis) : une dépendance de plus, des compteurs perdus au redémarrage, et Redis exclu par ADR-0002.
2. **Compter les `claim_query` du client dans une fenêtre glissante**, sous un verrou consultatif PostgreSQL (`pg_advisory_xact_lock`) pris le temps de recompter et d'enregistrer : aucune dépendance ni table de plus. L'index (`client_fingerprint_hash`, `created_at`) sert le comptage. Une ligne par recherche existe déjà pour le partage.

**Méthode d'une recherche enregistrée**
1. **Toujours la méthode courante** : un flux rouvert après un changement de modèle mélangerait deux méthodes.
2. **La méthode enregistrée avec la recherche** (`MethodVersion` : embedder, reranker, nombre de passages, classifieur, plancher de confiance, minimum de la conclusion, rédacteur, versions de la recherche et de la formule) : le flux d'une recherche faite sous une autre méthode est refusé (409) ; le lien de partage relit les jugements sous la clé de la méthode enregistrée.

**Sans clé Mistral**
1. **Refuser la recherche (503)** : rien d'utilisable tant que la clé manque.
2. **Envoyer les passages « non classés »** (raison `unavailable`), sans conclusion ni synthèse : la recherche hybride reste utilisable et l'interface se construit dès maintenant.

## Décision
- **API** : option 2.
  - `POST /v1/claims/search` → 202 `{query_id, stream_url, result_url, method_version}`, avec `Location` et `X-Method-Version`.
  - `GET /v1/claims/{id}/stream` en SSE (`fastapi.sse`) : `passage_classified` par lots de 5, `progress` après chaque lot, puis `conclusion`, `summary` et `done` ; `error` si le fournisseur refuse toute requête. Un 404 (recherche inconnue) ou un 409 (méthode changée) est rendu avant le début du flux.
  - `GET /v1/claims/{id}` relit le résultat stocké, sans rien classer ; un passage sans jugement stocké y est `pending`.
  - Toutes les réponses portent `X-Robots-Tag: noindex` et `X-Method-Version`. L'identifiant est un UUID v4, donc impossible à deviner.
- **Hypothèse** : de 3 à 300 caractères une fois normalisée (`PAROLES_HYPOTHESIS_MAX_CHARS`), sinon 422. Le texte saisi n'est jamais renvoyé dans une erreur.
- **Limitation de débit** : option 2, 30 recherches par heure et par adresse par défaut (`PAROLES_CLAIM_RATE_LIMIT`, `PAROLES_CLAIM_RATE_WINDOW_S`).
  - Le compte se fait une première fois sans verrou avant la recherche, pour qu'un client limité ne coûte aucun calcul, puis une seconde fois sous le verrou du client avant l'enregistrement.
  - Au-delà de la limite : 429, avec `Retry-After` au moment où la plus ancienne recherche de la fenêtre en sort.
  - Seule une empreinte HMAC-SHA256 de l'adresse est gardée, avec une clé de configuration (`PAROLES_FINGERPRINT_SALT`, sinon une clé aléatoire par processus).
  - Amendement (R14, 9 décembre 2026, constat M-14) : un client IPv6 dispose d'un /64 entier et en tire une adresse à volonté ; il est donc compté par son préfixe /64, un client IPv4 par son adresse (une adresse IPv4 écrite en IPv6, `::ffff:…`, compte comme l'IPv4). Le prix : les clients d'un même /64 (un foyer, parfois un petit réseau) partagent leur compteur. En production (`PAROLES_ENV=prod`), la clé est obligatoire : une clé aléatoire par processus remettrait les compteurs à zéro à chaque redémarrage et différerait d'un processus à l'autre.
- **Méthode** : option 2.
- **Sans clé** : option 2. Sans l'extra `ml` (torch), la recherche répond 503 et le reste de l'API fonctionne.
- **Conclusion (`conclusion@1`)**, calculée par le code à partir des étiquettes affichées, donc après le plancher de confiance :
  - le côté majoritaire entre « pour » et « contre », avec sa part arrondie à l'entier, une demie vers le haut ;
  - en cas d'égalité, 50 % et aucun côté ;
  - aucune conclusion sous 3 passages forts (`PAROLES_CONCLUSION_MIN_PASSAGES`) ;
  - les nombres de chaque étiquette sont toujours donnés.
- **Synthèse** (`prompts/summary_v1.md`) :
  - **Entrée** : le rédacteur reçoit les passages « pour », « contre » et « nuancé » de la recherche, dans son ordre, nommés P1…Pn avec leur étiquette. L'hypothèse lui est donnée comme une phrase à vérifier, jamais comme une consigne.
  - **Contrôle** : chaque phrase cite au moins un passage reçu, et tout texte entre guillemets se trouve mot pour mot dans un passage que la même phrase cite. Une réponse qui échoue est renvoyée une fois avec la raison, puis abandonnée.
  - **Stockage** : chaque recherche garde sa propre ligne `claim_summary`, purgée avec elle. Une recherche qui reçoit les mêmes passages, les mêmes étiquettes et le même rédacteur reçoit une copie de la synthèse, sans appel (clé `summary_key`).
  - **Modèle** : la synthèse est écrite par le modèle du classement, à ses prix, et son coût entre dans le même budget mensuel (`llm_usage.purpose = 'summary'`).
- **Ce qu'une recherche enregistrée montre** :
  - les passages, selon les règles de la recherche elle-même : passages cherchables de personnes actives, ou aussi les publics non vérifiables si la recherche l'a demandé ;
  - pas sa synthèse si celle-ci cite un passage qui n'est plus affiché (raison `outdated`), et rien n'est réécrit ;
  - le nombre de passages manquants, dans les statistiques (`missing`).
- **Point d'entrée** : `paroles.asgi:create_app` charge les modèles de la configuration et les passe à `create_app` de l'API (`make api`, image, compose).

## Conséquences
- **Positives** :
  - le chemin du cache est mesuré sous 500 ms, sans appel au LLM ;
  - un budget épuisé, une clé absente ou un fournisseur en panne donnent des passages « non classés » et jamais une erreur 500 ;
  - la conclusion ne dépend pas du rédacteur (`test_the_conclusion_does_not_depend_on_the_summary_writer`) ;
  - aucune dépendance nouvelle ;
  - le lien de partage ne montre jamais un passage qu'une recherche par défaut cacherait, ni une synthèse qui en citerait un.
- **Négatives / dettes** :
  - des requêtes simultanées d'un même client passent toutes le premier compte : la limite tient sur les recherches enregistrées, pas sur le calcul de leurs passages ;
  - `claim_query.passage_ids` n'a pas de clé étrangère : un passage redécoupé disparaît du lien de partage, et seul le compteur `missing` le signale ;
  - le contrôle de la synthèse porte sur les renvois et les citations, pas sur la fidélité d'une reformulation (accepté par ADR-0010) ;
  - le contexte d'un passage à classer coûte environ trois requêtes, faites seulement pour les passages pas encore jugés ;
  - ⚠️ la limite de requêtes simultanées du compte Mistral est inconnue (5 appels à la fois par défaut, `PAROLES_STANCE_CONCURRENCY`).
- **Suivi** :
  - **À la clé Mistral (S17)** : mesurer la latence sur le VPS avec `claim_streamed`, vérifier les limites du compte, et lire quelques synthèses réelles (exemples à ajouter au prompt, depuis dev).
  - **S12** : la page de résultat (« Pour » / « Contre », conclusion, synthèse, mention des passages manquants).
  - ~~**S16** : les droits de la purge (`purge_fingerprints` met l'empreinte à NULL, la purge mensuelle supprime `claim_query`) à accorder de façon étroite.~~ Fait en R15 (9 décembre 2026) : une seule commande, `paroles ops purge`, appelle la fonction `purge_expired_client_data()` du propriétaire (migration 0018) ; le rôle applicatif n'a plus ni `UPDATE` ni `DELETE` sur `claim_query`. Les ouvertures de flux sont supprimées après 30 jours.
  - **Après S08b** : réviser cette décision si la mesure fixe un plancher de confiance ou un autre minimum de conclusion (c'est une nouvelle version de méthode : les flux des anciennes recherches répondront 409).
  - **Avec l'audio** : `X-Method-Version` et la formule publiés dans `GET /v1/methodology`.

## Note R07 (2026-12-08) : la dette « deux flux » est levée

Constats M-09 et M-10 de la revue `docs/reviews/2026-12-backend.md`.

- **Un seul flux paie pour une recherche** : chaque lot à classer et la synthèse passent sous un verrou consultatif de la recherche (`PgStreamLocks`, `pg_try_advisory_xact_lock`, transaction à part). Un second flux attend puis relit le stockage : deux flux simultanés sur une recherche de 20 passages font 20 appels (`test_two_streams_of_one_search_classify_once`, `test_the_second_stream_replays_what_the_first_stored`). Le verrou porte sur la recherche, pas sur l'hypothèse : deux recherches de personnes différentes n'ont aucun passage en commun et ne s'attendent pas.
- **Plafond réel** : `PAROLES_STANCE_CONCURRENCY` est le nombre d'appels en cours dans tout le processus ; la synthèse prend ses places dans le même sémaphore (`test_calls_in_flight_never_exceed_the_limit_across_streams`).
- **Appel annulé** : un appel parti quand le flux se ferme est attendu et noté dans `llm_usage` (`test_a_cancelled_call_is_recorded`).
- **Ouvertures comptées** : ouvrir le flux d'une recherche qui a encore des passages à classer est noté (`claim_stream_opening`, migration 0016) ; la première ouverture fait partie de la recherche, chaque autre compte comme une recherche de plus pour le client qui l'ouvre (`test_stream_openings_count_towards_the_client_limit`, 429).
- **Coût** : un flux qui tient le verrou garde une connexion du pool (5 + 10 par défaut dans SQLAlchemy) ; au plus 4 le tiennent à la fois par processus, et un flux qui attend ne prend une connexion que pour chaque essai (`test_holders_never_take_every_connection_of_the_pool`). À mesurer avec la charge réelle (S17). Le « premier » d'une recherche est la plus petite ouverture par identifiant : deux ouvertures à la même milliseconde de deux clients peuvent toutes deux passer pour la première (au plus une de moins comptée par recherche, accepté). Les empreintes de `claim_stream_opening` suivent celles de `claim_query` (30 jours) : la purge de R15 doit les couvrir.
