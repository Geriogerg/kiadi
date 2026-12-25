# Environnement de développement

Poste de développement : **macOS** (depuis le 4 décembre 2026). Les mêmes commandes `make` fonctionnent sous Linux,
en CI. Windows n'est plus pris en charge (décision du 4 décembre 2026).

Postgres tourne dans Docker ; l'API et le site tournent en natif pour un rechargement rapide.

## Outils

- Docker (Docker Desktop ou un moteur équivalent), uv, Node 24 et pnpm, make, git, jq (utilisé par les hooks de
  Claude Code). Facultatif : la GitHub CLI (`gh`), pour que Claude puisse lire la CI.
- macOS : `brew install uv jq gh` avec Homebrew ; Node 24 par un gestionnaire de versions (par exemple fnm), puis pnpm.
- `bash scripts/check-env.sh` vérifie les outils.

## Démarrage

1. Docker doit être lancé.
2. Copier `.env.example` vers `.env` et choisir **deux** mots de passe (voir « Deux rôles de base de données ») :
   celui du propriétaire (`POSTGRES_PASSWORD`, repris dans `PAROLES_DATABASE_URL`) et celui de l'application
   (`POSTGRES_APP_PASSWORD`, repris dans `PAROLES_APP_DATABASE_URL`).
3. Installer les dépendances :
   ```bash
   cd backend && uv sync --all-groups && uv run pre-commit install && cd ..
   cd frontend && pnpm install && cd ..
   ```
4. `make db`, puis `make migrate` (crée ou met à jour les tables, puis autorise le rôle de l'application à se
   connecter), puis `make seed` (crée les comptes robots, une fois), puis `make api` dans un autre terminal, puis
   `curl -s 127.0.0.1:8000/healthz`.
5. Charger les personnes : `cd backend && uv run paroles registry sync`.

## Jeu de départ : Assemblée nationale (ADR-0011, ADR-0040)

Les données réelles restent hors du dépôt (`data/raw/`, `data/seed/` et `data/cache/` sont ignorés par git). Pour
reconstruire le jeu de départ (adresse de l'archive relevée le 2 décembre 2026) :

```bash
mkdir -p data/raw/an/17 data/seed
curl -fL -o data/raw/an/17/syseron.xml.zip \
  https://data.assemblee-nationale.fr/static/openData/repository/17/vp/syceronbrut/syseron.xml.zip
cd backend
uv run paroles adapt an --zip ../data/raw/an/17/syseron.xml.zip --out ../data/seed/an-17.jsonl
uv run paroles import ../data/seed/an-17.jsonl --as bot:an --dry-run
uv run paroles import ../data/seed/an-17.jsonl --as bot:an
uv run paroles segment
```

**Les 16ᵉ et 15ᵉ législatures (S35, ADR-0040)** s'ajoutent de la même façon, une archive et un fichier par législature :

```bash
mkdir -p data/raw/an/16 data/raw/an/15
for l in 16 15; do
  curl -fL -o data/raw/an/$l/syseron.xml.zip \
    https://data.assemblee-nationale.fr/static/openData/repository/$l/vp/syceronbrut/syseron.xml.zip
done
cd backend
for l in 16 15; do
  uv run paroles adapt an --zip ../data/raw/an/$l/syseron.xml.zip --out ../data/seed/an-$l.jsonl
  uv run paroles import ../data/seed/an-$l.jsonl --as bot:an
done
uv sync --all-groups --extra ml              # si torch manque : un `uv sync` sans `--extra ml` l'enlève
uv run paroles index embed --device auto     # long : garder le Mac éveillé (macOS : `caffeinate -i` devant)
uv run paroles topics assign
```

Le serveur de l'Assemblée coupe souvent l'archive de la 15ᵉ (149 Mo) : la reprendre par morceaux espacés, ou par le
navigateur, puis la vérifier (`unzip -tq`). Le 25 décembre 2026, sur une base qui avait déjà la 17ᵉ :

| Législature | Séances lues | Prises de parole | Personnes | Mots |
|---|---|---|---|---|
| 17ᵉ | 688 | 2 436 | 17 | 0,73 M |
| 16ᵉ | 605 (dont 1 mal rangée, sans entrée) | 3 655 | 14 | 1,00 M |
| 15ᵉ | 1 562 | 8 061 | 12 | 2,52 M |

- L'import a pris 22 s pour la 16ᵉ et 47 s pour la 15ᵉ ; un second import n'a rien créé ni révisé.
- 25 145 passages de plus (30 228 en tout). Leurs vecteurs ont pris 2 h sur le GPU du Mac. Les thèmes
  prennent environ une minute, Mac éveillé : 9 695 des nouveaux passages en ont au moins un.
- La base passe de 86 à 395 Mo, dont 270 Mo pour les passages (80 Mo pour l'index des vecteurs).
- Recherche (`scripts/explain_search.py`, les quatre personnes qui ont le plus de passages, jusqu'à 5 215) : plein texte
  7 ms et vecteurs 9 ms dans la base (médianes ; au plus 46 et 20 ms), une recherche entière 0,11 s, sans le classement.
- Par l'API, classement compris (sept recherches, modèles chargés) : premier passage en 0,67 s et tout en 2,2 s
  (médianes ; au plus 0,68 et 2,3 s) ; à froid 3,4 s et 5,0 s ; la même recherche relancée 0,2 s. Cibles de S11 : 4 s et
  15 s.

Le 3 décembre 2026, la 17ᵉ seule donnait 681 séances et 1 936 prises de parole pour 17 personnes. La législature continue :
une archive plus récente en donne un peu plus. Les tests `slow` sur l'archive réelle et sur le jeu de départ sont
sautés tant que les fichiers sont absents. Détails de l'adaptateur : `docs/11-format-entree.md` §11.10.

L'import découpe en passages les prises de parole qu'il crée ou révise (S06, §3.3.3 de `docs/03-architecture.md`).
`paroles segment` découpe les autres : celles importées avant S06, ou celles dont les passages ont été coupés par des
règles plus anciennes (`SEGMENTER_VERSION`, ADR-0012). Relancé, il ne fait rien.

**Mise à jour d'une base antérieure à S06** : `make migrate` (migrations 0010 et 0011). Relancer ensuite les commandes
`paroles adapt an`, `paroles import` et `paroles segment` ci-dessus : les versions 2 à 5 de l'adaptateur retirent
des didascalies que la v1 laissait. Le 5 décembre 2026, sur la base de développement :
- l'import d'un jeu v2 sur une base v1 a révisé 546 prises de parole (537 pour leur texte, 9 pour leur horodatage) et
  en a laissé 1 402 inchangées ;
- `paroles segment` a découpé ces 1 402 prises de parole en 2 570 passages ;
- l'import du jeu v3 a ensuite révisé 38 prises de parole (espaces seulement), celui du jeu v4 une seule (son
  horodatage), et celui du jeu v5 aucune (même texte que la v4) ;
- au total : 4 479 passages, 236 mots au plus.

Depuis un jeu v1, l'écart avec la v5 (comme avec la v4) porte sur 539 prises de parole.

**Reconstruction après la version 6 de l'adaptateur (R09)** : la v6 garde toute la parole des députés (défenses
d'amendement, questions, rappels au règlement) et regroupe donc autrement les paragraphes. Un réimport sur la base
actuelle laisserait en ligne des prises de parole v5 que la v6 n'émet plus (constat M-06 ; R10 n'est pas fait) : on
reconstruit la base de développement depuis zéro. Rien n'en dépend encore : le jeu d'évaluation v1 ne contient que
des hypothèses, aucun jugement sur un passage. **Avec l'accord du mainteneur seulement** :

```bash
make down
docker volume rm paroles_pgdata        # efface la base de développement (et seulement elle)
make db && make migrate && make seed
cd backend
uv run paroles registry sync
uv run paroles adapt an --zip ../data/raw/an/17/syseron.xml.zip --out ../data/seed/an-17.jsonl
#   lire le rapport : « Speaker names not those of the registry » doit être 0, sinon corriger persons.yaml
uv run paroles import ../data/seed/an-17.jsonl --as bot:an --dry-run
uv run paroles import ../data/seed/an-17.jsonl --as bot:an
uv run paroles segment
uv run paroles index embed --device auto   # ou le lot GPU (docs/ops/gpu-batch.md)
```

Le 9 décembre 2026 (archive du 4 décembre, adaptateur v6), cela a donné :
- 688 séances lues et 2 436 prises de parole pour 17 personnes, dans 430 séances (v5 : 1 948 dans 420) ;
- 727 443 mots gardés, au lieu de 655 785 en v5 (+11 %) ;
- 0 nom d'orateur différent de ceux du registre, et 113 prises de parole de moins de 10 mots ;
- 5 083 passages (v5 : 4 479), de 234 mots au plus, tous recherchables ;
- `index embed --model qwen3-embedding-0.6b --device auto` (MPS) : 5 083 vecteurs.

Les quatre tests `slow` passent sur l'archive et le nouveau jeu.

## Deux rôles de base de données

Le développement utilise les mêmes droits que la production : l'application ne se connecte jamais avec le propriétaire.

| Rôle | Variable | Utilisé par | Peut |
|---|---|---|---|
| Propriétaire (`POSTGRES_USER`) | `PAROLES_DATABASE_URL` | `make migrate`, `make seed` | tout |
| `paroles_app` | `PAROLES_APP_DATABASE_URL` | `make api`, `paroles registry sync`, `paroles import`, `paroles ops purge`, `paroles moderation …`, `paroles admin add-moderator`, `paroles admin delete-account`, le worker, les tests | lire et écrire ; jamais modifier `revision` ni `audit_event`, ni le texte d'un passage, ni modifier ou supprimer une recherche (`claim_query`), ni réécrire une décision de modération, ni supprimer un signalement, une demande de droit de réponse ou un compte (`app_user` : une suppression de compte est une anonymisation ; seuls ses liens et ses sessions sont supprimés), ni créer de table |

Dans `.env` :

```
PAROLES_APP_DATABASE_URL=postgresql+psycopg://paroles_app:<mot de passe de l'application>@127.0.0.1:5432/paroles
POSTGRES_APP_PASSWORD=<le même mot de passe>
```

- Le port et le nom de la base sont ceux de `PAROLES_DATABASE_URL` ; seuls l'utilisateur (`paroles_app`) et le mot de passe changent.
- `POSTGRES_APP_PASSWORD` ne sert qu'à `make up-full` (l'API dans Docker joint la base par un autre nom d'hôte).
- `make migrate` applique les migrations puis lance `paroles admin enable-app-role`, qui donne ce mot de passe au rôle.
  Pour le changer : le modifier dans `.env`, puis relancer `make migrate`.
- Sans `PAROLES_APP_DATABASE_URL`, `make api` et `paroles registry sync` s'arrêtent avec le message
  `PAROLES_APP_DATABASE_URL is not set` : c'est voulu, il n'y a pas de repli sur le propriétaire.
- `password authentication failed for user "paroles_app"` : le mot de passe de `.env` n'est pas celui du rôle, relancer `make migrate`.
- Une `PAROLES_APP_DATABASE_URL` qui nomme un autre utilisateur que `paroles_app` (le propriétaire, par exemple) est
  refusée au démarrage (R15).

### Purge de rétention (R15)

```bash
cd backend && uv run paroles ops purge --dry-run   # compte ce qui partirait, ne change rien
cd backend && uv run paroles ops purge             # empreintes > 30 jours effacées, recherches et retours > 12 mois supprimés,
                                                   # signalements clos depuis plus de 3 ans supprimés (leurs décisions restent),
                                                   # demandes de droit de réponse refusées depuis plus de 3 ans supprimées,
                                                   # auteur des réponses publiées depuis plus de 3 ans effacé (la réponse reste),
                                                   # liens de connexion et sessions supprimés le lendemain de leur fin (S19),
                                                   # copies des pages lues par le worker (S21, ci-dessous)
```

La commande tourne avec `paroles_app` et appelle la fonction `purge_expired_client_data()` du propriétaire
(migrations 0018, 0020, 0026, 0028, 0030 à 0032) : les durées de `docs/legal/retention.md` et l'horloge sont celles de la base, la commande ne choisit
rien. En production, la tâche du jour la lance (`docs/ops/deploy.md`). Tout se fait dans une transaction : une première purge sur une base
qui a déjà des mois de recherches en supprime beaucoup d'un coup et verrouille ces lignes jusqu'à la fin ; la lancer
en heure creuse, puis `VACUUM ANALYZE claim_query`.

Depuis S21, la même commande purge aussi les **copies des pages** lues par le worker (`PAROLES_SNAPSHOT_DIR`,
section « Vérification des contributions ») : la preuve d'une contribution retirée ou refusée par la vérification
automatique, celle d'une contribution refusée par la modération six mois après la décision (le temps d'un recours,
S25), toute copie de plus
de `PAROLES_SNAPSHOT_RETENTION_DAYS` jours (son archive passe à `expired`), puis les fichiers qu'aucune ligne ne
désigne plus, un jour après leur écriture. Cette partie tourne avec `paroles_app` lui-même (la durée est un
réglage), et touche aux fichiers seulement après la validation de la transaction ; `--dry-run` les compte sans rien
effacer.

`make help` liste toutes les cibles.

## Passer plus tard à un Postgres hébergé (S35)

> **Pas fait, pas essayé.** Rien n'est hébergé avant S17b (ADR-0030), et ADR-0029 prévoit Postgres sur le serveur, dans
> Docker. Ce guide dit ce qu'il faudrait vérifier et faire pour confier la base à un hébergeur (Supabase, Neon,
> Scaleway, OVHcloud…). Ce serait un nouvel ADR, car les données des comptes changeraient de sous-traitant.

### 1. Vérifier l'hébergeur avant tout

Sur une base d'essai vide, avec le compte que l'hébergeur donne :

```sql
SHOW server_version_num;                                                -- 180000 ou plus
SELECT name, default_version FROM pg_available_extensions
 WHERE name IN ('vector', 'unaccent', 'pg_trgm');                       -- trois lignes, vector 0.8 ou plus
SELECT rolcreaterole FROM pg_roles WHERE rolname = current_user;        -- t
```

| Condition | Pourquoi |
|---|---|
| **PostgreSQL 18** | Les identifiants viennent de `uuidv7()`, une fonction de Postgres 18 : sur une version 17, la première migration échoue. ⚠️ À vérifier d'abord : le 25 décembre 2026, rien ne confirmait la version 18 chez Supabase (son journal parlait de la 17) ; Neon l'annonce par défaut pour ses nouveaux projets. |
| `vector` 0.8 ou plus | `halfvec`, et le parcours itératif de l'index HNSW (`hnsw.iterative_scan`), sans lequel une recherche filtrée par personne perd des résultats. |
| `unaccent`, `pg_trgm` | La configuration plein texte `paroles_fr` (créée par la migration 0001) et la recherche de noms. Les trois extensions doivent être dans le schéma `public` : ne pas les activer d'avance dans un autre schéma. |
| Le droit de créer un rôle | La migration 0002 crée `paroles_app`. Sinon, le créer à la main : `CREATE ROLE paroles_app NOLOGIN;`. |
| Une région de l'Union européenne | Adresses de courriel (chiffrées), sessions, signalements : hébergeur à ajouter à la politique de confidentialité et à la checklist juridique, avec un contrat de sous-traitance. |

**Connexion** : directe, ou par un répartiteur en mode session. L'application refuse un autre utilisateur que
`paroles_app` ; un répartiteur qui veut un nom comme `paroles_app.projet` (⚠️ celui de Supabase) ne convient donc pas. Le
mode transaction n'est pas essayé.

**Chez Supabase** ⚠️ : désactiver l'API de données (_Data API_) du projet. Elle publie les tables du schéma `public`, et les
nôtres n'ont pas de règles par ligne (RLS) : c'est notre API qui filtre ce qui est public.

### 2. Déplacer la base

Sans compte ni contribution à garder, il est plus simple de ne rien déplacer : adresses de la nouvelle base dans `.env`,
puis `make migrate`, `make seed`, `registry sync`, les imports, `segment` et `index embed` (section « Jeu de départ »).

Sinon, une copie. Elle contient les données des comptes : jamais dans le dépôt (`data/` est ignoré par git), à effacer
ensuite. Arrêter l'API et le worker, puis :

```bash
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" --format=custom "$POSTGRES_DB"' > data/paroles.dump
# Sur la base hébergée, vide, avec le propriétaire (PGPASSWORD dans l'environnement, jamais dans la commande) :
psql "host=HÔTE dbname=BASE user=PROPRIÉTAIRE sslmode=require" -c 'CREATE ROLE paroles_app NOLOGIN'
pg_restore --no-owner --no-comments --single-transaction --exit-on-error \
  --dbname="host=HÔTE dbname=BASE user=PROPRIÉTAIRE sslmode=require" data/paroles.dump
psql "host=HÔTE dbname=BASE user=PROPRIÉTAIRE sslmode=require" -c ANALYZE
```

- `pg_dump` et `pg_restore` de la version 18. Tout passe ou rien ne passe (`--single-transaction`).
- `--no-comments` : le commentaire d'une extension appartient à l'hébergeur, et le restaurer ferait tout échouer. Nos
  migrations n'en écrivent aucun.

Puis, dans `.env`, les deux adresses avec `?sslmode=require` à la fin, et `make migrate` : il n'applique aucune
migration, mais donne son mot de passe à `paroles_app`.

### 3. Vérifier après

- `cd backend && uv run alembic current` donne la dernière migration, et les nombres de `person`, `statement` et
  `passage` sont ceux d'avant.
- `uv run python ../scripts/explain_search.py` : les deux recherches, et la durée d'une recherche entière. La distance
  entre l'API et la base s'ajoute à chaque requête : mettre les deux dans la même région.
- Les sauvegardes : `deploy/backup/backup.sh` lit le nom de la base jusqu'à la fin de l'adresse. Lui donner une adresse
  **sans** `?sslmode=require`, et `PGSSLMODE=require` dans son environnement. Garder ces sauvegardes, chiffrées et hors
  de l'hébergeur, même s'il en fait aussi.

## Signalements, droit de réponse et modération (S15, ADR-0027)

### Réglages

- **Clé de chiffrement** `PAROLES_PII_KEY` : elle chiffre l'adresse e-mail de l'auteur d'un signalement ou d'une
  demande de réponse. Sans elle, `POST /v1/reports` et `POST /v1/replies` répondent 503 et les formulaires du site
  disent que le service n'est pas disponible. La créer une fois, la mettre dans `.env`, ne jamais la committer :

  ```bash
  cd backend && uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```

  La perdre, ou la changer, rend illisibles les adresses déjà enregistrées : `show` affiche alors le reste de la
  demande avec « Address: unreadable with the key of this server ». Pour la changer sans rien perdre :
  « Changer la clé des adresses e-mail » plus bas (S16).
- **E-mails** `PAROLES_MAIL_BACKEND` : `console` (défaut) n'envoie rien et journalise seulement qu'un message
  partirait, sans adresse ni contenu ; la demande est alors notée comme accusée. Pour un lien de connexion (S19), il
  journalise aussi le lien, jamais l'adresse (« Comptes » plus bas). `smtp` demande `PAROLES_SMTP_HOST` et
  `PAROLES_MAIL_FROM`. Les liens des messages partent de `PAROLES_PUBLIC_SITE_URL`. La production exige la clé,
  `smtp`, l'hôte, l'expéditeur et l'adresse du site en `https`, et refuse un compte SMTP sans TLS. Une configuration
  refusée dit ce qui manque sans jamais afficher une valeur lue.
- **Limite** : 5 signalements et 5 demandes de réponse par heure et par client (`PAROLES_REPORT_RATE_LIMIT`,
  `PAROLES_REPORT_RATE_WINDOW_S`).
- **Pages légales** : `/mentions-legales`, `/confidentialite`, `/cgu` et `/contact-dsa` affichent
  `docs/legal/pages/*.md`, lus **à la construction** du site comme la méthodologie. Les marques `{{SITE_PUBLISHER}}`,
  `{{SITE_PUBLICATION_DIRECTOR}}`, `{{SITE_HOST}}` et `{{SITE_CONTACT_EMAIL}}` sont remplacées par les variables
  d'environnement du même nom, lues à la construction (`make web` les prend dans le shell ; l'image `web` les reçoit
  en arguments de construction) ; une variable absente s'affiche « [à compléter] ». Ces textes sont des projets, à
  faire relire par un juriste.

### Traiter la file

Toutes les commandes tournent avec `paroles_app` et nomment le modérateur par `--as`.

```bash
cd backend
uv run paroles admin add-moderator <pseudonyme>             # une fois : crée le compte de modération et demande l'adresse
                                                            # avec laquelle il se connecte au site (S25 ; demande
                                                            # PAROLES_AUTH_SECRET et PAROLES_PII_KEY) ; relancée pour un
                                                            # compte sans adresse, elle lui en donne une
uv run paroles moderation queue                             # signalements ouverts (prioritaires d'abord), puis demandes de réponse
uv run paroles moderation queue --status rejected --category defamation   # filtres ; alors sans les demandes de réponse
uv run paroles moderation show <id du signalement> --as <pseudonyme>      # explication, nom, adresse ; lecture notée dans l'audit
uv run paroles moderation hide <id de la prise de parole> --as <pseudonyme> \
    --facts "<ce qui a été constaté>" --ground "<la règle ou la loi>" [--report <id du signalement>]
uv run paroles moderation restore <id de la prise de parole> --as … --facts … --ground …
uv run paroles moderation remove-legal <id de la prise de parole> --as … --facts … --ground … [--report …]
uv run paroles moderation reject <id du signalement> --as … --facts … --ground …
uv run paroles moderation acknowledge-pending               # renvoie les accusés de réception qui ne sont pas partis
uv run paroles moderation notify-pending                    # renvoie les décisions non parties : aux contributeurs (S25),
                                                            # puis aux auteurs de signalements (S25c)
uv run paroles moderation reply show <id de la demande> --as <pseudonyme>
uv run paroles moderation reply verify <id> --as … --means "<comment le demandeur a été vérifié>"
uv run paroles moderation reply publish <id> --as …
uv run paroles moderation reply refuse <id> --as … --reason "<pourquoi>"
```

- `hide`, `restore` et `remove-legal` sont refusées sans `--facts` et `--ground` : rien n'est écrit. Une prise de
  parole masquée quitte aussitôt la recherche, les listes, sa page et son historique ; `restore` la remet en ligne.
  `remove-legal` est définitif pour l'application : `restore` ne le lève pas, et un nouvel import ne touche plus la
  prise de parole (l'entrée est comptée `withheld`), ni ne recrée les mêmes mots de la même personne sous un autre
  identifiant ou depuis une autre source. Un import ne révise pas non plus une prise de parole écrite par une contribution
  (S21) : son entrée est comptée `withheld` elle aussi.
- Après un `restore`, si la prise de parole a été corrigée par un import pendant qu'elle était masquée, ses passages
  n'ont ni vecteur ni thème : lancer `paroles index embed`, puis `paroles topics assign` (la commande le rappelle).
- `reply publish` est refusée si la prise de parole n'est plus publique : la remettre en ligne d'abord, ou refuser la
  réponse.
- `--report` nomme le signalement auquel la décision répond. Depuis S25c, `hide` et `remove-legal` closent **tous**
  les signalements ouverts de la prise de parole, et chaque auteur qui a donné une adresse reçoit la décision (son
  fondement, jamais les faits) ; `reject` est une décision comme les autres (`reject_report`), dite elle aussi. Les
  faits sont envoyés au contributeur d'un propos de la communauté : n'y nommez pas qui a signalé (des motifs qui
  contiennent le nom ou l'adresse d'un auteur de signalement sont refusés). Le site fait la même chose (« Sur le site »
  ci-dessous).
- `acknowledge-pending` sort avec le code 1 s'il reste un accusé non envoyé ou une adresse illisible (clé changée) ;
  `notify-pending` de même pour les décisions non parties.
- Les faits, le fondement, le moyen de vérification et le motif d'un refus ne sont jamais publics. L'historique public
  d'une prise de parole dit seulement qu'elle a été modérée, signé « la modération » : le modérateur n'y est pas nommé.
- Dans la file, une demande de réponse reçue depuis plus de deux jours est marquée `J+2`, vérifiée ou non, jusqu'à sa
  publication ou son refus : la réponse est due dans les trois jours de sa réception ⚠️ (à confirmer par le juriste).

## Comptes (S19, ADR-0032)

### Se connecter en local

1. Mettre dans `.env` les deux clés (ne jamais les committer) :
   - `PAROLES_PII_KEY` (la même que pour les signalements, plus haut) : elle chiffre l'adresse d'un compte ;
   - `PAROLES_AUTH_SECRET` : la clé de l'empreinte par laquelle un compte est retrouvé
     (`openssl rand -hex 32`). La changer perd tous les comptes, jusqu'à ce que les empreintes soient recalculées
     (rien ne le fait encore, ADR-0032 : ne pas la changer).

   Sans l'une des deux, les routes de compte répondent 503 et les pages le disent.
2. `make migrate` si ce n'est pas fait (migrations 0029 à 0032), puis `make api` et `make web`.
3. Ouvrir `http://localhost:3000/inscription`, choisir une adresse (une adresse de test, `@example.org`, suffit :
   rien n'est envoyé) et un pseudonyme, accepter les CGU.
4. Avec `PAROLES_MAIL_BACKEND=console` (défaut), le terminal de `make api` imprime le lien du courriel
   dans une ligne JSON `mail_not_sent`, sous la clé `"link"` (`"link": "http://localhost:3000/connexion/lien#…"`) : l'ouvrir dans le même navigateur, puis cliquer
   sur « Me connecter ». Le compte est créé à ce moment-là. Seule la console imprime un lien : un vrai serveur de
   courriel ne le voit que dans le message.

Le site et l'API doivent partager le même hôte pour que le cookie de session suive : `localhost` des deux côtés
(c'est ce que font `make web` et `PAROLES_API_CORS_ORIGINS` par défaut). Un site ouvert sur `127.0.0.1:3000` avec
l'API sur `localhost:8000` ne garde pas la session. En http, le cookie s'appelle `paroles_session` ; derrière https,
`__Host-paroles_session`, marqué `Secure`.

### Réglages

| Variable | Effet | Défaut |
|---|---|---|
| `PAROLES_AUTH_SECRET` | Clé de l'empreinte des adresses (HMAC) | Aucune : comptes indisponibles (503) |
| `PAROLES_LOGIN_LINK_TTL_S` | Durée de validité d'un lien envoyé | 900 (15 minutes) |
| `PAROLES_SESSION_TTL_S` | Durée d'une session | 2 592 000 (30 jours) |
| `PAROLES_LINK_CLIENT_LIMIT`, `PAROLES_LINK_CLIENT_WINDOW_S` | Demandes de lien d'un même client dans la fenêtre (un jour au plus), inscription et connexion ensemble ; au-delà, 429 | 10 par heure |
| `PAROLES_LINK_ADDRESS_HOURLY_LIMIT`, `PAROLES_LINK_ADDRESS_DAILY_LIMIT` | Liens envoyés à une même adresse (comptés pareil, qu'elle ait un compte ou non) ; au-delà, la même réponse 202, sans courriel : rien ne dit que la limite est atteinte (la demande compte encore pour la limite du client) | 3 par heure, 6 par jour |

Les requêtes de compte qui changent quelque chose (inscription, demande de lien, ouverture de session, déconnexion,
export, suppression) doivent venir d'une origine de `PAROLES_API_CORS_ORIGINS` ou de celle de
`PAROLES_PUBLIC_SITE_URL` (en-tête `Origin`), sinon 403 : un `curl` sans `-H "Origin: http://localhost:3000"` est
refusé. Les autres routes ne regardent pas l'`Origin`. Une origine s'écrit comme le navigateur l'envoie : en
minuscules, sans `:80` ni `:443`, une adresse IPv6 abrégée entre crochets (`http://[::1]:3000`), un nom accentué en
punycode (`xn--…`), une adresse IPv4 en quatre nombres ; une origine CORS écrite autrement empêche l'API de
démarrer. `PAROLES_PUBLIC_SITE_URL` suit la même règle et peut avoir un chemin, mais ni requête, ni fragment, ni
identifiants.

### Profil public (S25)

Le profil `/contributeur/<pseudonyme>` est public par défaut. La case « Montrer mon profil public » de `/compte` le
masque (`POST /v1/account/profile`, `{"public_profile": false}`) : il répond alors comme un pseudonyme inconnu. Les
propos publiés nomment toujours leur contributeur. Un compte de modération n'a pas de profil (403).

### Supprimer un compte à la place de son titulaire

```bash
cd backend && uv run paroles admin delete-account HANDLE_OU_ID --as MODÉRATEUR
```

Même effet que la suppression depuis `/compte` : pseudonyme remplacé par `deleted-user-…`, adresse effacée, liens
et sessions supprimés, audit `app_user.deleted` au nom du modérateur, et une ligne `account_deleted` (identifiant du
compte seulement) dans le journal. Un compte robot est refusé ; un compte déjà supprimé ne change pas
(« Nothing to do »). Depuis S21, l'ancien pseudonyme n'est jamais redonné (son empreinte reste dans
`retired_handle`) : la commande, comme `admin add-moderator`, refuse de tourner sans `PAROLES_AUTH_SECRET`.

## Contributions (S20, ADR-0033)

Un compte propose les paroles d'une personne avec l'adresse de leur source ; la proposition est gardée comme une
entrée `paroles.statement/1` et **attend** en `submitted` que le worker la vérifie (section suivante) : jusque-là,
rien n'est publié, aucune source ni prise de parole n'est écrite. Prérequis : les comptes marchent (section
précédente) et `make migrate` a appliqué la migration 0033.

### Depuis le site (S24, ADR-0035)

Avec `make api`, `make web` et `make worker` lancés, connecté (`/connexion`) :

- **Contribuer** (lien de l'en-tête, `/contribuer`) : la source, les mots, la personne, puis un récapitulatif et
  l'envoi. La page de la contribution s'ouvre (`/compte/contributions/<id>`) et se relit toutes les 2 s tant que
  le worker la vérifie ; elle dit l'état et chaque contrôle en français. Un refus de l'API s'affiche à côté du
  champ concerné, à son étape.
- **Les CGU du 22 décembre 2026** (S25c : le recours, la suite donnée aux signalements ; celles du 18 décembre
  ouvraient les contributions) : un compte qui a accepté une version plus ancienne les accepte une fois, depuis
  l'encadré qui s'affiche à l'envoi (`POST /v1/account/terms`). Votre compte local est dans ce cas.
- **Mes contributions** (`/compte/contributions`, lien de « Mon compte ») : la liste, les plus récentes d'abord.
- **Proposer une personne** (`/contribuer/personne`) : elle attend en `submitted` qu'un modérateur la décide
  (S25) ; le worker ne la prend pas. Un QID déjà présent renvoie vers sa fiche.
- **Profil public** : `/contributeur/<pseudonyme>`, lié depuis chaque propos de la communauté.
- **Recherche** : la case « Inclure les contributions non vérifiées » ajoute les propos `unverifiable`.
- **Règles** : `/contribuer/regles`, rendue depuis `docs/contribuer.md` à la construction du site.

Le worker publie au nom du robot `bot:registry` pour l'éditeur d'une source : sans `make seed`, une contribution
à publier reste en attente (`ConfigurationError` dans les journaux du worker).

### Essayer avec curl

Le cookie de session est gardé dans un fichier temporaire (il vaut une session : ne pas le committer, ne pas le
coller ailleurs). Toute requête qui change quelque chose porte l'`Origin` du site, sinon 403.

```bash
API=http://localhost:8000
ORIGIN="Origin: http://localhost:3000"
JAR=$(mktemp)

# 1. Demander un lien pour un compte existant (créé depuis /inscription), puis copier le jeton :
#    la partie après « # » du lien que `make api` imprime (ligne `mail_not_sent`, clé "link").
curl -s -X POST "$API/v1/auth/login-link" -H "$ORIGIN" -H 'Content-Type: application/json' \
  -d '{"email": "moi@example.org"}'
TOKEN=…   # coller le jeton
curl -s -X POST "$API/v1/auth/session" -H "$ORIGIN" -H 'Content-Type: application/json' \
  -c "$JAR" -d "{\"token\": \"$TOKEN\"}"

# 2. Choisir une personne active (son identifiant).
curl -s "$API/v1/persons?q=nom" | python3 -m json.tool

# 3. Proposer ses paroles : 201, la contribution en `submitted`, et son adresse dans `Location`.
curl -s -X POST "$API/v1/contributions" -H "$ORIGIN" -H 'Content-Type: application/json' -b "$JAR" -d '{
  "kind": "add_statement", "version": 1,
  "person_id": "UUID-DE-LA-PERSONNE",
  "text": "Les mots exacts de la personne.",
  "language": "fr",
  "spoken_at": "2026-03",
  "source": {"url": "https://www.example.org/page", "kind": "speech_text"}
}'

# 4. Ses contributions, les plus récentes d'abord (`?limit=` jusqu'à 50, `?cursor=` pour la page suivante),
#    puis une seule. Après le worker (S21) : `checks` (les contrôles de la décision : sorte, résultat, code),
#    `statement_id` (la prise de parole publiée), et `attempts` tant qu'elle attend.
curl -s "$API/v1/contributions" -b "$JAR" | python3 -m json.tool
curl -s "$API/v1/contributions/ID" -b "$JAR" | python3 -m json.tool

# 5. La retirer tant qu'elle attend : 200 et `withdrawn` ; une seconde fois, 409.
curl -s -X POST "$API/v1/contributions/ID/withdrawal" -H "$ORIGIN" -b "$JAR"

rm "$JAR"
```

Ce que l'API refuse (422, sur le champ en cause, sans répéter ce qui a été envoyé) :

- une source qui n'est pas la page d'un site public : autre chose que `http(s)`, une adresse IP, un nom sans
  domaine public (`localhost`, `.local`, `.test`, `.internal`…), des identifiants (`user@`), un port. L'adresse est
  gardée sans fragment ni paramètres de suivi (`utm_*`, `fbclid`, `gclid`…) ;
- un fichier : il n'y a pas de champ pour en envoyer un (`extra="forbid"`) ;
- une citation plus longue que `PAROLES_CONTRIBUTION_MAX_QUOTE_CHARS` ;
- `kind` `audio` ou `video` sans `timestamp` (`{"start_ms": …, "end_ms": …}`, dans les 24 premières heures), ou un
  `timestamp` pour une source écrite ;
- une personne qui n'est pas active sur le site (même réponse qu'une personne inconnue).

Une contribution d'un autre compte répond 404, comme une contribution qui n'existe pas. Au-delà de la limite,
429 avec `Retry-After` (les contributions retirées comptent) ; un compte régulier (30 jours, 10 contributions
publiées, rien de masqué, ni contradiction ni refus depuis 90 jours) en a 100 au lieu de 20. La suppression d'un
compte retire ses contributions qui attendaient encore (« withdrawn: its account was deleted »).

### Réglages

| Variable | Effet | Défaut |
|---|---|---|
| `PAROLES_CONTRIBUTION_MAX_QUOTE_CHARS` | Longueur maximale d'une citation proposée (caractères, espaces du bord retirés) ; au plus la limite du format, et 4 octets par caractère doivent tenir dans `PAROLES_MAX_BODY_BYTES` | 3 000 |
| `PAROLES_CONTRIBUTION_LIMIT`, `PAROLES_CONTRIBUTION_WINDOW_S` | Contributions d'un nouveau compte dans la fenêtre ; au-delà, 429 | 20 par 24 heures |
| `PAROLES_CONTRIBUTION_LIMIT_REGULAR` | Contributions d'un compte régulier dans la même fenêtre (S21) | 100 |

### Décider les contributions retenues et les personnes proposées, sur le site (S25, ADR-0036)

La vérification automatique retient pour une personne ce qu'elle ne peut pas confirmer seule (des mots hors
guillemets, une page réservée aux abonnés, le tweet d'un compte non vérifié, un son ou une vidéo…). Le compte de
modération les décide sur le site ; aucune commande ne le fait.

1. Une fois : `uv run paroles admin add-moderator <pseudonyme>` et l'adresse du compte de modération (une autre que
   celle de votre compte de contributeur : un compte de modération ne contribue pas).
2. Prérequis de l'API : `PAROLES_PII_KEY` (les décisions partent par courriel), le registre des éditeurs lisible
   (`data/registry/publishers.yaml`, `PAROLES_REGISTRY_DIR`) et le dossier des copies du worker
   (`PAROLES_SNAPSHOT_DIR`, le même que `make worker`). Sans la clé ou sans le registre, les routes de modération
   répondent 503. Sans le dossier des copies (ou avec un autre que celui du worker), l'API démarre, mais chaque copie
   se lit comme partie : la relecture dit que la copie gardée n'est plus lisible (`copy_gone`), et il ne reste que
   le refus.
   `make up-full` monte le registre et le volume `snapshots` dans l'API, en lecture seule.
3. Se connecter depuis `/connexion` avec cette adresse (en local, le lien est imprimé par `make api`, ligne
   `mail_not_sent`). L'en-tête montre alors « Modération » (et plus « Contribuer »). Chaque connexion d'un compte de
   modération est inscrite au journal d'audit.
4. `/moderation` liste les contributions retenues, les plus anciennes d'abord, avec ce qui les a retenues. La page
   d'une contribution montre la proposition, ses vérifications en mots, les propos du site qu'elle recouvre, la
   copie gardée et les décisions passées.
5. **Approuver** : « Relire la copie gardée » relance les vérifications sur la copie que le worker a gardée (jamais
   sur la page telle qu'elle est aujourd'hui ; rien n'est écrit), puis montre les mots qui seraient publiés et les
   attestations à cocher. Écrire les faits et la règle appliquée, cocher, puis « Approuver et publier » : le propos est
   publié au niveau `human_verified`. Si la relecture dit qu'aucune approbation n'est possible (mots contredits,
   copie absente, recouvrement d'un propos masqué…), il ne reste que le refus.
6. **Refuser** : les faits et la règle appliquée, puis « Refuser ». La contribution d'un compte supprimé depuis ne
   peut qu'être refusée.
   **Un son ou une vidéo** (S22, ADR-0039) : aucune transcription n'est branchée et le worker ne lit jamais un
   enregistrement ; la ligne « Moment » donne le début et la fin, et « Ouvrir l'enregistrement à 1:05 » l'ouvre à
   ce moment pour YouTube, Vimeo ou un fichier son ou vidéo (ailleurs, Dailymotion compris, aller au moment à la
   main). Écouter, puis approuver les mots du contributeur avec les deux attestations (lus ou entendus à la
   source, ce sont les mots de la personne), ou refuser. Pour essayer en local : proposer une vidéo à une adresse
   YouTube inventée (`https://www.youtube.com/watch?v=Inventee01`, rien n'est téléchargé) avec un moment, puis
   `make worker` ; la proposition attend dans `/moderation`. Publiée, elle montre son moment sur sa page, dans la
   recherche, la chronologie de la personne et le profil du contributeur.
7. Le contributeur reçoit la décision par courriel (en local : imprimé par `make api`) et la lit sur la page de sa
   contribution. Un envoi qui a échoué repart avec `uv run paroles moderation notify-pending` (chaque jour en
   production).
8. **Les personnes proposées** (S25b) attendent sous la file, dans « Personnes proposées ». Leur page
   (`/moderation/personne/<id>`) montre la proposition ; le champ « Élément Wikidata » est prérempli avec celui du
   contributeur. « Lire l'élément Wikidata » lit l'élément **maintenant** (l'API appelle Wikidata elle-même : il faut
   une connexion ; Wikidata injoignable, 503 et la page le dit) : ses noms, s'il est un être humain, ses pays, ses
   partis, sa référence de député à l'Assemblée s'il en a une (avec le lien de la page de l'Assemblée pour cette
   référence : y vérifier que c'est la même personne), et la personne du site qui porte déjà l'élément ou la
   référence. Choisir le nom affiché parmi ses noms, le type de personne,
   écrire les deux motifs, puis « Ajouter la personne au site » : la personne est créée (couche `community`), on peut
   la chercher et proposer ses propos. Ni alias d'attribution ni compte X vérifié : pour en donner, l'inscrire dans
   `data/registry/persons.yaml` (`registry sync` l'adopte, même identifiant). La référence de l'élément à l'Assemblée
   nationale (P4123) est gardée : le prochain `paroles adapt an` puis `paroles import` lui attribuent ses
   interventions (jamais une que le compte rendu nomme autrement que par son nom affiché). Un élément qui n'est pas un être humain, un nom qui n'est pas un de
   ses libellés, un élément déjà sur le site, ou dont la référence de l'Assemblée est déjà celle d'une autre
   personne : refusé, la page dit pourquoi (avec le lien de la personne quand le site la montre). Si Wikidata change
   la référence entre la lecture et l'ajout, rien n'est enregistré : relire l'élément.

Tant que le mainteneur est seul, il relit ses propres contributions (ADR-0036). Pour essayer : proposer depuis le
compte de contributeur des mots hors guillemets d'une page, lancer `uv run paroles contributions work --once`, puis
décider depuis une autre fenêtre de navigation privée connectée au compte de modération.

### Recours, signalements et retours de classement, sur le site (S25c, ADR-0036)

La migration 0039 est nécessaire (`make migrate`). Ces pages demandent `PAROLES_PII_KEY` (sinon 503), ni le registre
ni Wikidata.

- **La page `/moderation`** commence par le nombre de ce qui attend dans chaque section (`GET /v1/moderation/queue`) ;
  chaque section se charge seule.
- **Recours** : sur la page de sa contribution, le contributeur conteste une décision prise par une personne (un
  refus, ou le masquage d'un propos publié), une fois, jusqu'à la date que la page et le courriel donnent (six mois,
  `APPEAL_WINDOW_MONTHS`). Une contribution ou une personne refusée revient dans sa file, marquée comme recours, et se
  décide comme avant : l'approuver renverse le refus, la refuser le maintient. Le recours d'un propos masqué est dans
  « Recours contre un masquage » (`/moderation/recours/<id>`) : rétablir le propos ou maintenir le masquage, avec
  les deux motifs. La réponse est définitive sur le site. Après un rétablissement, lancer `paroles index embed` puis
  `paroles topics assign` si la page le demande. Un retrait pour raison légale et un refus automatique ne se
  contestent pas sur le site.
- **Signalements** (`/moderation/signalements`, `/moderation/signalement/<id>`) : la liste ne montre ni le nom ni
  l'explication. « Lire le signalement » les montre (lecture notée dans l'audit, le signalement passe « en examen ») ;
  l'adresse n'est jamais montrée, seulement si elle existe. Puis masquer, retirer pour raison légale ou rejeter, avec
  les deux motifs (les faits vont au contributeur, le fondement aussi à l'auteur du signalement). Un masquage clôt
  tous les signalements ouverts du propos.
- **Retours sur un classement** (`/moderation/retours`) : chaque « ce classement me semble faux », avec le passage, le
  classement et sa méthode, et l'hypothèse tant que la recherche est gardée. « Garder pour l'évaluation » ou
  « Sans suite » (le commentaire est effacé aussitôt) ; l'onglet « Gardés » les retrouve. Un retour gardé
  n'est jamais copié tel quel dans le jeu d'évaluation : seulement son passage et un classement corrigé, avec une
  hypothèse réécrite.
- Les décisions partent par courriel après la validation (en local : imprimées par `make api`) ; celles qui ne
  partent pas repartent avec `uv run paroles moderation notify-pending`.

## Vérification des contributions (S21, ADR-0034)

Le **worker** prend les contributions qui attendent (`submitted`), dans l'ordre où leur tour vient, lit la page de
leur source (ou, pour un tweet, la réponse d'oEmbed), puis publie, refuse ou met en relecture chacune. Il tourne à
côté de l'API, sur la même base, avec le rôle `paroles_app`. Prérequis : `make migrate` (migrations jusqu'à 0037)
et `make seed` (le compte `bot:registry` crée les éditeurs que le worker rencontre).

```bash
make worker                                               # tourne jusqu'à Ctrl+C ; attend 30 s quand rien n'attend
cd backend && uv run paroles contributions work --once    # vérifie ce qui attend maintenant, puis s'arrête
uv run paroles contributions work --interval 5            # attend 5 s, et non 30, entre deux tours à vide
```

`--once` imprime un compte (« 2 contributions checked: 1 awaiting_review, 1 published. » ou « No contribution to
check. »). Sans `--once`, Ctrl+C ou `SIGTERM` (`docker compose stop worker`) arrête le worker une fois décidée la
contribution en cours. `make up-full` lance aussi le service `worker` de Compose (registre monté en lecture seule,
copies dans le volume `snapshots`). Le serveur (`docker-compose.prod.yml`) n'a pas encore de worker : il viendra
avec S17b.

Ce que fait une tentative :

1. **La prendre**, dans une transaction courte : le compte d'abord (`users.hold`, compte supprimé ?), puis la
   contribution (toujours `submitted` ?), puis l'étape `pipeline_step(contribution, verify)` : une tentative de plus,
   `running`. Rien d'autre n'est écrit : la contribution reste `submitted` jusqu'à sa décision, et son auteur peut
   encore la retirer.
2. **Lire la page, hors de toute transaction** (20 s, plus 10 s pour en extraire le texte) : par le même lecteur que
   les vérifications de S21 (adresses publiques seulement, robots.txt respecté, jamais une adresse X), puis une
   copie compressée du corps reçu dans `data/snapshots/staging/`. Une source audio ou vidéo n'est jamais
   téléchargée : elle part en relecture. Un tweet n'est jamais lu comme une page : le worker demande le tweet à
   `https://publish.x.com/oembed` (section suivante), en 20 s au plus, et garde la réponse comme copie.
3. **Décider**, dans une seconde transaction, dans le même ordre (compte, contribution, tentative encore la
   nôtre ?), puis des verrous consultatifs sur l'adresse de la source et sur les mots de la personne. Si la
   contribution a été retirée ou son compte supprimé pendant la lecture, rien n'est écrit et la copie est jetée.
   Sinon : les contrôles (dont les doublons : les mêmes mots déjà publics pour la personne sur la même page sont
   refusés ; des mots qui recouvrent ceux d'une autre personne sur la page, d'une prise de parole pas encore
   publique, ou d'une prise de parole masquée ou retirée par la modération partent en relecture), le statut final,
   la prise de parole et ses passages si elle est publiée. La copie est gardée
   (`data/snapshots/kept/<sha256>.gz`) si la contribution est publiée (une ligne `source_archive`,
   `internal_snapshot`) ou mise en relecture (`contribution_evidence`) ; elle est effacée sinon.

Une erreur passagère (site injoignable, 408, 429, 5xx, délai dépassé, exception) compte comme une tentative :
l'étape passe à `failed` avec un **code fixe** dans `last_error` (celui de la lecture, comme `timeout`,
`dns_failure` ou `http_status`, ou celui du worker : `work_timeout`, `storage_error`, `unexpected_error`… ; jamais
le texte de l'erreur), puis la contribution est reprise après 1 min, 10 min, 1 h et 6 h. À la cinquième
tentative, elle part en relecture sans nouvelle lecture (`could_not_be_checked`). Un worker tué laisse son étape en
`running` : un autre la reprend après 15 minutes.

**Après le worker**, comme après un import, une prise de parole publiée n'a pas encore de vecteur ni de thème :
elle est trouvée par la recherche plein texte, pas encore par la recherche sémantique. Les calculer à la main :

```bash
cd backend && uv run paroles index embed     # les vecteurs des passages qui n'en ont pas
uv run paroles topics assign                 # leurs thèmes, à partir des vecteurs
```

La copie d'une page (`data/snapshots/kept/`) n'est jamais montrée : ni l'API ni le site ne la servent. Le
contributeur suit ses contributions par `GET /v1/contributions/{id}` : les contrôles de la décision (sorte,
résultat, code), la prise de parole publiée, le nombre de tentatives tant qu'elle attend. Le contrôle des doublons
n'y paraît que pour le refus `already_present` ; jamais le texte de la page, un score ni les détails d'un contrôle.

Les journaux du worker (`paroles.worker`) ne portent que des identifiants et des codes : `contribution_checked`
(contribution, tentative, issue), `contribution_check_failed` (contribution, tentative, code, type de l'erreur),
`contribution_check_discarded`. Jamais une adresse, le texte d'une page ni un pseudonyme. Pour suivre la file :

```sql
SELECT entity_id, status, attempts, last_error, updated_at FROM pipeline_step
WHERE entity_type = 'contribution' AND step = 'verify' ORDER BY updated_at DESC LIMIT 20;
```

### Réglages

| Variable | Effet | Défaut |
|---|---|---|
| `PAROLES_WORKER_LEASE_S` | Après ce délai (secondes), une tentative restée `running` est reprise par un autre worker ; plus long que le travail qu'il couvre | 900 (15 min) |
| `PAROLES_WORKER_MAX_ATTEMPTS` | À cette tentative, la contribution part en relecture sans que sa page soit relue | 5 |
| `PAROLES_WORKER_WORK_TIMEOUT_S` | Durée du travail hors de la base (lire la page ou le tweet, la mettre de côté), à quoi s'ajoute `PAROLES_EXTRACTION_TIMEOUT_S` ; la demande à oEmbed n'attend jamais plus | 20 s |
| `PAROLES_WORKER_IDLE_INTERVAL_S` | Attente d'un worker qui n'a rien à faire (`--interval` la remplace) | 30 s |
| `PAROLES_SNAPSHOT_DIR` | Dossier des copies privées des pages lues (relatif à `backend/`) ; jamais servi, ignoré par git (`**/data/snapshots/`) | `../data/snapshots` |
| `PAROLES_SNAPSHOT_RETENTION_DAYS` | Durée de conservation d'une copie (⚠️ à confirmer avec le juriste) ; `paroles ops purge` efface les plus vieilles | 365 jours |

Les réglages de la lecture d'une page (`PAROLES_FETCH_*`, `PAROLES_ROBOTS_CACHE_S`, `PAROLES_EXTRACTION_TIMEOUT_S`)
et du niveau des comptes (`PAROLES_CONTRIBUTOR_REGULAR_*`) sont décrits dans `.env.example`. Les éditeurs reconnus
sont ceux de `data/registry/publishers.yaml` : le worker les lit au démarrage, et refuse de démarrer si le fichier
est invalide.

### Les tweets et les comptes X des personnes (S21, ADR-0034 points 14 et 15)

Un tweet n'est publié sans relecture que si son auteur est un compte X **vérifié par le mainteneur**. Un compte
connu seulement par Wikidata (propriété P2002), un autre compte ou un retweet part en relecture. Pour ajouter les
comptes d'une personne :

1. Vérifier que le compte est bien le sien, depuis une source sûre (son site, celui de son institution). Wikidata
   n'est pas une preuve : ses comptes sont montrés, jamais crus.
2. L'écrire dans `data/registry/persons.yaml`, sans `@` (1 à 15 lettres, chiffres ou `_` ; un compte n'appartient
   qu'à une personne). `x_accounts_excluded` écarte un compte que Wikidata lui donne à tort (une parodie, un
   homonyme). Exemple avec des comptes inventés :

   ```yaml
     - qid: Q999999901
       display_name: Camille Fictive
       in_mvp_scope: true
       overrides:
         x_accounts: [compte_fictif]
         x_accounts_excluded: [parodie_fictive]
   ```

3. Vérifier puis synchroniser :

   ```bash
   cd backend && uv run paroles registry validate
   uv run paroles registry sync --dry-run   # dit ce qui changerait, n'écrit rien
   uv run paroles registry sync             # écrit person.x_accounts et person.x_accounts_wikidata
   ```

   La synchronisation écrit les deux listes par le dépôt des personnes (une révision), et dit les comptes ajoutés
   et retirés, par exemple `(X: +@compte_fictif; X by Wikidata: -@parodie_fictive)`. La fiche de la personne
   (`GET /v1/persons/{id}`, champ `x_accounts`) les montre, ceux de Wikidata seuls avec `checked: false`.

Un compte qui change de nom sur X : **retirer l'ancien nom tout de suite** et écrire le nouveau, puis `registry
sync`. Les comptes sont reconnus par leur nom (oEmbed ne donne pas de numéro de compte) : l'ancien nom, libéré, peut
être pris par n'importe qui, et ses tweets seraient publiés sans relecture comme ceux de la personne tant qu'il reste
dans `x_accounts`. D'ici la synchronisation, les tweets de la personne sous son nouveau nom partent en relecture
(`other_account`).

Retirer un compte de `persons.yaml` le retire même si Wikidata ne donne plus la fiche de la personne : la ligne
`not_found` de `registry sync` dit alors ce qui a été écrit (`x_accounts`, `match_aliases`), le reste attend la
fiche. Une personne retirée tout entière de `persons.yaml` garde en base ses comptes vérifiés : vider d'abord son
`x_accounts`, synchroniser, puis la retirer.

Pour essayer : une contribution dont la source est `{"url": "https://x.com/<compte>/status/<numéro>", "kind":
"social_post"}`, **sans** `spoken_at` (le jour vient du tweet ; une autre adresse de X est refusée avec un message),
puis `uv run paroles contributions work --once`. Le worker appelle alors vraiment `https://publish.x.com/oembed`
(gratuit, sans clé), la seule adresse de X qu'il demande, malgré son robots.txt (choix du mainteneur du 17 décembre
2026, point 25 de `docs/08-legal-checklist.md`), sous le nom `paroles-oembed`. Sans réseau, la contribution est
retentée plus tard (`dns_failure`, `unreachable`). Ce que décident les contrôles d'un tweet :
`docs/11-format-entree.md`, « Un tweet ».

## Lots d'entrées déposés sur le site (S37, ADR-0037)

Un compte de personne qui a le rôle `importer` envoie un fichier d'entrées `paroles.statement/1` depuis `/importer` ;
le fichier devient un **lot** (une contribution `import_batch`), le worker en vérifie un échantillon, puis une
personne de la modération l'accepte ou le refuse en entier sur `/moderation/lot/[id]`. Prérequis : `make migrate`
(migrations jusqu'à 0040), un compte de modération (`paroles admin add-moderator`), le format et les règles d'un
fichier : `docs/contribuer.md` (« Envoyer un fichier d'entrées ») et `docs/11-format-entree.md` §11.9.

```bash
# 1. Donner le rôle à un compte de personne (créé depuis /inscription) ; le reprendre plus tard.
cd backend && uv run paroles admin add-importer HANDLE
uv run paroles admin remove-importer HANDLE
# 2. Connecté avec ce compte : /importer (licence, déclaration, fichier .jsonl), ou en curl avec la session de
#    « Essayer avec curl » plus haut ($API, $ORIGIN, $JAR) ; 201 et l'identifiant du lot, ou 422 et le rapport.
curl -s -X POST "$API/v1/imports?licence=cc-by-4.0" -H "$ORIGIN" -H 'Content-Type: application/x-ndjson' \
  -b "$JAR" --data-binary @lot.jsonl
# 3. Le worker tire l'échantillon et vérifie ses lignes, une par passage (le lot passe en `awaiting_review`).
uv run paroles contributions work --once
# 4. Avec le compte de modération : /moderation (section « Lots d'entrées à décider »), puis la fiche du lot.
```

Rien d'un lot n'est public avant son acceptation. L'importateur suit son lot sur `/compte/contributions`, sans jamais
voir l'échantillon. Un lot accepté se retire en entier depuis sa fiche ; un refus ou un retrait se conteste une fois.

### Réglages

| Variable | Effet | Défaut |
|---|---|---|
| `PAROLES_IMPORT_UPLOAD_MAX_BYTES` | Taille la plus grande d'un fichier envoyé (au-delà : 413) ; cette route seule accepte un corps aussi grand, le proxy aussi (`deploy/security.caddy`) | 4 194 304 (4 Mio) |
| `PAROLES_IMPORT_UPLOAD_MAX_ENTRIES` | Lignes au plus dans un fichier | 5 000 |
| `PAROLES_IMPORT_UPLOAD_MAX_ERRORS` | Erreurs au plus dans un rapport, puis un dernier code qui dit qu'il est coupé | 100 |
| `PAROLES_IMPORT_UPLOAD_LIMIT` / `PAROLES_IMPORT_UPLOAD_WINDOW_S` | Fichiers par compte dans la fenêtre (un lot retiré compte ; au-delà : 429) | 3 par 24 h |
| `PAROLES_IMPORT_SAMPLE_SIZE` | Lignes d'un lot vérifiées par le worker avant la décision | 20 |

## Adaptateurs proposés par pull request (S37b, ADR-0038)

Un adaptateur d'une nouvelle source (voie A) se relit selon la liste de contrôle de `docs/11-format-entree.md`
§11.10, puis se lance sous le compte robot de sa source, que le mainteneur crée une fois :

```bash
cd backend && uv run paroles admin add-bot bot:<source>   # une seconde fois ne change rien
uv run paroles adapt <source> … --out ../data/seed/<source>.jsonl
uv run paroles import ../data/seed/<source>.jsonl --as bot:<source> --dry-run   # puis sans --dry-run
```

Le modèle à copier, `paroles adapt exemple --csv tests/fixtures/exemple/debats.csv --out /tmp/exemple.jsonl`, lit une
source inventée : ses entrées ne s'importent pas dans une vraie base (ses personnes n'existent pas). Le job `dco` de
la CI vérifie que chaque commit d'une _pull request_ est signé ; en local : `sh scripts/check-dco.sh main HEAD`.

## Éléments retenus d'un import (S35b, ADR-0041)

`paroles import` compte `held_for_review` les entrées qu'il met de côté : celles dont l'éditeur n'est pas dans
`data/registry/publishers.yaml`, ou n'y est pas comme officiel. Elles se décident dans `/moderation`, section
« Éléments d'import à décider », une par une. Après une approbation, pour que la recherche trouve les mots :

```bash
cd backend && uv run paroles index embed && uv run paroles topics assign
```

**Beaucoup d'éléments du même éditeur ?** S'il est vraiment officiel, l'ajouter à `publishers.yaml`, puis relancer le même
import : il publie ce qui attendait, sauf ce qu'un modérateur a refusé. L'API lit le registre à son démarrage : relancer
`make api` ensuite.

Relancer un import n'ajoute jamais deux fois le même élément ; une entrée refusée est comptée `withheld`
(`docs/11-format-entree.md` §11.5).

## Observabilité, coûts et sécurité (S16, ADR-0028)

Rien de tout cela n'est nécessaire en local : sans réglage, rien ne part vers un service extérieur.

### Réglages

| Variable | Effet | Sans elle |
|---|---|---|
| `PAROLES_SENTRY_DSN` | Les erreurs non prévues de l'API partent vers GlitchTip, avec l'identifiant de requête (étiquette `request_id`) | Rien n'est envoyé |
| `PAROLES_LANGFUSE_SECRET_KEY` et `PAROLES_LANGFUSE_PROJECT_ID` (les deux, ou aucune) ; `PAROLES_LANGFUSE_BASE_URL` (https, région UE par défaut) | Chaque appel à Mistral de l'API laisse une trace dans Langfuse : modèle, version du prompt, jetons, durée, issue, coût. **Aucun texte** | Rien n'est envoyé |
| `PAROLES_METRICS_TOKEN` | `GET /metrics` répond à `Authorization: Bearer <jeton>` | `/metrics` répond 404 |
| `PAROLES_ALERT_EMAIL` | Destinataire de l'alerte de budget ; exigée en production | `ops budget-alert` s'arrête en erreur |
| `PAROLES_MAX_BODY_BYTES` (131072) | Taille maximale du corps d'une requête ; au-delà, 413 | — |
| `PAROLES_CLAIM_CONCURRENT_STREAMS` (2) | Flux de résultats qu'un même client garde ouverts à la fois ; au-delà, 429 avec `Retry-After: 5` | — |
| `PAROLES_PII_OLD_KEYS` | Anciennes clés des adresses e-mail, encore lues (liste JSON) | Seule `PAROLES_PII_KEY` lit |

Ce qui part vers GlitchTip est ce que les journaux contiennent déjà : le type de l'erreur, son message, sa pile
d'appels sans la valeur des variables, la version, l'environnement et l'identifiant de requête. Jamais l'adresse du
client, les en-têtes, la chaîne de requête ni le corps. L'identifiant de requête (`X-Request-ID` de la réponse) se
retrouve dans les journaux structlog.

### Coûts et alerte de budget

```bash
cd backend && uv run paroles ops costs                   # le mois en cours : par jour, usage et modèle ; total et part du budget
cd backend && uv run paroles ops costs --month 2026-11   # un autre mois
cd backend && uv run paroles ops budget-alert            # à partir de 80 % du budget du mois : un e-mail, une seule fois par mois
```

Les deux commandes lisent `llm_usage` (une ligne par appel payé) ; les jours sont en UTC. `budget-alert` envoie
l'e-mail, puis l'inscrit au journal d'audit (`llm_budget_alert_sent`) : un envoi qui échoue n'est pas inscrit, le
passage suivant le retente. En production, la tâche du jour la lance (`docs/ops/deploy.md`). Le budget lui-même est appliqué à chaque
appel, sans attendre l'alerte (`PAROLES_LLM_MONTHLY_BUDGET_EUR`).

### Mesures

```bash
PAROLES_METRICS_TOKEN=un-jeton make api
curl -s -H 'Authorization: Bearer un-jeton' 127.0.0.1:8000/metrics
```

Deux mesures au format Prometheus : `paroles_http_requests_total` et `paroles_http_request_duration_seconds`, par
méthode, route (le gabarit, jamais l'adresse réelle) et statut. Elles valent pour le processus qui répond. Le proxy
ne sert pas `/metrics` au public (`deploy/security.caddy`).

### En-têtes de sécurité

- **API** : chaque réponse porte `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` et
  `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`. `/docs` et `/redoc` n'existent pas en
  production. CORS : `GET` et `POST`, en-tête `Content-Type`, origines de `PAROLES_API_CORS_ORIGINS` (en https en
  production).
- **Site** : `frontend/src/lib/security-headers.ts`, posés par `next.config.ts` sur chaque page. La politique de
  contenu n'autorise que le site lui-même et l'API (`NEXT_PUBLIC_API_URL`) ; les scripts en ligne restent permis
  (`cacheComponents` interdit les nonces, ADR-0028). En développement seulement, `next dev` a besoin de
  `'unsafe-eval'` et des styles en ligne.
- **Proxy** : `deploy/security.caddy` ajoute HSTS (deux ans), la limite du corps (128 Kio, comme l'API) et le refus
  de `/metrics`. `deploy/Caddyfile` (S17) l'importe.
- Vérifier après un changement : `make e2e` (`security-headers.spec.ts` charge les pages et échoue si une page viole
  sa propre politique) et `uv run pytest tests/integration/test_deploy.py` (un vrai Caddy, par testcontainers).

### Changer la clé des adresses e-mail

`PAROLES_PII_KEY` chiffre l'adresse de l'auteur d'un signalement ou d'une demande de droit de réponse, et celle d'un
compte ou d'une inscription en attente (S19). Pour la changer sans perdre les adresses déjà enregistrées :

1. générer une clé : `uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` ;
2. mettre la clé actuelle dans `PAROLES_PII_OLD_KEYS` (`["<ancienne clé>"]`) et la nouvelle dans `PAROLES_PII_KEY` ;
3. redémarrer **tous** les processus (API, commandes planifiées) : un processus resté sur l'ancienne clé écrirait encore
   avec elle ;
4. `uv run paroles ops rotate-pii-key --dry-run` (compte, ne change rien, ne verrouille rien), puis sans `--dry-run` ;
5. relancer la commande : quand elle annonce `0 addresses rewritten`, vider `PAROLES_PII_OLD_KEYS` et redémarrer.
6. garder l'ancienne clé **hors du serveur**, avec la clé privée des sauvegardes, pendant 21 jours, puis la détruire :
   les sauvegardes d'avant la rotation chiffrent les adresses avec elle (`docs/ops/restore.md`).

La commande réécrit tout dans une seule transaction et verrouille les lignes jusqu'à la fin : une décision de
modération lancée au même moment attend. Elle sort en erreur si une adresse n'est lue par aucune clé (elle la laisse
telle quelle), et n'affiche jamais ni adresse ni clé.

### Dépendances

`make audit` interroge OSV (`uv audit`, commande expérimentale d'uv) et le registre npm (`pnpm audit --prod`) sur les
deux fichiers de verrouillage. La CI le fait à chaque poussée, sans bloquer pour l'instant ; l'audit devient bloquant
avant la mise en ligne publique.

## Deux façons de lancer l'API : l'une **ou** l'autre

| Mode | Commandes | L'API tourne | Usage |
|---|---|---|---|
| Développement | `make db`, puis `make api` | en natif, rechargée à chaque modification du code | presque toujours |
| Tout dans Docker | `make up-full`, puis `make down` | dans un conteneur, comme en production | de temps en temps, pour vérifier les images |

Les deux utilisent le même port : arrêter `make api` (Ctrl+C) avant `make up-full`, sinon `ports are not available`.
Pour faire tourner les deux en même temps, mettre un autre `API_PORT` dans `.env` (utilisé seulement par `make up-full`).
Le conteneur Postgres est commun aux deux modes. En natif, toujours lancer l'API par `make api`.

Deux autres façons, à part, qui ne touchent jamais la base de développement :

- **la démo** (`make demo`, `make demo-down`) : le site sur un dump publié, dans le projet compose `paroles-demo`,
  sur les ports 3100 et 8100 (`docs/ops/demo.md`) ;
- **le serveur de production** (`docker-compose.prod.yml`) : lancé en entier par `make test-stack`, depuis
  `deploy/env.example` avec des valeurs fictives (`backend/tests/stack/`). Déployer : `docs/ops/deploy.md` ;
  sauvegardes et restauration : `docs/ops/restore.md`.

## Recherche et vecteurs (S07, ADR-0013)

Les modèles d'embedding tournent en local avec torch et transformers, dans l'extra optionnel `ml` (la CI ne
l'installe pas) :

```bash
cd backend
uv sync --all-groups --extra ml
uv run paroles index embed --device auto   # vectorise les passages publics sans vecteur (GPU du Mac si dispo)
uv run paroles search Q… "Il faut repousser l'âge de départ à la retraite" --limit 5
```

- Le premier usage télécharge le modèle dans `~/.cache/huggingface` (environ 1,2 Go pour Qwen3-Embedding-0.6B,
  2,3 Go pour BGE-M3). Ensuite, `HF_HUB_OFFLINE=1` évite tout appel au Hub.
- `paroles index embed` reprend où il s'était arrêté. Sur le jeu de départ (4 479 passages), il a pris 13 min 43 s
  sur le GPU du Mac (`--device auto`). Pour un gros volume ou une machine louée :
  `docs/ops/gpu-batch.md`.
- L'index ne contient les vecteurs que d'un seul modèle. Pour changer de modèle : régler `PAROLES_EMBEDDER`, puis
  `paroles index embed --replace`, qui efface d'abord tous les vecteurs. Sans `--replace`, la commande refuse.
  L'effacement réécrit toutes les lignes de `passage` en une transaction : ne pas lancer d'import ni de
  `paroles segment` en même temps, puis passer `VACUUM ANALYZE passage`.
- La recherche (et `paroles search`) refuse de tourner tant que l'index est vide ou d'un autre modèle que
  `PAROLES_EMBEDDER`.
- Tests avec les vrais modèles : `uv run pytest -m ml` (scores des fiches de modèle, latence d'une requête sur CPU,
  qualité de la recherche sur le corpus synthétique de `backend/tests/fixtures/search/`).
- Temps des requêtes dans la base (EXPLAIN ANALYZE) et d'une recherche complète :
  `uv run python ../scripts/explain_search.py [--persons 3] [--plans]`.
- Les mêmes requêtes sur 300 000 passages synthétiques, dans un conteneur jetable (Docker, environ 6 Go de mémoire,
  3 minutes environ) : `uv run python ../scripts/search_scale_check.py [NOMBRE]`.

## Recherche par affirmation dans l'API (S11, ADR-0018)

`make api` sert `paroles.asgi:create_app`, qui charge les modèles de la configuration et les passe à l'API. Depuis
S32 (ADR-0030), les réglages nomment les moteurs : `PAROLES_STANCE_ENGINE` (`nli` par défaut, `mistral`, `none`) et
`PAROLES_SUMMARY_ENGINE` (`none` par défaut, `mistral`). Une clé Mistral seule n'allume rien.

- **Une fois** : `make models` (`paroles index warm-up`) télécharge les poids des modèles nommés (vecteurs et NLI,
  environ 1,8 Go). `make api` lance ensuite l'API avec `HF_HUB_OFFLINE=1`, comme l'image : transformers
  interroge sinon le Hub de Hugging Face à chaque chargement d'un modèle, même à une révision épinglée et déjà en
  cache, et une recherche sortirait de la machine (`tests/ml/test_search_offline.py`). Sans les poids en cache, le
  premier chargement échoue : relancer `make models` ;
- **sans l'extra `ml`** : `POST /v1/claims/search` répond 503 (le reste de l'API fonctionne), avec l'événement de
  journal `claim_search_unavailable` au démarrage. Installer l'extra (`uv sync --all-groups --extra ml`) et remplir
  l'index (`paroles index embed`) d'abord ;
- **par défaut (`nli`, `none`)** : le modèle NLI classe les passages sur la machine (`PAROLES_NLI_DEVICE`, `cpu` par
  défaut ; `mps` pour le GPU d'un Mac), sans réseau ni dépense ni ligne `llm_usage`, et sans synthèse. Le modèle se
  charge à la première recherche (quelques secondes), puis reste en mémoire ;
- **`PAROLES_STANCE_ENGINE=none`** : les passages sortent « non classés » (raison `unavailable`), sans conclusion
  (événement `claim_search_unclassified`) ;
- **`mistral`** (la couche LLM, payante) : il faut `PAROLES_MISTRAL_API_KEY`, sinon l'API refuse de démarrer.
  Chaque recherche classe alors ses passages (et écrit sa synthèse avec `PAROLES_SUMMARY_ENGINE=mistral`) dans le
  budget mensuel (`PAROLES_LLM_MONTHLY_BUDGET_EUR` ; à 0, les passages sortent « non classés », raison `budget`).
  Ne pas faire d'appel avant l'étape 1 de R06 (`docs/ops/eval-stance.md` §5 : pas d'usage des données pour
  l'entraînement dans la console Mistral).

Essai à la main (identifiant d'une personne active dans `person`) :

```bash
curl -s -X POST 127.0.0.1:8000/v1/claims/search -H 'content-type: application/json' \
  -d '{"person_id": "<uuid>", "hypothesis": "Il faut repousser l'"'"'âge de départ à la retraite"}'
curl -sN 127.0.0.1:8000/v1/claims/<query_id>/stream      # le flux SSE
curl -s 127.0.0.1:8000/v1/claims/<query_id>              # le résultat stocké (lien de partage)
```

- 30 recherches par heure et par client (`PAROLES_CLAIM_RATE_LIMIT`) : en local, toutes les requêtes viennent de
  `127.0.0.1`. Un client IPv4 est compté par son adresse, un client IPv6 par son préfixe /64 (il en tire des
  adresses à volonté, R14). Le compteur se remet à zéro au redémarrage tant que `PAROLES_FINGERPRINT_SALT` n'est
  pas réglé ; en production (`PAROLES_ENV=prod`), l'application refuse de démarrer sans cette clé, sans
  `PAROLES_API_CORS_ORIGINS` et sans `PAROLES_APP_DATABASE_URL`.
- Deux flux ouverts à la fois par client (`PAROLES_CLAIM_CONCURRENT_STREAMS`, S16) : le troisième reçoit un 429 avec
  `Retry-After: 5`, sans compter dans les 30 recherches. La place est rendue quand le flux finit ou que le client
  part. Le compte vit dans la mémoire du processus.
- Derrière un proxy (Caddy), l'adresse du client vient de `X-Forwarded-For`. uvicorn ne lit cet en-tête que
  s'il vient d'une adresse de confiance : `--forwarded-allow-ips` (127.0.0.1 par défaut). Dans Compose, le proxy
  n'est pas en 127.0.0.1 : ajouter `--forwarded-allow-ips <adresse du proxy sur le réseau Compose>` à la commande
  de l'API, sinon tous les clients partagent la limite du proxy. Jamais `*` : n'importe qui pourrait alors
  choisir son adresse, et donc son compteur. C'est ce que fait `docker-compose.prod.yml` : Caddy a une adresse
  fixe (`172.30.0.10`), la seule à qui l'API fait confiance.
- Journaux (R14) : le journal d'accès d'uvicorn est coupé (`--no-access-log` dans `make api`, l'image et Compose ;
  il écrit l'adresse et la chaîne de requête de chaque client). Les erreurs d'uvicorn passent par structlog. Une
  erreur de la base n'écrit ni ses paramètres (`hide_parameters`) ni le `DETAIL` de PostgreSQL, qui cite la ligne
  refusée : ni hypothèse ni empreinte dans les journaux.
- Le journal `claim_streamed` donne, pour chaque flux, `first_result_ms` et `total_ms` (la latence à mesurer à S17).

## Site web (S12, ADR-0023)

`make web` lance le site en natif sur http://localhost:3000. Les pages appellent l'API **depuis le navigateur**, à
l'adresse `NEXT_PUBLIC_API_URL` : `make web` la fixe à `http://localhost:$(API_PORT)` (8000 par défaut ;
`make web API_PORT=8001` si l'API tourne ailleurs). Deux conséquences :

- ouvrir le site à **http://localhost:3000**, pas à `http://127.0.0.1:3000` : l'API n'accepte que les origines de
  `PAROLES_API_CORS_ORIGINS` (`["http://localhost:3000"]` dans `.env.example`). Avec une autre origine, la liste des
  personnes reste vide et la console du navigateur affiche une erreur CORS ;
- dans une image (`make up-full`), l'adresse est fixée **à la construction** (argument `NEXT_PUBLIC_API_URL` de
  `frontend/Dockerfile`) : changer `API_PORT` demande de reconstruire l'image `web`. Vide, elle désigne la même
  origine que les pages (production, derrière le proxy).

Pages : `/` (le formulaire de recherche et les personnes les plus couvertes ; `/recherche` y redirige, S36), `/personnes`
(l'annuaire), `/recherche/<id>` (résultat ; l'adresse se partage, la page n'est pas indexable
et son titre ne contient jamais l'hypothèse), `/parole/<id>` (une prise de parole : texte, contexte, source, copies
archivées, vérification, historique ; S13), `/personne/<id>` (profil : identité, thèmes, chronologie ; S14), `/methodologie`, `/signaler` et `/droit-de-reponse` (les deux formulaires, S15), `/mentions-legales`, `/confidentialite`,
`/cgu` et `/contact-dsa` (S15) ; un pied de page mène aux pages légales depuis toutes les pages. Tous les
textes sont dans `frontend/src/i18n/fr.ts` : eslint refuse un texte écrit dans un composant.

`/personne/<id>` et `/personnes` sont rendues **par le serveur** du site (comme la liste des personnes de l'accueil), qui appelle lui-même l'API : à l'adresse `API_INTERNAL_URL`
si elle est définie (lue à l'exécution : `http://api:8000` dans `docker-compose.yml`), sinon à l'adresse publique
(`make web` n'a rien à régler). Les thèmes n'apparaissent qu'après `cd backend && uv run paroles topics assign`, à
relancer après chaque import (`docs/ops/eval-topics.md`).

`/methodologie` affiche `docs/methodology.md` : le fichier est lu et rendu **à la construction** du site
(`frontend/src/lib/methodology.ts`), pas à chaque requête. Avec `make web`, une modification du fichier se voit au
rechargement de la page. Dans l'image `web`, il arrive par un contexte de construction nommé (`docs`, déclaré dans
`docker-compose.yml`) : une modification demande de reconstruire l'image. Le document s'écrit avec des espaces
ordinaires ; le rendu pose les espaces insécables de la ponctuation française. Un titre prend une ancre par
`## Titre {#ancre}` ; l'ancre `conclusion` est celle du lien « Voir la formule » d'un résultat : un test la garde.
L'encadré « Méthode en service » vient de `GET /v1/methodology` : il dit « non disponible » si l'API tourne sans les
modèles de recherche.

Tests :

```bash
cd frontend && pnpm test                             # composants et bibliothèques (Vitest, jsdom)
cd frontend && pnpm exec playwright install chromium # une fois : le navigateur des tests de bout en bout
make e2e                                             # Docker lancé ; construit le site, démarre tout, lance les tests
```

`make e2e` n'utilise ni la base de développement ni `.env` : Playwright démarre `backend/tests/e2e_server.py`
(PostgreSQL en conteneur, migrations, séance fictive, modèles factices, une clé de chiffrement créée au démarrage, un
envoi d'e-mails qui n'envoie rien, une réponse publiée au titre du droit de réponse, port 8010) et le site construit (port 3010),
puis les arrête. Sur macOS, `make e2e` empêche la mise en veille pendant les tests (`caffeinate -i`) : une veille
au milieu d'un test le fait échouer par dépassement de délai. Le rapport d'un échec est dans `frontend/test-results/`. Pour regarder ce site de test à la main,
lancer les deux commandes `webServer` de `frontend/playwright.config.ts`.

Lighthouse (critère de S12 : accessibilité ≥ 95) se lance à la main, sur le site de test, avec le Chromium de
Playwright ; il n'est pas une dépendance du projet :

```bash
cd frontend
CHROME_PATH="$(node -e "console.log(require('@playwright/test').chromium.executablePath())")" \
  pnpm dlx lighthouse http://127.0.0.1:3010/ --only-categories=accessibility --chrome-flags="--headless=new"
```

Mesure du 9 décembre 2026 (Lighthouse 13.7.0) : 100 sur le formulaire et sur une page de résultat, mobile et bureau.

## Pièges connus

### `127.0.0.1`, pas `localhost`, dans `PAROLES_DATABASE_URL`
Règle du projet : l'adresse IPv4 évite qu'une connexion essaie d'abord `localhost` en IPv6 (`::1`), où le Postgres
de Docker peut ne pas écouter ; `/healthz` (délai de 3 secondes) répondrait alors `503` alors que la base fonctionne.

### Ports déjà pris (5432 ou 8000)
Un autre PostgreSQL occupe parfois le port 5432 ; d'autres logiciels occupent parfois le port 8000. Pour voir qui
écoute sous macOS : `lsof -nP -iTCP:5432 -sTCP:LISTEN`.

- Base : mettre `POSTGRES_PORT=55432` dans `.env` et le même port dans `PAROLES_DATABASE_URL`.
- API en natif : `make api API_PORT=8001`.
- API dans Docker (`make up-full`) : mettre `API_PORT=8001` dans `.env`.
- Site web : `make web WEB_PORT=3001` en natif ; `WEB_PORT=3001` dans `.env` pour `make up-full`. Ajouter alors
  `http://localhost:3001` à `PAROLES_API_CORS_ORIGINS`.

### Tests d'intégration (testcontainers)
`make test-int` démarre un vrai Postgres (`pgvector/pgvector:pg18`) via Docker. Aucune variable d'environnement
n'est nécessaire avec la configuration par défaut de Docker Desktop : les tests créent leur propre rôle `paroles_app`
dans ce conteneur et s'y connectent avec lui, sans lire `.env`. Le premier lancement télécharge l'image.
Si le conteneur auxiliaire de nettoyage (« Ryuk ») ne démarre pas, `TESTCONTAINERS_RYUK_DISABLED=true` le désactive
(les conteneurs de test sont alors arrêtés par les tests eux-mêmes).

### Mot de passe de la base
- Le mot de passe de `POSTGRES_PASSWORD` et celui de `PAROLES_DATABASE_URL` doivent être identiques. Sinon `/healthz`
  répond `503` et `docker compose logs db` affiche `password authentication failed for user "paroles"`.
- L'API lit `.env` au démarrage seulement (`--reload` ne surveille que le code) : après une modification de `.env`,
  arrêter puis relancer `make api`.
- Le volume Docker garde le mot de passe choisi au premier `make db`. Le changer ensuite dans `.env` ne suffit pas :
  `docker compose down -v` supprime le volume (et les données locales) pour repartir de zéro.
- Éviter les caractères `@ : / # ? %` dans les deux mots de passe (propriétaire et application) : ils sont insérés tels quels dans les URL de connexion.

### Outils
- `make`, `uv` ou `pnpm` introuvables après une installation : ouvrir un nouveau terminal (ou redémarrer VS Code, qui
  relit le `PATH` au démarrage).
- `Cannot connect to the Docker daemon` : lancer Docker et attendre que le moteur soit prêt.
