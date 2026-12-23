# 0038. Voie A : un adaptateur proposé par pull request, relu sur une liste de contrôle, lancé sous le compte robot de sa source, commits signés (DCO) (S37b)

- Statut : proposed
- Date : 2026-12-23
- Décideur(s) : mainteneur (réponses aux trois questions du plan de S37b, le 23 décembre 2026 : source inventée pour
  l'exemple, DCO vérifié en CI, commande `add-bot`)

## Contexte

L'[ADR-0031](0031-communaute-d-abord-en-local-et-jeux-de-donnees-par-adaptateur-ou-par-fichier.md) ouvre deux voies aux
jeux de données de la communauté. La voie B (un fichier déposé sur le site, décidé en entier sur un échantillon) est
faite par S37a ([ADR-0037](0037-jeux-de-donnees-de-la-communaute-un-fichier-depose-decide-en-entier-sur-un-echantillon.md)).
Reste la voie A : un adaptateur proposé par une *pull request*, relu, puis lancé par le mainteneur
(`paroles import … --as bot:<source>`). Avant S37b :

- « un adaptateur n'écrit jamais en base » (ADR-0011, `docs/11-format-entree.md` §11.10) était une règle écrite, pas
  vérifiée : aucun des modules de `adapters/sources/` n'importait la base, mais rien ne l'interdisait ;
- le seul adaptateur, `an-syceron` (509 lignes), est trop complexe pour servir de modèle ;
- `paroles import` refuse un compte robot qui n'existe pas (`ImportRefusedError`), et les robots venaient d'une liste
  fixe du jeu de départ (`BOT_HANDLES` : `bot:vie-publique`, `bot:an`, `bot:podcast`, `bot:registry`) ;
- `CONTRIBUTING.md` disait « pas de DCO pour l'instant », une question à trancher avant d'accepter du code
  extérieur (point 16 de `docs/08-legal-checklist.md`, `docs/10-licensing.md`). Un adaptateur apporte du code et une
  fixture, un court extrait d'une source tierce.

## Options envisagées

**L'adaptateur d'exemple**
1. **Une source inventée** (l'« Assemblée d'Exemple », un tableau CSV, des orateurs fictifs) : court, aucune recherche
   de format, aucune nouvelle décision de produit ; mais il ne tourne jamais sur des données réelles.
2. **Les questions écrites de l'Assemblée nationale** : des données réelles, l'orateur par `an_actor_ref` ; mais une
   recherche de format, et une décision à prendre (une question écrite est-elle une prise de parole ?).
3. **Les débats du Sénat** : la source que le mainteneur a citée ; mais une recherche de format, et aucune personne
   du registre n'a d'identifiant du Sénat (`senat_ref`) aujourd'hui.

**Le compte robot d'une nouvelle source**
1. **Une commande `paroles admin add-bot bot:<source>`**, lancée une fois avant le premier import : rien à changer
   dans le jeu de départ ; aucun robot d'exemple dans chaque installation.
2. **La liste du jeu de départ**, complétée par la *pull request* : aucune commande ; mais le robot de l'exemple serait
   créé partout, production comprise.

**Le certificat d'origine des contributions de code**
1. **DCO vérifié en CI sur les *pull requests*** : chaque commit porte `Signed-off-by` avec l'adresse de son auteur
   (`git commit -s`) ; une trace, commit par commit, que l'auteur certifie avoir le droit de proposer ce code et ses
   extraits. Un script et un job de CI.
2. **Pas de DCO, une case à cocher** dans le modèle de *pull request*, en s'appuyant sur les conditions de GitHub (une
   contribution est sous la licence du dépôt) : moins de code ; une trace plus faible.
3. **Un accord de contributeur (CLA)** : permettrait de changer la licence ; lourd, et inutile à un projet sous
   AGPL qui n'a pas l'intention de la changer.

## Décision

1. **Un contrat d'`import-linter`** : `paroles.adapters.sources` n'importe ni `paroles.adapters.db`, ni
   `paroles.application`, ni `sqlalchemy`, ni `psycopg` (`backend/pyproject.toml`, contrat « Source adapters never
   write to the database » ; `include_external_packages = true`). Seule la commande d'un adaptateur
   (`cli/adapt.py`) lit la base, pour savoir quelles personnes sont actives. Vérifié en rouge par un module sonde qui
   importait l'unité de travail (non commité).
2. **`paroles admin add-bot bot:<source>`** (option 1) : crée le compte robot d'une source, avec son événement
   `app_user.created` (`origin: admin`) ; un nom sans le préfixe `bot:`, ou hors de a-z, 0-9, `_` et `-` après lui,
   est refusé par la règle du compte ; une seconde fois ne change rien (`application/seed.py::add_bot`). La liste du
   jeu de départ reste celle des sources du projet.
3. **L'adaptateur `exemple`** (option 1) : `adapters/sources/exemple.py`, `paroles adapt exemple --csv … --out …`,
   la fixture `tests/fixtures/exemple/` (source inventée, `exemple.example`) ; l'orateur trouvé par le QID que donne
   la source, puis son nom vérifié par `Person.is_named` ; les mots tels quels ; un rapport de ce qui est laissé de
   côté. Testé de bout en bout : `add-bot`, `adapt`, puis `import` deux fois (4 créées, publiques et cherchables, puis
   4 inchangées ; `test_adapt_exemple_then_import_as_its_bot_twice`).
4. **Une liste de contrôle de la relecture**, en huit points (licence, aucune écriture en base, personne, mots, dates
   et métadonnées, adresse, fixture, tests), dans `docs/11-format-entree.md` §11.10 et recopiée dans
   `.github/pull_request_template.md`. Une source tous droits réservés se discute d'abord dans une issue.
5. **DCO** (option 1) : chaque commit d'une *pull request* extérieure est signé par son auteur
   (`scripts/check-dco.sh BASE HEAD`, job `dco` de `ci.yml`, sur `pull_request` seulement ; les commits de fusion sont
   laissés de côté ; le journal nomme un commit par son empreinte et son sujet, jamais par l'adresse). Le mainteneur,
   qui commite directement sur `main` (pas de *pull request*), n'y est pas soumis. Cela tranche la question DCO du
   point 16 de la checklist juridique.

## Conséquences

- Positives :
  - « un adaptateur n'écrit jamais en base » est vérifié à chaque `make lint` et en CI ;
  - une personne qui veut apporter une source a un modèle court, une liste de ce que la relecture vérifie, et le
    chemin complet jusqu'à l'import ;
  - une nouvelle source n'oblige pas à changer le jeu de départ ;
  - chaque commit extérieur garde la trace de son certificat d'origine.
- Négatives / dettes :
  - l'adaptateur `exemple` est du code livré qui ne lit que sa fixture ; ses QID inventés n'existent pas dans le
    registre, et un import de ses entrées sur une vraie base s'arrête avant d'écrire ;
  - le job `dco` n'a jamais tourné sur une vraie *pull request* : son câblage est testé
    (`test_the_ci_checks_the_sign_offs_of_pull_requests_only`), son comportement sur des dépôts jetables, mais pas
    sur GitHub ⚠️ à regarder sur la première *pull request* extérieure ;
  - le DCO ne permet pas de changer la licence du code (ce n'est pas un CLA) ; la paraphrase du certificat dans
    `CONTRIBUTING.md` ⚠️ est à faire valider avec le reste du point 16 ;
  - une source dont les personnes se retrouvent par un identifiant que le registre n'a pas (le Sénat) demande d'abord
    un nouveau champ du registre, donc une migration.
- Suivi (conditions pour réviser cette décision) :
  - un premier adaptateur réel (Sénat, Parlement européen, autres législatures de l'Assemblée en S35) : vérifier que
    la liste de contrôle suffit, et la compléter de ce que la relecture aura trouvé ;
  - si des *pull requests* extérieures arrivent en nombre, envisager l'application DCO de GitHub à la place du
    script ;
  - si le projet devait un jour changer de licence, le DCO ne suffit pas : il faudrait l'accord de chaque auteur.
