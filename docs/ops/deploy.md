# Déployer la préproduction (S17, ADR-0029)

> **Reporté (ADR-0030, 15 décembre 2026).** Ce guide sert quand le produit aura été validé en local (étapes S32 à S36 et
> S08b de `docs/05-roadmap.md`). Rien ici n'est à faire avant.

Un tag `vX.Y.Z` poussé sur GitHub déploie la préproduction : un seul serveur, Docker Compose, Caddy devant. Le site
reste derrière un mot de passe tant que la liste de contrôle juridique n'est pas terminée (ADR-0011).

Restaurer une sauvegarde : `docs/ops/restore.md`. Lancer la démo sur un poste : `docs/ops/demo.md`.

## Ce qui tourne

`docker-compose.prod.yml` (projet `paroles`) :

| Service | Rôle | Mémoire |
|---|---|---|
| `db` | PostgreSQL 18 + pgvector, sur le réseau interne `data` seulement (aucun port ouvert) | 1 Go |
| `migrate` | une fois à chaque démarrage : `alembic upgrade head`, `paroles admin enable-app-role`, `paroles admin seed` | 512 Mo |
| `api` | l'image `ghcr.io/geriogerg/paroles-api:<release>`, avec les poids des modèles (aucun accès à Hugging Face) | 5 Go |
| `web` | le site, construit sur le serveur avec les `SITE_*` du `.env` | 512 Mo |
| `caddy` | TLS (Let's Encrypt), mot de passe de préproduction, en-têtes de `deploy/security.caddy` | 256 Mo |
| `ops`, `backup` | profil `ops` : lancés par les tâches du jour ou à la main, jamais en permanence | 1 Go, 512 Mo |

Compter un serveur de 8 Go au moins : l'API occupe 3,6 Go après une recherche depuis S32 (le modèle des vecteurs et le
modèle NLI, mesuré par `test_the_api_stays_under_its_memory_limit` ; 2,9 Go avant S32), et le site se construit
pendant que l'ancienne version tourne encore. Les plafonds des services permanents font 6,75 Go : la marge laissée à
la construction du site est mince. ⚠️ Si un déploiement manque de mémoire, prendre 16 Go (à trancher à S17b).

Les journaux vont dans journald, gardés 89 jours au plus (`deploy/journald.conf`) : aucune entrée n'a plus de
90 jours (`docs/legal/retention.md`).

## Préparer le serveur (une fois)

Un VPS Debian ou Ubuntu dans l'UE, avec Docker Engine et son greffon compose, git et curl.

1. **Le compte `paroles`** : il possède le clone, lance le déploiement et les tâches du jour.
   ```sh
   sudo adduser --disabled-password --gecos "" paroles
   sudo usermod -aG docker paroles
   sudo install -d -o paroles -g paroles /opt/paroles
   sudo -u paroles git clone https://github.com/Geriogerg/kiadi.git /opt/paroles
   ```
   Le groupe `docker` vaut un accès root : la clé SSH du déploiement ne peut lancer que `remote-deploy.sh` (point 5).
2. **Les réglages** : copier `deploy/env.example` en `/opt/paroles/.env` (`chmod 600`, propriétaire `paroles`) et
   remplacer chaque `<...>`. Garder une copie de `PAROLES_PII_KEY` hors du serveur : sans elle, les adresses
   enregistrées sont perdues.
3. **Les sauvegardes** : sur le poste du mainteneur, `age-keygen -o paroles-backup.key` ; la clé publique (`age1…`)
   va dans `BACKUP_AGE_RECIPIENT`, le fichier de la clé privée reste **hors du serveur**, en deux endroits. Le fichier
   de configuration de rclone (un stockage objet dans l'UE ⚠️ fournisseur à choisir) doit être lisible par
   l'utilisateur du conteneur de sauvegarde (uid 999) :
   ```sh
   sudo install -d /etc/paroles
   sudo install -o 999 -g 999 -m 400 rclone.conf /etc/paroles/rclone.conf
   ```
4. **Journaux et tâches du jour** :
   ```sh
   sudo install -D -m 644 deploy/journald.conf /etc/systemd/journald.conf.d/paroles.conf
   sudo systemctl restart systemd-journald
   sudo install -m 644 deploy/systemd/paroles-daily.service deploy/systemd/paroles-daily.timer /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now paroles-daily.timer
   ```
5. **La clé du déploiement** : une paire `ssh-keygen -t ed25519 -f deploy_key -C github-deploy` faite pour ça seul.
   Sa clé publique va dans `/home/paroles/.ssh/authorized_keys`, précédée de la commande forcée :
   ```
   command="/opt/paroles/deploy/remote-deploy.sh",restrict ssh-ed25519 AAAA… github-deploy
   ```
6. **Réseau** : ouvrir 22, 80 et 443 (TCP) et 443 (UDP, HTTP/3) ; un enregistrement DNS A (et AAAA) du domaine
   `SITE_DOMAIN` vers le serveur, avant le premier déploiement (Caddy demande son certificat au démarrage).

## Préparer GitHub (une fois)

Dans *Settings → Environments*, un environnement `staging` avec trois secrets :

| Secret | Contenu |
|---|---|
| `DEPLOY_HOST` | l'adresse du serveur |
| `DEPLOY_SSH_KEY` | la clé privée `deploy_key` du point 5 |
| `DEPLOY_KNOWN_HOSTS` | la ligne de `ssh-keyscan -t ed25519 <serveur>`, comparée à l'empreinte affichée par le serveur lui-même (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`) |

Après le premier tag, rendre public le paquet `paroles-api` (*Packages → paroles-api → Package settings*) : la
démo le tire sans compte. Le serveur, lui, se connecte à GHCR avec le jeton du job, qui disparaît à la fin du job.

## Une release

```sh
git tag -a v0.1.0 -m "v0.1.0" && git push origin v0.1.0
```

`.github/workflows/deploy.yml` lance la CI complète, puis les tests de pile (images de production construites et
lancées), pousse l'image de l'API qu'ils ont testée, puis se connecte au serveur. `deploy/remote-deploy.sh` y fait,
dans cet ordre :

1. récupère le tag et le sort dans le clone ;
2. tire l'image de l'API, construit le site et l'image de sauvegarde ; un échec ici ne change rien ;
3. si `backend/migrations` diffère de la release en service : une sauvegarde d'abord (sinon, rien ne change) ;
4. écrit la release dans `.env` (`PAROLES_VERSION`), démarre (`migrate`, puis le reste) et attend que
   `https://<domaine>/healthz` réponde à travers Caddy (30 essais, 5 secondes d'écart) ;
5. en cas d'échec sans migration, remet la release précédente et la redémarre ; **après une migration, il ne relance
   jamais l'ancien code sur le nouveau schéma** : il s'arrête et le dit.

**Règle des migrations** : une migration doit laisser fonctionner la release précédente (ajouter une colonne
facultative, une table ; supprimer seulement dans une release suivante). Après l'échec d'un déploiement qui a migré,
deux sorties : pousser un correctif (nouveau tag), ou restaurer la sauvegarde prise juste avant
(`docs/ops/restore.md`) et redéployer l'ancien tag. Jamais `alembic downgrade` en production : celui de 0035
efface les preuves des contributions en relecture (`contribution_evidence`) et refuse une archive `expired` ; celui
de 0039 refuse dès qu'un recours, une relecture de retour ou la décision d'un signalement existe (0039 ne se défait
pas une fois en service). La release précédente fonctionne sur le schéma de 0039 (colonnes facultatives, tables
nouvelles) ; un recours d'un compte supprimé par l'ancienne release pendant le déploiement reste ouvert jusqu'à sa
réponse. Celui de 0040 (S37, ADR-0037) refuse dès qu'un lot d'entrées, un tirage d'échantillon, un propos
« Vérifiée sur un échantillon » ou un compte d'importateur existe : 0040 ne se défait pas une fois en service. La
release précédente fonctionne sur le schéma de 0040 tant qu'aucun lot n'existe (elle n'a pas la route de dépôt,
donc aucun lot ne naît pendant le déploiement) ; une fois un lot déposé, elle ne lit plus les contributions
`import_batch` ni le niveau `sample_checked` : revenir en arrière, c'est restaurer la sauvegarde prise avant la
migration, jamais relancer l'ancienne image sur la base en service.

Lire un échec : l'onglet *Actions* de GitHub montre la sortie du serveur ; sur le serveur,
`docker compose --file docker-compose.prod.yml ps` et `... logs api`.

## Tâches du jour

Chaque jour à 03 h 30 UTC (rattrapées au démarrage si le serveur était éteint), `deploy/daily.sh` lance dans cet
ordre : la purge (`paroles ops purge`), l'accusé de réception des signalements en attente
(`paroles moderation acknowledge-pending`), les décisions sur les contributions dont l'auteur n'a pas encore reçu le
courriel (`paroles moderation notify-pending`, S25), la sauvegarde, l'alerte de budget (`paroles ops budget-alert`). Une étape
qui échoue n'arrête pas les suivantes ; elle écrit à `PAROLES_ALERT_EMAIL` (`paroles ops job-failed`).

```sh
systemctl list-timers paroles-daily.timer     # prochaine exécution
journalctl -u paroles-daily --since today     # ce qu'elle a fait
sudo systemctl start paroles-daily.service    # la lancer maintenant
```

## Commandes d'exploitation

Depuis `/opt/paroles`, sous le compte `paroles`, une commande `paroles` passe par le service `ops` :

```sh
docker compose --file docker-compose.prod.yml run --rm ops paroles moderation queue
docker compose --file docker-compose.prod.yml run --rm ops paroles ops costs
```

Chaque décision de modération laisse une ligne `moderation_decided` dans le journal (action et identifiants, aucun
texte) : c'est ce qui permet de la refaire après une restauration.
