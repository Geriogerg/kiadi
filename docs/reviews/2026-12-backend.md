# Revue du backend (décembre 2026)

Revue indépendante du backend de `paroles` au commit `2dfb0b1` (8 décembre 2026). Cinq relectures en parallèle
(domaine, données, recherche et ML, API et exploitation, tests et processus), puis vérification de chaque constat
critique ou majeur par une entrée concrète, une commande ou une lecture du code. Hors périmètre : neutralité
politique, frontend, fonctions V2 et V3.

## 1. Verdict

Le socle est sain : schéma, historique des versions, rôles SQL, filtrage de la visibilité, calcul de la conclusion et
style des tests sont solides, et les quatre suites sont vertes (§10). Mais **le produit n'a jamais fonctionné de bout
en bout** : aucun appel réel au LLM, aucune mesure de qualité, et la moitié « classement, conclusion, synthèse » du
parcours n'est joignable que par l'API. Le code est poli sur des hypothèses que personne n'a encore observées.

**Le backend n'est pas prêt pour S12 tel quel** : il n'y a pas de point d'entrée pour chercher une personne, et le
contrat OpenAPI ne type ni les événements du flux ni les erreurs (M-12). Il faut environ 15 h avant S12 : R01 à R05,
puis le premier appel réel (R06) dès que la clé existe.

Les cinq plus gros risques :

1. **Le contrôle de la synthèse laisse passer un verdict chiffré écrit par le LLM et une citation inventée** entre
   guillemets simples (C-01). C'est le principe 2.
2. **Le chemin LLM n'a jamais tourné** : la forme de la requête Mistral est une supposition, et un refus arrête tous
   les flux (M-03).
3. **Le corpus est incomplet et le contexte du classement est faux** : l'adaptateur écarte environ 3 millions de mots
   d'interventions de députés (M-04), et le « contexte » d'un passage est le plus proche passage enregistré, pas le
   tour de parole voisin (M-05).
4. **Le flux payant n'est pas borné** : un client peut épuiser le budget mensuel commun (M-09).
5. **Les garde-fous de l'outillage ne tournent pas** : les hooks Claude ne sont pas exécutables depuis le passage à
   macOS (M-01), et `.env.example` empêchait de lancer le projet (M-02, corrigé ici).

## 2. État par domaine

| Domaine | État | En une phrase | Constats |
|---|---|---|---|
| Modèle de données, migrations, historique | solide | Colonne `is_searchable` générée, révisions dans la même transaction, droits testés | m-01, m-02, m-03 |
| Import et format d'entrée | correct | Validation tout ou rien et idempotence solides ; rien ne retire ce qu'une nouvelle version n'émet plus | M-06, m-06 |
| Adaptateur Assemblée nationale | fragile | Propre sur ce qu'il garde, mais il écarte 16 % de la parole des députés | M-04, m-07 |
| Recherche hybride | fragile | Les vecteurs fonctionnent ; le plein texte ne contribue presque pas sur de vraies hypothèses | M-07, M-17 |
| Classement de la position | fragile | Contrat et cache solides ; jamais exécuté, contexte trompeur, injection possible | M-03, M-05, M-08, M-18 |
| Conclusion | solide | Calculée par le code, testée à la main ; l'unité comptée est à décider | m-04, §6 |
| Synthèse | cassé | Le contrôle a deux trous qui touchent le principe 2 | C-01 |
| API de recherche par affirmation | fragile | Erreurs et partage soignés ; flux non borné, contrat non typé | M-09 à M-12, m-08 |
| Sécurité, journaux, rétention | fragile | Aucun secret dans l'historique ; adresses IP dans les journaux, pas de purge | C-02, M-13 à M-15 |
| Harnais d'évaluation | correct | Split, bootstrap et métriques justes ; le pool est trop court pour la métrique principale | M-16 |
| Tests | solide | Aucun mock, faux déterministes, tests de comportement | m-11 |
| Architecture | correct | Contrats d'import tenus mais plus faibles qu'annoncé | m-10 |
| Outillage et documentation | fragile | Hooks inactifs, plusieurs documents décrivent des fichiers absents | M-01, M-02, m-09, §9 |

## 3. Constats

Confiance : H = haute, M = moyenne. Effort en heures.

| ID | Sévérité | Domaine | Titre | Preuve | Impact | Correction | Effort | Conf. |
|---|---|---|---|---|---|---|---|---|
| C-01 | Critique | Synthèse | Un verdict chiffré du LLM et une citation entre guillemets simples passent le contrôle | `domain/summary.py:133` ; reproduit (détail) | Conclusion ou citation écrite par le LLM affichée | Refuser chiffres et « % » hors citation, et les guillemets simples | 3 | H |
| C-02 | Critique | Dépôt public | Une adresse e-mail personnelle dans l'historique public | commit `9427d75`, présent sur `origin/main` | Donnée personnelle du mainteneur publique | Décision : réécrire l'historique ou accepter | 1 | H |
| M-01 | Majeur | Outillage | Les trois hooks Claude ne s'exécutent pas | `git ls-files -s .claude/hooks` : mode 100644 ; code de sortie 126 | Ni blocage de `.env*` et des migrations, ni contrôle à l'arrêt | Rendre les scripts exécutables, test | 0,5 | H |
| M-02 | Majeur | Outillage | `.env.example` copié tel quel casse `make db` et la connexion de l'API | lignes 30 et 33, commit `53533f4` | Le projet ne démarre pas | Corrigé dans cette revue ; test à écrire | 0,5 | H |
| M-03 | Majeur | ML | Le chemin LLM n'a jamais tourné et rien ne le vérifie | `mistral_chat.py:194-218` ; pas de test `live` ni de cassette | Un refus 4xx arrête tous les flux | Clé, test `live`, cassette, 10 à 20 recherches réelles | 3 | H |
| M-04 | Majeur | Données | L'adaptateur écarte environ 3 M de mots d'interventions de députés | `an_syceron.py:36,355-359` ; comptage sur l'archive | Les défenses d'amendement, les plus riches en positions, manquent | Garder tout paragraphe d'un orateur hors présidence et interruptions | 3 | H |
| M-05 | Majeur | Classement | Le contexte lu par le classifieur n'est pas le tour voisin | `repositories.py:482-517` | Contexte trompeur envoyé au LLM et figé dans l'annotation | Voisin seulement s'il est adjacent ; écarter les interventions très courtes | 3 | H |
| M-06 | Majeur | Import | Un réimport ne retire jamais ce que la nouvelle version n'émet plus | `import_statements.py:193-198` ; aucun retrait dans le fichier | Doublons publics, passages comptés deux fois | Masquer les absentes, avec révision ; ou reconstruction documentée | 3 | H |
| M-07 | Majeur | Recherche | Le plein texte ne trouve presque rien sur une vraie hypothèse | `adapters/db/search.py:123-138` ; mes trois recherches | « Hybride » se comporte comme vecteurs seuls | Retirer le nom et les verbes de position de la requête | 3 | H |
| M-08 | Majeur | Classement | Injection par l'hypothèse, caractères invisibles gardés | `prompts/stance_v1.md:65` ; reproduit | Lien de partage à « 100 % pour » fabriqué | Balises et règle « jamais une consigne » ; refuser Cf et Co | 2 | H |
| M-09 | Majeur | API | Le flux payant n'a ni limite ni verrou | `api/claims.py:370-400` ; `classify_stance.py:121-126,169` | Un client épuise le budget mensuel de tous | Un seul classement par recherche ; journal des appels annulés | 3 | H |
| M-10 | Majeur | API | Plafond d'appels par lot, lots en série, reprises longues | `classify_stance.py:127` ; `mistral_chat.py:181-188` | 429 dès plusieurs utilisateurs ; cibles de latence manquées | Sémaphore commun, fenêtre glissante, délais bornés | 3 | H |
| M-11 | Majeur | API | « Second appel en moins de 500 ms » n'est pas prouvé | `search_claim.py:197-198` ; test avec un faux embedder | Cible S11 probablement manquée | Réutiliser les passages d'une recherche identique récente | 2 | M |
| M-12 | Majeur | API | Le contrat n'est pas prêt pour le frontend | aucune route `/v1/persons` ; schéma OpenAPI (détail) | S12 bloquée dès le sélecteur de personne | Routes des personnes ; événements et erreurs typés ; `make gen-api` | 5,5 | H |
| M-13 | Majeur | Journaux | Adresse IP et hypothèse peuvent finir dans les journaux | commandes `uvicorn` sans `--no-access-log` ; `session.py:40-44` | Contredit `docs/legal/retention.md` | Couper le journal d'accès ; `hide_parameters=True` | 1,5 | H |
| M-14 | Majeur | API | L'identité du client se contourne | `domain/claims.py:20-23` ; `api/app.py:50-51` | La limite par adresse ne tient pas | IPv6 par /64 ; clé obligatoire en production | 1 | H |
| M-15 | Majeur | Rétention | Aucune purge n'existe, et S16 ne la prévoit pas | seuls des commentaires parlent de purge ; tâches de S16 dans `05-roadmap.md` | Empreintes et hypothèses gardées sans limite | Commande de purge testée ; droits étroits | 3 | H |
| M-16 | Majeur | Évaluation | Pool à 10 pour une métrique principale à 20 ; jugements liés à des identifiants fragiles | `build_pool.py:53` ; `07-evaluation.md` §7.2 (Recall@20, métrique principale) ; `repositories.py:463-480` | Première mesure de S08b faussée ou perdue | Pool à 20 ; garder les identifiants des passages inchangés | 2,5 | H |
| M-17 | Majeur | Recherche | Le reranker prend 17,5 s pour 50 passages réels | mesure de cette revue (détail) | Cible « premier résultat en 4 s » impossible s'il est activé | Le laisser éteint au MVP ; corriger la preuve d'ADR-0016 | 0 | M |
| M-18 | Majeur | Classement | Refus probables au premier appel réel : ponctuation finale, ellipses | `locate_evidence`, reproduit (détail) | Passages « non classés », synthèses abandonnées | Tolérer la ponctuation finale ; mesurer sur une cassette | 2 | M |
| m-01 | Mineur | Données | Deux clés étrangères sans règle de suppression | `0001_initial.py:1075,1167` | Le redécoupage échouera dès S14 | `ON DELETE CASCADE`, test | 1 | H |
| m-02 | Mineur | Données | Rien ne vérifie que l'application est bien `paroles_app` ; `UPDATE` large | `session.py:30-39` ; `0002_app_role.py:54` | L'historique ne tient que par le code si l'URL est fausse | Contrôle au démarrage ; droits par colonne | 2 | H |
| m-03 | Mineur | Données | Le test de dérive ne compare pas les index partiels | `test_migrations.py:304-311` | Une dérive d'index d'unicité passerait | Comparer `pg_get_indexdef` | 1,5 | H |
| m-04 | Mineur | Conclusion | La conclusion d'un lien de partage peut changer, pas sa synthèse | `search_claim.py:229-265` | Un « 75 % pour » partagé dérive | Enregistrer la conclusion à la fin du flux | 1,5 | H |
| m-06 | Mineur | Import | Un contrôle `duplicate` est noté réussi sans être fait | `import_statements.py:298` | La trace affirme un contrôle inexistant | Le retirer ou le noter non fait | 0,5 | H |
| m-07 | Mineur | Attribution | L'identité de l'orateur repose sur une seule valeur Wikidata | `registry.py:116` ; `attribution_names()` sans appelant | Une erreur Wikidata attribuerait tout à la mauvaise personne | Recouper avec le nom de l'orateur du compte rendu | 1,5 | M |
| m-08 | Mineur | API | Trous du flux et des en-têtes, pas de limite de taille | `api/claims.py:277-281` ; `api/app.py:59` | Reconnexions payantes, erreurs illisibles depuis le navigateur | Événement `error` général, `noindex` partout, en-têtes exposés | 1,5 | H |
| m-09 | Mineur | Dépôt public | Une commande documentée écrit le corpus hors des chemins ignorés | `git check-ignore backend/data/seed/an-17.jsonl` : sortie 1 | Risque de publier 5,6 Mo de comptes rendus | Chemin corrigé ici ; règles `.gitignore` à élargir | 0,2 | H |
| m-10 | Mineur | Architecture | Les contrats d'import sont plus faibles que la documentation | `lint-imports` : 3 contrats ; `api/app.py:12` | Une dépendance interdite passerait | Contrats `forbidden` vers les bibliothèques externes | 2 | H |
| m-11 | Mineur | Tests | Assertions d'horloge, attentes fixes, 15 migrations par test | `test_api_claims.py:191-201` ; `conftest.py:94-117` | Tests instables ou vides de sens en CI | Base modèle, profil Hypothesis, plus d'horloge | 2,5 | M |
| m-12 | Mineur | Exploitation | L'image Docker ne peut pas faire de recherche par affirmation | `backend/Dockerfile:13,16` | `make up-full` répond 503 | Prévu à S17 : extra `ml`, modèles préchargés | 3 | H |
| m-13 | Mineur | Données | Défauts latents : filtre de date sans précision, bande HNSW non mesurée, URL de source non unique | `adapters/db/search.py:93-98,178` ; `repositories.py:259-262` | Aucun sur les données de l'Assemblée | À traiter avec la première source concernée | 4 | M |

### Détail des constats critiques et majeurs

**C-01** (relectures 1 et 3). Avec le passage « Nous ne voterons pas ce texte, qui affaiblit les services publics. »,
`parse_summary_output` accepte « Au total, la personne soutient à 100 % l'hypothèse. », « Elle dit ‘je voterai ce
texte avec enthousiasme’. » et la même phrase entre apostrophes droites. La même citation entre « » est bien refusée.
L'exception des guillemets simples est écrite dans le code (`summary.py:11-13`) mais dans aucun ADR ; le pourcentage
n'est interdit que par la règle 7 du prompt. Jamais observé sur un vrai modèle. Autres cas acceptés : un chiffre
modifié hors guillemets, et « favorable à la retraite à 60 ans » coupé de « Je ne suis pas favorable… ».

**C-02** (relecture 4). 246 commits portent l'adresse `noreply` de GitHub, un seul (`9427d75`, 30 novembre) une
adresse Gmail. Aucun autre secret, jeton, adresse IP réelle ni fichier volumineux dans les 247 commits.

**M-01** (relecture 4). La commande de `.claude/settings.json` échoue avec « permission denied ». La règle de travail
n° 2 de `CLAUDE.md` (« the Stop hook refuses to end a turn with failing tests ») est donc fausse depuis le
4 décembre. Les suites sont vertes malgré cela, et le hook `pre-commit` de git, lui, est installé.

**M-02** (relectures 4 et 5). Ligne 33 : `PAROLES_IMPORT_MAX_*` seul, que Docker Compose refuse. Ligne 30 : port 55432
et `<database name>`, alors que le reste du fichier et `docs/ops/dev.md` disent 5432 et `paroles`.

**M-03** (relectures 3 et 5). L'adaptateur envoie `reasoning_effort`, `random_seed` et un schéma JSON strict à
`api.eu.mistral.ai` ; aucun faux de test ne vérifie le corps de la requête. Tout 4xx autre que 429 devient une
`ConfigurationError`, donc `classifier_refused` pour toutes les recherches. `backend/tests/cassettes/` n'existe pas.

**M-04** (relecture 1). Seuls les paragraphes `PAROLE_GENERIQUE` sont gardés. Mon comptage sur les 688 fichiers de
séance de l'archive (paragraphes qui ont un `id_acteur`, hors rôle de présidence) : 15,07 M de mots sous ce code,
contre 2,61 M sous `DISC_ARTICLES*` (défenses d'amendement), 164 000 sous `QOSD*`, 159 000 sous `RAP_REGLEMENT*`,
38 000 sous `DISC_GENERALE*`, 26 000 sous `MOTION_RP*`. La relecture, qui écarte aussi la présidence reconnue à son
titre, trouve 14,45 M de mots gardés et 3,00 M écartés. À corriger avant S08b : les jugements d'annotation figent
les identifiants des passages.

**M-05** (relecture 1). `context_of` prend le passage enregistré le plus proche dans la séance, à n'importe quelle
distance, parmi les seules personnes du registre. Les ministres, les autres députés et la présidence ne sont jamais
enregistrés. La relecture compte 7 442 interventions du type « Défavorable. » ou « Même avis. » sur 64 456 (non
recompté par moi) : leur sens vient d'un amendement que ce contexte ne peut pas fournir.

**M-06** (relecture 1). L'import retrouve une prise de parole par sa source et l'identifiant de son premier
paragraphe. L'adaptateur est passé de la version 1 à la 5 en une semaine ; corriger M-04 change le premier paragraphe
de 209 interventions et en fusionne 32 (chiffres de la relecture).

**M-07** (relecture 3). Un passage doit contenir la moitié des mots de la requête, nom de la personne et verbe de
position compris. Dans mes recherches : aucun résultat plein texte pour « Marine Le Pen est favorable à la sortie de
l'euro », un seul pour « Gabriel Attal veut interdire les réseaux sociaux aux moins de 15 ans ». La relecture mesure
60 hypothèses sur 78 sans aucun résultat plein texte sur la base de développement (non recompté par moi). La preuve
d'ADR-0013 utilisait des requêtes sans nom.

**M-08** (relecture 3). Le prompt de classement insère l'hypothèse sans balise ni règle « jamais une consigne », que
le prompt de synthèse a. `normalize_hypothesis` garde un espace de largeur nulle et des caractères d'étiquette
Unicode (7 caractères invisibles sur 36 dans mon essai), et ce texte est renvoyé par `GET /v1/claims/{id}`.

**M-09** (relectures 3 et 4). Seul le `POST` est compté. N ouvertures simultanées du même flux paient N fois les mêmes
passages (dette notée dans ADR-0018, mais sans limite d'ouvertures). Un appel annulé par une déconnexion n'atteint
jamais `record()` (`classify_stance.py:169`). Le dépassement du budget lui-même reste petit.

**M-10** (relectures 3 et 4). Le sémaphore est créé dans `run()` : dix flux, cinquante appels en cours. Les lots
partent l'un après l'autre. Quatre tentatives de 30 s, `Retry-After` ignoré. `first_result_ms` part de l'ouverture du
flux et ne compte pas le `POST`.

**M-11** (relecture 3). `submit` recalcule toujours le vecteur et la recherche ; le test des 0,30 s utilise
`HashingEmbedder`. Estimation de la relecture sur le VPS : 0,4 à 0,8 s.

**M-12** (relectures 4 et 5). Schéma généré avec des réglages factices : les routes des affirmations ne déclarent que
200 ou 202 et 422 ; `ProgressOut`, `DoneOut` et `ErrorOut` sont absents des composants ; deux `SourceOut` se
renomment l'un l'autre. `make gen-api` n'existe pas dans le `Makefile`. Le prompt de S12 appelle
`GET /v1/persons?q=`.

**M-13 à M-15** (relectures 2 et 4). Rien n'est en ligne : ces trois constats sont à traiter avant S17. S16 tel
qu'écrit ne couvre ni le journal d'accès, ni l'IPv6, ni la purge.

**M-16** (relectures 2 et 3). Le rappel à 20 et à 50 se mesurerait sur un pool qui ne regarde pas après le rang 10.
Une correction d'un mot dans une intervention supprime les identifiants de tous ses passages, donc ses jugements.

**M-17** (cette revue, relecture 3). bge-reranker-v2-m3 sur 50 passages réels (157 mots en moyenne), processeur du
Mac, à chaud : 17,48 s, 17,51 s, 17,57 s ; 6,17 s pour 20. ADR-0016 note 4,43 s sur des passages synthétiques. Une
relecture tournait encore sur la machine : chiffre approximatif. Le réglage par défaut est sans reranker.

**M-18** (relectures 1 et 3). `locate_evidence` rend `None` pour « nous ne le ferons pas. » (point final), « je vous
le dis: jamais! » (espaces) et « Je propose ... de repousser ». Fréquence réelle inconnue sans appel réel.

## 4. Ce qui est solide et doit rester

1. `is_searchable` est une colonne générée qui ne peut pas être écrite ni diverger de la prise de parole.
2. Les révisions s'écrivent dans la transaction de l'entité, numérotées sous verrou ; aucun contournement trouvé.
3. Les droits du rôle `paroles_app` sont testés un par un, et tous les tests d'intégration tournent sous ce rôle.
4. Un lien de partage revérifie la visibilité à la lecture et retire une synthèse qui cite un passage masqué.
5. La conclusion est une fonction pure, vérifiée contre un calcul décimal ; elle ne dépend pas du rédacteur.
6. Une citation de synthèse acceptée est réécrite dans les caractères du passage.
7. La précision des dates tient de bout en bout : rien ne sort sans `spoken_display()`.
8. Les tests n'utilisent aucun mock : faux déterministes, suites de contrat communes, tests de propriétés.
9. Le harnais d'évaluation est juste : split par hypothèse verrouillé, bootstrap par groupes, alpha de Krippendorff.
10. Les erreurs de l'API sont en `problem+json`, ne renvoient jamais le texte saisi, et la limite de débit n'a pas de
    course.

## 5. Sur-ingénierie et simplifications

| Sujet | Constat | Recommandation |
|---|---|---|
| Logique des nombres et des signes de `stance.py` (environ 85 lignes) | Vise des caractères absents des 688 séances ; les rondes 5 à 8 ont surtout corrigé leurs propres régressions | Geler. Ne pas simplifier (3 h pour un gain nul), ne plus y toucher |
| Espacement des guillemets de `hypothesis.py` | Gagne des succès de cache à 0,006 € ; un point final change pourtant la clé | Geler |
| 17 tables sans aucun code | Deux ont déjà causé m-01 | Ne pas les supprimer ; relire chaque table à son premier usage |
| Paquets vides et service `worker` factice | `community`, `pipelines`, `worker`, `adapters/archive`, `adapters/queue` | Supprimer avec R01, ou marquer comme vides |
| Harnais d'évaluation (environ 3 800 lignes) | Écrit avant toute annotation | Geler jusqu'à S08b |
| Adaptateur Qwen3-Reranker | 12,78 s mesurés par le projet lui-même | Ranger ou supprimer |
| Cinq faux `UnitOfWork` typés `Any` | Aucun n'est vérifié contre le port | Un seul faux, quand on y touche |

## 6. Décisions à contester

1. **S12 avant tout appel réel** (ADR-0015). L'interface serait dessinée sur des sorties que personne n'a vues.
   Alternative : R06 dès que la clé existe, avant S12.
2. **« La moitié des mots » pour le plein texte** (ADR-0013). Sa preuve ne ressemble pas aux hypothèses réelles (M-07).
3. **Reranker sur les 50 premiers** (ADR-0016, proposé). Incompatible avec les cibles sur processeur (M-17).
4. **Un appel par passage et un seul budget mensuel global** (ADR-0017, ADR-0018, proposés). Le prompt système part
   vingt fois par recherche, et tout abus devient une panne d'un mois pour tous. Alternative : plafond par client et
   par jour ; essai de cinq passages par appel, à mesurer sur dev.
5. **La conclusion compte des passages, pas des interventions.** Un long discours fournit seul les 3 passages du
   minimum. Alternative : `conclusion@2` sur les interventions distinctes, à décider après les premières recherches
   réelles.
6. **Rondes de vérification sans règle d'arrêt.** Proposition : une ronde par étape ; on ne corrige que le critique
   et le majeur ; on s'arrête quand une ronde n'en trouve plus.
7. **Feuille de route tenue comme un journal.** 41 commits, une puce de 5 000 caractères, et pourtant le README et
   `.env.example` étaient faux. Proposition : état et points ouverts seulement ; le détail dans les commits et les ADR.
8. **ADR-0016 à 0018 restent « proposés »** alors que leur code est sur `main` : les accepter après R06 et R07 (et R08
   s'il a lieu), ou les réviser.

## 7. Inconnues à mesurer (du moins cher au plus cher)

| Inconnue | Comment | Coût |
|---|---|---|
| Résultats plein texte par hypothèse, avec et sans nom | Requête SQL en lecture sur les 78 hypothèses | 0 € |
| Mistral accepte-t-il la requête ? | Un appel `live` par adaptateur (R06) | quelques centimes |
| Limites du compte | En-têtes de réponse, console Mistral | 0 € |
| Taux de refus des preuves et des synthèses | 10 à 20 recherches réelles, lecture de `llm_usage` et des raisons | 1 à 2 € |
| Coût réel d'une recherche | Même essai ; la relecture estime 0,0095 €, contre 0,006 € documentés | compris |
| Latence du premier résultat et du total | Événement `claim_streamed`, plus la durée du `POST`, sur le Mac puis sur le VPS | 0 € |
| Qualité du classement | Pilote d'environ 100 paires à un annotateur, hors jeu v1 | 3 à 4 h |
| Qualité de la recherche | S08b, après R09, R11, R12 et R13 | 15 h |

## 8. Plan de correction

Chaque lot tient en une session Claude Code. Son étape complète, avec le prompt prêt à coller, est dans
`docs/05-roadmap.md`, section « Revue du backend (décembre 2026) » : `/step R01` le lance. Le prompt n'est pas
recopié ici, pour n'avoir qu'une version.

### Avant S12 (15 h)

Ces lots bloquent le frontend ou protègent un principe. R03 passe avant R06 parce qu'il change le prompt de
classement : dans l'autre ordre, la cassette serait à enregistrer deux fois. Si le temps manque, le plancher est
R01, R02, R04 et R05 (10 h), puis R06 dès que la clé existe.

| Lot | But | Constats | Fichiers | Tests d'abord | Terminé quand | h | Dépend de | Décision |
|---|---|---|---|---|---|---|---|---|
| R01 | Des garde-fous qui tournent | M-01, M-02, m-09 | `.claude/hooks/*.sh`, `.claude/settings.json`, `.gitignore`, `backend/tests/unit/` | `test_every_claude_hook_is_executable` ; `test_env_example_lists_every_setting_and_parses` ; `test_data_folders_are_ignored_from_backend_too` | un hook bloque une écriture de `.env` | 1,5 | aucun | aucune |
| R02 | Rien d'écrit par le LLM ne passe pour une citation ou un verdict | C-01 | `domain/summary.py`, `prompts/summary_v1.md` | `test_a_sentence_with_a_percentage_outside_a_quotation_is_refused` ; `test_single_quote_marks_are_quotations` ; `test_a_number_absent_from_the_cited_passages_is_refused` | les trois phrases du détail de C-01 sont refusées | 3 | aucun | refuser aussi une citation coupée après une négation ? (recommandé : oui) |
| R03 | L'hypothèse n'est jamais une consigne | M-08 | `domain/hypothesis.py`, `prompts/stance_v2.md`, `api/claims.py` | `test_invisible_characters_are_refused` ; `test_the_stance_prompt_delimits_the_hypothesis` | une hypothèse à caractères invisibles répond 422 | 2 | aucun | aucune |
| R04 | Choisir une personne par l'API | M-12 | `api/persons.py`, `ports/repositories.py`, `adapters/db/repositories.py` | `test_persons_are_found_by_name_and_alias` ; `test_only_active_persons_are_listed` ; `test_a_person_is_read_by_id` | `GET /v1/persons?q=pan` rend la personne attendue | 2,5 | aucun | aucune |
| R05 | Un contrat que le client généré peut lire | M-12, m-08 | `api/claims.py`, `api/errors.py`, `api/app.py`, `Makefile` | `test_the_openapi_document_matches_its_snapshot` ; `test_every_claim_route_declares_its_errors` ; `test_an_unexpected_failure_ends_the_stream_with_an_error_event` | `make gen-api` produit un client où chaque événement a son type | 3 | R04 | aucune |
| R06 | Voir le produit fonctionner une fois | M-03, M-18 | `tests/live/`, `tests/cassettes/stance/`, `adapters/ml/mistral_chat.py` | `test_mistral_classifies_one_case` (live) ; `test_the_smoke_cassette_meets_the_thresholds` | 10 à 20 recherches réelles lues, latence, coût et taux de refus notés | 3 | clé Mistral ; R03 (sinon la cassette est à refaire) | obtenir la clé avant S12 (recommandé) |

### Avant l'annotation, S08b (11,5 h)

Ces lots changent ce qui est annoté ou mesuré : les faire après obligerait à refaire une partie de l'annotation.

| Lot | But | Constats | Fichiers | Tests d'abord | Terminé quand | h | Dépend de | Décision |
|---|---|---|---|---|---|---|---|---|
| R09 | Toute la parole des députés | M-04 | `adapters/sources/an_syceron.py`, `docs/11-format-entree.md` | `test_an_amendment_defence_gives_an_entry` ; `test_the_real_archive_keeps_every_non_chair_speech_code` | l'archive réelle donne environ 3 M de mots de plus ; base reconstruite | 3 | aucun | périmètre de l'adaptateur (recommandé : tout sauf présidence et interruptions) |
| R11 | Un contexte qui est celui de la source | M-05 | `adapters/db/repositories.py`, `application/passage_context.py` | `test_a_distant_neighbour_is_not_a_context` ; `test_very_short_statements_are_left_out_of_claim_search` | « Défavorable. » ne sort plus d'une recherche | 3 | R09 | écarter les interventions de moins de 10 mots (recommandé : oui, par un ADR) |
| R12 | Un plein texte utile | M-07 | `adapters/db/search.py`, `application/search_claim.py` | `test_the_person_name_is_not_a_search_word` ; `test_a_v1_shaped_hypothesis_finds_its_passage_by_full_text` | moins de 20 hypothèses sur 78 sans résultat plein texte | 3 | aucun | aucune (nouvel ADR qui amende ADR-0013) |
| R13 | Une première mesure qui vaut quelque chose | M-16 | `application/build_pool.py`, `domain/eval_retrieval.py`, `adapters/db/repositories.py` | `test_the_pool_goes_as_deep_as_the_headline_metric` ; `test_unchanged_passages_keep_their_ids_when_a_statement_is_cut_again` | le pool et `judged@20` s'alignent sur le rappel à 20 | 2,5 | R09 | pool à 20, soit 50 à 80 % d'annotation en plus (recommandé), ou métrique principale à 10 |

### Avant la mise en ligne, S15 à S18 (10,5 h)

Ces lots ne comptent que lorsque quelqu'un d'autre que le mainteneur peut joindre l'API. R16 est à faire avant S14.

| Lot | But | Constats | Fichiers | Tests d'abord | Terminé quand | h | Dépend de | Décision |
|---|---|---|---|---|---|---|---|---|
| R07 | Un flux payant borné | M-09, M-10 | `application/search_claim.py`, `application/classify_stance.py`, `adapters/db/claims.py` | `test_two_streams_of_one_search_classify_once` ; `test_calls_in_flight_never_exceed_the_limit_across_streams` ; `test_a_cancelled_call_is_recorded` | deux flux simultanés font 20 appels, pas 40 | 3 | aucun | plafond par client et par jour ? (recommandé : après R06) |
| R14 | Aucune donnée personnelle dans les journaux, une identité qui tient | M-13, M-14 | `Makefile`, `backend/Dockerfile`, `docker-compose.yml`, `adapters/db/session.py`, `settings.py`, `domain/claims.py` | `test_a_failing_insert_does_not_log_the_hypothesis` ; `test_ipv6_clients_are_counted_by_their_64` ; `test_prod_refuses_to_start_without_a_fingerprint_salt` | aucune adresse dans la sortie du serveur | 2,5 | aucun | aucune |
| R15 | Une purge qui existe | M-15, m-02 | `cli/`, migration `0016`, `adapters/db/roles.py` | `test_fingerprints_older_than_30_days_are_erased` ; `test_searches_older_than_12_months_are_deleted_with_their_summary` ; `test_the_application_refuses_an_owner_url` | la purge tourne sous un droit étroit | 3 | aucun | qui lance la purge (recommandé : fonction `SECURITY DEFINER`) |
| R16 | Un schéma prêt pour S14 | m-01, m-03 | migration `0017`, `tests/integration/test_migrations.py` | `test_a_tagged_passage_can_be_cut_again` ; `test_partial_indexes_match_the_models` | redécouper un passage étiqueté réussit | 2 | aucun (avant S14) | `stance_feedback` : cascade ou mise à NULL (recommandé : cascade) |

### Sous condition (6 h)

À ne lancer que si la condition est remplie :

- **R08** : seulement si les mesures de R06 montrent qu'une cible de latence de S11 est manquée. Les constats M-10
  et M-11 reposent sur des estimations ; les vrais chiffres peuvent montrer que les cibles tiennent, ou demander
  une autre correction.
- **R10** : seulement si l'adaptateur doit changer après l'annotation. Tant que la base est reconstruite après R09
  et que l'adaptateur ne bouge plus avant le MVP, M-06 ne peut pas se produire. Le constat mineur m-06 attend avec
  lui.

| Lot | But | Constats | Fichiers | Tests d'abord | Terminé quand | h | Dépend de | Décision |
|---|---|---|---|---|---|---|---|---|
| R08 | Tenir les cibles de latence | M-10, M-11 | `application/search_claim.py`, `adapters/ml/mistral_chat.py`, `api/claims.py` | `test_an_identical_recent_search_reuses_its_passages` ; `test_passages_are_classified_in_a_sliding_window_and_sent_in_rank_order` ; `test_retry_after_is_honoured` | le second appel identique ne charge aucun modèle | 3 | R06 (mesures), R07 | aucune |
| R10 | Un réimport qui retire | M-06, m-06 | `application/import_statements.py`, `ports/repositories.py` | `test_a_statement_absent_from_the_new_file_is_hidden_with_a_revision` ; `test_no_duplicate_check_is_recorded` | réimporter un fichier réduit masque les absentes | 3 | R09 | aucune |

### Total et effet sur la feuille de route

37 h fermes, soit deux semaines et demie à 15 h, un peu plus de trois avec la marge de 30 % ; 6 h de plus si les
deux lots sous condition sont lancés. R14 et R15 reprennent une partie de S16 (environ 2 h à en retirer). Ordre
proposé : R01 à R05, puis R06 dès la clé, puis S12 ; R09, R11, R12 et R13 en parallèle de la phase 3 et avant
S08b ; R07, R14 et R15 avec S15 à S17, R16 avant S14. La démo glisse d'environ trois semaines.

Les durées sont des estimations de la revue, non vérifiées sur des sessions réelles. Plusieurs constats reposent
sur le fait que le LLM n'a jamais tourné : R06 peut changer l'ordre de ce qui suit.

### À ne pas corriger

| Sujet | Raison |
|---|---|
| Fidélité d'une reformulation sans guillemets | Invérifiable par le code ; accepté par ADR-0010, les renvois permettent de vérifier |
| Simplifier `stance.py` et `hypothesis.py` | Testés, sans défaut connu ; les réécrire coûte plus que les geler |
| Supprimer les 17 tables inutilisées | La migration coûte plus qu'elle ne rapporte ; promis par §3.6 |
| Ports et mappers de la persistance | Cérémonie tolérable ; ne rien ajouter sans étape qui en a besoin |
| Reranker sur processeur | Éteint par défaut ; à décider après S08b |
| m-13 (précision des filtres de date, bande HNSW, URL unique) | Sans effet sur les données de l'Assemblée ; à traiter avec S31 ou la V2 |
| m-10, m-11, m-12 | Bornés ; m-12 est déjà dans S17 |

## 9. Documentation

Fichiers modifiés par cette revue (aucun code, aucun commit) :

| Fichier | Ce qui change, et pourquoi |
|---|---|
| `docs/reviews/2026-12-backend.md` | Ce rapport (nouveau) |
| `docs/05-roadmap.md` | Section « Revue du backend (décembre 2026) » : étapes R01 à R16 avec leur prompt, R08 et R10 marquées sous condition ; ligne dans la vue d'ensemble ; étapes R dans « Suivi ». Aucune case existante n'est changée |
| `docs/09-risks.md` | Risques R19 à R27 issus de la revue, chacun avec l'étape qui le traite |
| `.env.example` | URL du rôle applicatif sur le port 5432 et la base `paroles` ; les quatre clés `PAROLES_IMPORT_MAX_*` à la place de la ligne invalide ; cinq réglages manquants, en commentaire ; portée réelle de `PAROLES_STANCE_CONCURRENCY` (M-02, M-10) |
| `CLAUDE.md` | Faits seulement : Procrastinate, Caddy, GHCR, Langfuse et GlitchTip marqués comme prévus ; dossiers de tests réels ; paquets vides ; `pnpm e2e` et `make gen-api` marqués absents ; chemin `../data/seed/` ; hooks inactifs jusqu'à R01 (M-01, m-09) |
| `README.md` | Ce que le backend contient aujourd'hui, et ce qui n'a jamais tourné ni été mesuré ; 503 sans l'extra `ml` |
| `docs/03-architecture.md` | Fichiers absents marqués comme à venir ; `app.py` branche aussi un adaptateur ; pas de réglage `PAROLES_STANCE_ENGINE` ; plafond d'appels par lot ; contexte réel d'un passage (M-05) ; cascades existantes ; image sans l'extra `ml` ; routes des personnes à faire (M-12) |
| `docs/04-quality.md` | Fichiers et outils absents marqués comme à venir ; seuils réels de `thresholds.yaml` ; le `pre-commit` ne lance pas pytest ; `stance_v1.md` |
| `docs/07-evaluation.md` | Commande d'évaluation avec `--dataset` et les chemins depuis `backend/` ; pool au rang 10 sous la métrique principale (M-16) |
| `docs/11-format-entree.md` | Chemin `../data/seed/` ; limite connue de l'adaptateur (M-04) |

Dérives vues dans ces fichiers et laissées en l'état :

- `docs/04-quality.md` : deux autres phrases décrivent les hooks `Stop` et `PreToolUse` comme actifs (vrai après
  R01) ; l'arborescence de `evals/datasets/v1` liste des fichiers qui n'existent pas avant S08b.
- `docs/03-architecture.md` : `pipelines/` et `worker/` sont décrits comme réels alors qu'ils sont vides ; §3.5 dit
  `X-Robots-Tag` sur toutes les réponses de recherche, ce qui n'est vrai que hors erreurs (m-08, corrigé par R05).
- `CLAUDE.md` : `frontend/src/components` n'existe pas encore et `frontend/src/lib/api` ne contient qu'un README ;
  le fichier fait 153 lignes, alors que `docs/06-claude-code.md` demande moins de 150.

Points laissés au mainteneur (fichiers que cette revue ne modifie pas) :

- `CLAUDE.md`, règle de travail n° 2 : « the Stop hook refuses to end a turn with failing tests » est faux tant que
  R01 n'est pas fait (M-01).
- `CLAUDE.md`, principe 2 et ADR-0010 : « any text in quotation marks », alors que le code excepte les guillemets
  simples (C-01).
- `docs/legal/retention.md:15` : « l'adresse elle-même n'est jamais écrite » (M-13) et « droit `UPDATE` sur cette
  seule colonne à accorder », alors que le rôle a déjà `UPDATE` et `DELETE` sur toute la table (M-15). Aucune ligne
  pour `stance_judgment.hypothesis_hash`.
- ADR-0016 : 4,43 s mesurés sur des passages synthétiques (M-17). ADR-0017:56 : « au plus 4 » appels et 0,0003 €.
  ADR-0018 : « toutes les réponses » portent `noindex` (pas les erreurs), et 0,30 s mesuré avec un faux embedder.
- ADR-0013 : la preuve de la règle « moitié des mots » utilise des requêtes sans nom (M-07).
- `.claude/agents/ml-evaluator.md` et `.claude/skills/eval/SKILL.md` citent `paroles eval smoke --cassettes`, qui
  n'existe pas.
- `.claude/settings.json` autorise encore `git switch` et `git checkout -b`, contre la règle « main only ».
- `evals/datasets/v1/hypotheses.jsonl` publie des affirmations volontairement fausses sur des députés nommés : ce ne
  sont pas des citations, mais c'est public. À décider.

## 10. Annexe

- **Commit relu** : `2dfb0b18187b87d91775331c2257b86f1bba96de`.
- **`make lint`** : vert (ruff, format de 241 fichiers, mypy sur 121 fichiers, 3 contrats d'import tenus, eslint,
  tsc, prettier).
- **`make test`** : 1 227 réussis, 1 ignoré, 299 désélectionnés, 7,5 s.
- **`make test-int`** : 1 489 réussis, 1 ignoré, 37 désélectionnés, 4 min 47 s, dont 127 s pour deux tests sur
  l'archive réelle.
- **Couverture de la suite rapide** : 84,32 % (seuil 80 %). Les adaptateurs de base de données sont entre 37 et
  57 % dans cette suite : ils sont couverts par les tests d'intégration.
- **Bout en bout** : `paroles search` hors ligne sur la base de développement, trois hypothèses. La recherche
  fonctionne sur les données réelles (résultat pertinent au premier rang pour deux hypothèses sur trois ; la
  troisième n'a pas de passage dans le corpus et rend quand même six passages). Classement, conclusion et synthèse
  **non exécutés** : ils ne sont joignables que par l'API, qui écrit dans la base.
- **Relectures** : cinq, sur Opus, en lecture seule. La relecture 3 a fait quelques `SELECT` en transaction en
  lecture seule sur la base de développement, par le conteneur.
- **Non vérifié** : tout comportement réel de Mistral, la latence sur le VPS, l'état de la CI sur GitHub, et le fait
  que le dépôt GitHub soit public aujourd'hui.
