# 0029. Déploiement, sauvegardes et démo : une release étiquetée déploie la préproduction, des sauvegardes chiffrées hors du serveur, une démo sans clé (S17)

- Statut : proposed (mise en service reportée par ADR-0030 : le produit se teste d'abord en local)
- Date : 2026-12-15
- Décideur(s) : mainteneur (étape S17 de la feuille de route ; plan, liste de tests et deux choix approuvés : GlitchTip hébergé dans l'UE, image de l'API publique sur GHCR et site construit sur le serveur)
- Précise : [ADR-0006](0006-procrastinate-file-taches.md) (pas de worker : les tâches du jour passent par un minuteur systemd), [ADR-0011](0011-format-entree-unique-jeu-assemblee.md) (préproduction derrière un mot de passe), [ADR-0027](0027-signalements-moderation-et-droit-de-reponse.md) (anciennes clés de chiffrement gardées aussi longtemps que les sauvegardes), [ADR-0028](0028-observabilite-couts-et-securite.md) (journaux gardés 90 jours)

## Contexte

S17 doit permettre de mettre le service sur un serveur et de le relancer après une panne, avec une seule personne
pour l'exploiter. Critères d'acceptation : sur une machine vierge, `git clone && make demo` mène à une recherche en
moins de 10 minutes ; un tag `v0.1.0` déploie sur le VPS ; la restauration d'une sauvegarde est testée et documentée
(`docs/ops/restore.md`).

Constats au départ :

- les images existaient (`backend/Dockerfile`, `frontend/Dockerfile`, non root, S16) mais aucun fichier ne décrivait le
  serveur : ni proxy, ni migrations au démarrage, ni sauvegarde, ni tâche quotidienne ;
- trois tâches doivent tourner chaque jour : la purge des données expirées (`ops purge`, ADR-0027), l'accusé de
  réception des signalements en attente (`moderation acknowledge-pending`) et l'alerte de budget (`ops budget-alert`,
  ADR-0028). Procrastinate (ADR-0006) n'est pas installé et aucun worker ne tourne ;
- l'API charge le modèle des requêtes et le reranker au démarrage : mesuré à 2,915 Gio après une recherche, pour une
  limite de 4 Gio (`backend/tests/stack/test_production_stack.py::test_the_api_stays_under_its_memory_limit`) ;
- le site lit `SITE_*` et `NEXT_PUBLIC_API_URL` **à la construction** (pages légales rendues à la construction,
  `cacheComponents`) : une image du site vaut pour un seul domaine ;
- la base contient des données personnelles chiffrées (adresses des auteurs de signalements et de demandes de réponse,
  ADR-0027) : une sauvegarde en contient aussi ;
- une décision de modération prise après la dernière sauvegarde serait perdue par une restauration ;
- le dépôt est public : la démo ne peut contenir ni clé ni donnée d'un client.

Contraintes : pas de Kubernetes ni de second magasin de données (CLAUDE.md) ; pas de site public avant la liste de
contrôle juridique (ADR-0011) ; rien de ce qui part vers un service extérieur ne contient de texte ni de donnée
personnelle (ADR-0028).

## Options envisagées

### Déployer

1. **GitHub Actions pousse par SSH, commande forcée sur le serveur** — un tag `vX.Y.Z` relance la CI complète et les
   tests de pile, pousse l'image de l'API, puis ouvre une connexion SSH dont la clé ne peut lancer que
   `deploy/remote-deploy.sh` (`command=…,restrict` dans `authorized_keys`). Avantages : rien ne se déploie sans les
   tests ; la clé volée ne donne pas un shell ; l'échec se lit dans l'onglet Actions. Inconvénients : un secret SSH
   dans GitHub ; un script shell de plus à tester.
2. **Le serveur tire lui-même (minuteur qui surveille GHCR, ou Watchtower)** — avantages : pas de clé SSH dans
   GitHub. Inconvénients : déploie ce qui est publié, pas ce qui a passé les tests ; un échec ne se voit que dans le
   journal du serveur ; les migrations et la sauvegarde qui les précède restent à orchestrer.
3. **Ansible ou Kamal** — avantages : outils éprouvés, retour arrière intégré (Kamal). Inconvénients : un outil de plus
   à apprendre et à épingler pour un seul serveur ; Kamal suppose un proxy et des conteneurs à sa façon.

### Construire les images

1. **API construite en CI et publiée sur GHCR (publique) ; site construit sur le serveur** — l'image de l'API est celle
   que les tests de pile ont lancée (même étiquette, retaguée) ; le site est construit sur le serveur avec les `SITE_*`
   du `.env` du serveur. Avantages : l'image testée est l'image déployée ; aucune donnée de l'éditeur dans une image
   publique. Inconvénients : le serveur construit le site à chaque déploiement (Node, quelques minutes).
2. **Tout construire en CI** — avantages : le serveur ne construit rien. Inconvénients : les `SITE_*` (nom de l'éditeur,
   hébergeur, adresse de contact) deviendraient des secrets de CI et l'image du site serait privée ou les exposerait.
3. **Tout construire sur le serveur** — avantages : rien à publier. Inconvénients : l'image de l'API contient torch et
   les poids des modèles ; la construire sur un petit VPS est lent, et ce n'est plus l'image testée.

### Sauvegarder

1. **`pg_dump` → `age` → `rclone` vers un stockage objet, rotation dans le script** — un fichier chiffré par sauvegarde,
   envoyé sous un nom provisoire puis renommé ; seule la clé publique est sur le serveur. Avantages : trois outils
   simples, installés dans une image dédiée (`deploy/backup/Dockerfile`) ; un fichier se restaure seul ; une sauvegarde
   coupée n'est jamais publiée. Inconvénients : chaque sauvegarde est complète (pas de déduplication) ; on perd au
   pire une journée.
2. **restic ou borg** — avantages : déduplication, rotation intégrée. Inconvénients : un dépôt propre à l'outil, son
   mot de passe à garder, un format à savoir relire dans cinq ans.
3. **Archivage continu (pgBackRest, WAL-G)** — avantages : restauration à la minute près. Inconvénients : configuration
   de PostgreSQL, deux choses à surveiller (bases complètes et journaux) ; disproportionné pour un site en préproduction.
4. **Instantanés du fournisseur** — avantages : rien à écrire. Inconvénients : même fournisseur que le serveur, non
   chiffrés par nous, rotation et restauration hors de notre contrôle.

### Tâches quotidiennes

1. **Minuteur systemd sur l'hôte (`deploy/systemd/`), un script qui lance chaque tâche dans un conteneur** — avantages :
   `Persistent=true` rattrape un jour manqué ; l'échec d'une étape écrit au mainteneur (`paroles ops job-failed`) ;
   rien de plus à installer. Inconvénients : la configuration vit hors des conteneurs (deux fichiers à copier).
2. **Procrastinate (ADR-0006)** — avantages : prévu par l'architecture. Inconvénients : installer et faire tourner un
   worker pour trois tâches par jour ; la sauvegarde doit de toute façon tourner hors de la base qu'elle sauvegarde.
3. **cron dans un conteneur** — inconvénients : pas de rattrapage, journaux à part.

### Démo

1. **Projet compose à part, dump public vérifié, sans clé** — `make demo` démarre l'image de l'API d'une release, le
   site et une base à eux (`docker-compose.demo.yml`, projet `paroles-demo`), et restaure une fois un dump publié avec
   sa somme de contrôle. Avantages : ne touche jamais la base de développement ; aucun secret ; démarre sans GPU.
   Inconvénients : la recherche n'a pas de colonnes « Pour » et « Contre » (pas de classifieur sans clé).
2. **Importer le jeu de départ et calculer les vecteurs au démarrage** — avantages : pas de dump à publier.
   Inconvénients : le calcul des vecteurs sur un processeur dépasse les 10 minutes.
3. **Classifieur NLI ou cassettes dans la démo** (texte de la feuille de route) — inconvénients : le NLI est réservé à
   l'évaluation (ADR-0017, résultats sous ceux de Mistral) ; les cassettes ne rejouent que les hypothèses enregistrées.

## Décision

**Déploiement** : option 1 de chaque famille.

- `.github/workflows/deploy.yml`, sur un tag `v*` : la CI complète (`ci.yml` appelé), puis `pytest -m stack` (images de
  production construites et lancées), puis l'image de l'API retaguée `ghcr.io/geriogerg/paroles-api:vX.Y.Z` et poussée,
  puis la connexion SSH (environnement `staging`, clé et `known_hosts` en secrets). Le jeton GHCR du job passe par
  l'entrée standard, sert à `docker login` et est oublié (`docker logout`) à la fin.
- `deploy/remote-deploy.sh` (commande forcée) : n'accepte que `deploy vX.Y.Z UTILISATEUR` ; récupère le tag, tire
  l'API, construit le site et l'image de sauvegarde ; **sauvegarde avant toute migration** (si
  `backend/migrations` change entre les deux tags) ; démarre (`migrate` puis le reste) et attend `/healthz` à travers
  Caddy. Si rien n'a migré, un échec ramène la release précédente. Si une migration a tourné, il ne relance **jamais**
  l'ancien code sur le nouveau schéma : il s'arrête et renvoie à `docs/ops/restore.md`. Une migration doit donc rester
  compatible avec la release précédente.
- `docker-compose.prod.yml` : `db` (réseau interne), `migrate` (une fois, puis `enable-app-role` et `seed`), `api`,
  `web`, `caddy` (TLS, mot de passe de préproduction, en-têtes de `security.caddy`), et sous le profil `ops` les
  conteneurs des tâches. Images épinglées à la version (test). Journaux par journald, gardés 89 jours au plus
  (`deploy/journald.conf`, un fichier par jour : une entrée a disparu avant 90 jours).
- Secrets : un `.env` sur le serveur, `chmod 600`, rempli à la main depuis `deploy/env.example`. SOPS n'est pas retenu
  (une seule personne, un seul serveur : un outil de plus sans gain).

**Sauvegardes** : `deploy/backup/backup.sh` dans l'image `paroles-backup`, chaque jour à 03 h 30 UTC
(`deploy/daily.sh`). La rotation garde la plus récente des 7 derniers jours qui en ont une, et la plus récente de
chacune des 4 dernières semaines ISO (lundi à dimanche, UTC) qui en ont une : avec une sauvegarde par jour,
aucune n'a plus de 21 jours, et il y en a dix au plus. La clé privée `age` reste hors du serveur.
`backup.sh restore` reconstruit une base vide **en entier ou pas du tout** : il déchiffre d'abord tout le fichier,
puis restaure en une transaction. Il affiche l'heure de la sauvegarde : les décisions de modération prises depuis se
retrouvent dans les journaux (`moderation_decided`, une ligne par décision) et se refont à la main. Après un changement
de la clé des adresses, l'ancienne clé est gardée hors du serveur aussi longtemps que les sauvegardes qui en ont
besoin (21 jours), puis détruite.

**Démo** : `make demo` (`scripts/demo.sh`). Le dump est fait par `backup.sh demo-dump`, sous le rôle de l'application,
avec les lignes des seules tables listées dans `deploy/backup/demo-tables.txt` ; il refuse une base qui contient une
prise de parole ou un passage non public, ou le compte d'une personne. On le fait donc depuis une base construite pour
la démo (quelques personnes importées du jeu de départ), jamais depuis la préproduction. `make demo` refuse un dump
dont la somme de contrôle ou la liste des tables diffère de ce qui est attendu.

## Conséquences

- Positives :
  - ce qui est déployé a passé la CI et les tests de pile ; le serveur de production entier (proxy, mot de passe, API,
    site, base restaurée d'une sauvegarde) est lancé par `backend/tests/stack/test_production_stack.py` ;
  - une sauvegarde se restaure : `backend/tests/integration/test_backup_restore.py` compare tables, colonnes, index,
    contraintes, fonctions, déclencheurs, extensions et droits avant et après, et vérifie qu'une clé fausse ou un
    fichier coupé ne laissent rien derrière eux ;
  - le déploiement se teste sans serveur (`backend/tests/unit/test_remote_deploy.py` : vrai dépôt git, `docker` et
    `curl` simulés) ;
  - aucun secret dans la démo ni dans une image publique.
- Négatives / dettes :
  - jusqu'à un jour de données perdu en cas de panne ; les décisions de modération de ce jour se refont à la main ;
  - pas de retour arrière automatique après une migration ;
  - le serveur reconstruit le site à chaque déploiement ;
  - ⚠️ le critère « `make demo` en moins de 10 minutes » n'est pas encore mesuré : aucun dump de démo ni aucune release
    ne sont publiés ;
  - ⚠️ l'image publique de l'API contient les poids de Qwen3-Embedding-0.6B et de bge-reranker-v2-m3 : leurs licences
    (annoncées Apache 2.0) permettent de les redistribuer, à vérifier avant la première release ;
  - la tâche de CI qui restaure le dernier dump de démo (texte de la feuille de route) n'existe pas : le test de pile
    restaure une sauvegarde fictive à la place.
- Suivi (conditions pour réviser cette décision) :
  - S17b, avec le mainteneur : VPS, domaine, stockage objet, SMTP, clés, secrets GitHub, GlitchTip et Langfuse, puis un
    premier tag ;
  - un exercice de restauration réel tous les trimestres (`docs/ops/restore.md`) ;
  - revoir l'archivage continu si l'on accepte des contributions de la communauté (perdre une journée de contributions
    coûterait plus) ;
  - revoir Procrastinate quand un worker sera nécessaire (transcription audio, ADR-0011).
