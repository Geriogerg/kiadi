# Sauvegardes et restauration (S17, ADR-0029)

## Les sauvegardes

Chaque jour à 03 h 30 UTC, la tâche du jour (`docs/ops/deploy.md`) lance le service `backup` :
`deploy/backup/backup.sh` fait `pg_dump` de toute la base (sous le rôle `paroles_app`), le chiffre avec `age` pour la
clé publique `BACKUP_AGE_RECIPIENT`, et l'envoie par `rclone` vers `BACKUP_REMOTE` sous un nom provisoire
(`….partial`), renommé seulement quand tout a réussi : une sauvegarde coupée n'est jamais publiée, et les anciennes
restent. Nom : `paroles-AAAAMMJJTHHMMSSZ.dump.age` (heure UTC de la sauvegarde).

**Rotation**, après chaque sauvegarde réussie : on garde la plus récente des 7 derniers jours qui en ont une, et la
plus récente de chacune des 4 dernières semaines (lundi à dimanche, UTC) qui en ont une. Avec une sauvegarde par jour,
aucune n'a plus de 21 jours, et il y en a dix au plus (`docs/legal/retention.md`). Un fichier dont le nom n'a pas
cette forme n'est jamais supprimé. `backup.sh plan` lit une liste de noms et affiche ceux qu'il supprimerait.

**Ce qu'il faut garder hors du serveur**, en deux endroits : la clé privée `age` (sans elle, aucune sauvegarde ne
s'ouvre), le fichier `.env` du serveur (en particulier `PAROLES_PII_KEY` : sans elle, les adresses enregistrées
sont illisibles), et pendant 21 jours après un changement de clé des adresses, l'ancienne clé (`docs/ops/dev.md`).

Une sauvegarde à la main :

```sh
cd /opt/paroles && docker compose --file docker-compose.prod.yml run --rm -T backup
```

## Restaurer

`backup.sh restore NOM|latest` reconstruit une base **vide**, sous le rôle propriétaire, **en entier ou pas du
tout** : il refuse une base qui contient déjà des tables, déchiffre d'abord tout le fichier (une clé fausse ou un
fichier coupé s'arrêtent là), puis restaure en une seule transaction. Il crée le rôle `paroles_app` s'il manque, sans
droit de connexion : le service `migrate` le lui rend.

Sur le serveur, depuis `/opt/paroles`, sous le compte `paroles` :

1. **Arrêter ce qui écrit** :
   ```sh
   docker compose --file docker-compose.prod.yml stop api web caddy
   ```
2. **Choisir la sauvegarde** :
   ```sh
   docker compose --file docker-compose.prod.yml run --rm -T backup sh -c 'rclone lsf --files-only "$BACKUP_REMOTE"'
   ```
3. **Une base vide**. Sur un nouveau serveur, elle l'est déjà (`docs/ops/deploy.md`, puis `up --detach --wait db`).
   Sinon, et seulement quand on a vérifié au point 2 que la sauvegarde voulue existe, effacer l'ancienne base :
   ```sh
   docker compose --file docker-compose.prod.yml down
   docker volume rm paroles_pgdata
   docker compose --file docker-compose.prod.yml up --detach --wait db
   ```
4. **La clé privée**, apportée le temps de la restauration, lisible par l'utilisateur du conteneur (uid 999) :
   ```sh
   sudo install -o 999 -g 999 -m 400 paroles-backup.key /run/paroles-backup.key
   ```
5. **Restaurer** (l'adresse du propriétaire passe par l'environnement, jamais par la ligne de commande) :
   ```sh
   export PAROLES_DATABASE_URL="postgresql+psycopg://paroles:$(sed -n 's/^POSTGRES_PASSWORD=//p' .env)@db:5432/paroles"
   docker compose --file docker-compose.prod.yml run --rm -T --env PAROLES_DATABASE_URL \
     --volume /run/paroles-backup.key:/run/age-identity:ro backup backup.sh restore latest
   unset PAROLES_DATABASE_URL
   sudo rm /run/paroles-backup.key
   ```
   Il affiche l'heure de la sauvegarde et ce qu'elle contient :
   ```
   Restored paroles-20270110T033012Z.dump.age into paroles, owned by paroles.
   Data up to 2027-01-10 03:30:12 UTC, the time of the backup: redo the moderation decisions logged since (docs/ops/restore.md).
   Persons: …, statements: …, passages: … (… with a vector), migration ….
   Then start the migrate service: it lets paroles_app log in.
   ```
6. **Redémarrer** (le service `migrate` applique les migrations plus récentes que la sauvegarde et rend la connexion
   à `paroles_app`) :
   ```sh
   docker compose --file docker-compose.prod.yml up --detach --wait --wait-timeout 600
   ```

## Après une restauration : ce qui s'est passé depuis la sauvegarde

- **Décisions de modération** : chacune a laissé une ligne `moderation_decided` (action, identifiants de la prise de
  parole, du signalement, de la demande de réponse ; aucun texte). Les retrouver et les refaire, avec les mêmes faits
  et le même fondement :
  ```sh
  sudo journalctl --since "2027-01-10 03:30:12 UTC" -o cat | grep '"moderation_decided"'
  ```
  Une décision dont le signalement a disparu (reçu après la sauvegarde) se refait sans `--report`.
  Depuis S25, une décision sur une contribution retenue laisse aussi sa ligne (`action` `approve` ou `reject`,
  identifiants de la contribution et de la décision) : la refaire depuis `/moderation`. Si la copie de la page n'est
  plus dans le dossier des copies (`PAROLES_SNAPSHOT_DIR` n'est pas dans la sauvegarde), la relecture le dit
  (`copy_gone`) et seul un refus est possible :
  le contributeur pourra la proposer de nouveau. Une contribution envoyée après la sauvegarde est perdue, comme un
  signalement.
  Depuis S25c, une décision sur une prise de parole prise sur le site (`hide`, `restore`, `remove_legal`, `uphold`,
  depuis un signalement ou un recours) et le rejet d'un signalement sur le site laissent la même ligne que la
  commande (action, identifiants de la prise de parole, du signalement et de la décision) : les refaire depuis le
  site ou la commande. Un recours reçu après la sauvegarde est perdu, et rien ne le liste : son auteur verra sur la
  page de sa contribution qu'il n'est plus là et pourra le renvoyer tant que le délai court. La relecture d'un
  retour de classement faite depuis est perdue aussi (rien ne la journalise) : le retour revient « à relire », et le
  commentaire d'un retour classé sans suite revient avec lui ; le classer de nouveau sans suite l'efface.
- **Signalements et demandes de droit de réponse reçus depuis** : perdus, et rien ne les liste ; leurs auteurs ont
  reçu un accusé de réception avec une référence. ⚠️ À construire : une ligne de journal à la réception, avec la
  seule référence.
- **Comptes supprimés depuis** : chaque suppression a laissé une ligne `account_deleted` (identifiant du compte
  seulement). La sauvegarde contient encore leur adresse : refaire chaque suppression **avant de rouvrir le site**,
  sinon une adresse effacée à la demande de son titulaire revient.
  ```sh
  sudo journalctl --since "2027-01-10 03:30:12 UTC" -o cat | grep '"account_deleted"'
  docker compose --file docker-compose.prod.yml run --rm ops paroles admin delete-account <account_id> --as MODÉRATEUR
  ```
  La ligne est la même que la suppression vienne de la page `/compte` ou de `paroles admin delete-account`.
  Refaire la suppression retire aussi de nouveau le pseudonyme (`retired_handle`, absent de la sauvegarde) : la
  commande demande donc `PAROLES_AUTH_SECRET`, que le service `ops` reçoit avec le reste de l'environnement.
  `Refused: no account has this handle or id` veut dire « rien à faire » (compte créé après la sauvegarde) ;
  `Refused: … is not a moderator account` veut dire que le compte de modération n'existait pas encore à l'heure de
  la sauvegarde : le recréer d'abord (`paroles admin add-moderator`).
- **Comptes créés et sessions ouvertes depuis** : perdus ; leurs titulaires s'inscrivent de nouveau. Les cookies de
  session émis depuis ne correspondent plus à rien et sont effacés à la visite suivante.
- **Déconnexions depuis** : annulées, une session fermée depuis la sauvegarde est de nouveau ouverte (jusqu'à
  30 jours). Fermer toutes les sessions avant de rouvrir le site ; chacun se reconnecte par un nouveau lien :
  ```sh
  docker compose --file docker-compose.prod.yml exec -T db psql -U paroles -d paroles -c 'DELETE FROM user_session'
  ```
- **Imports** faits depuis : les relancer (`paroles import`, puis `paroles topics assign`).
- **Clé des adresses** changée depuis la sauvegarde : remettre l'ancienne clé dans `PAROLES_PII_OLD_KEYS`, puis
  `paroles ops rotate-pii-key` (`docs/ops/dev.md`).
- Les recherches, synthèses et retours de lecteurs de la période sont perdus ; rien n'est à refaire.

## Ce qui est testé

- `backend/tests/integration/test_backup_restore.py` : une sauvegarde restaurée dans un serveur neuf redonne les mêmes
  lignes, tables, colonnes, index, contraintes, fonctions, déclencheurs, extensions et droits, et la même recherche ;
  la purge tourne ensuite ; une clé fausse ou un fichier coupé ne laissent rien (pas même le rôle) ; une sauvegarde
  qui échoue ne publie rien et garde les anciennes ; une base non vide est refusée.
- `backend/tests/unit/test_backup_scripts.py` : la rotation (sous `sh` et `dash`, comparée à une référence en Python
  sur des dates tirées au hasard) ; une clé privée donnée à la place de la clé publique est refusée sans être affichée.
- `backend/tests/stack/test_production_stack.py` : le serveur de production entier démarre sur une base restaurée
  d'une sauvegarde (fictive), et une recherche passe par le proxy.

## Exercice de restauration

Une fois par trimestre, restaurer la dernière sauvegarde réelle sur une machine jetable (pas sur le serveur), avec
la clé privée gardée hors ligne, et noter le résultat ci-dessous : date, sauvegarde, durée, nombres affichés, problème.

| Date | Sauvegarde | Durée | Résultat |
|---|---|---|---|
| | | | Aucun exercice fait : pas encore de serveur (S17b) |
