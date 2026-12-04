# Contribuer

Merci de votre intérêt pour le projet. Il est en cours de construction : le plus utile aujourd'hui est de signaler un
problème ou de proposer une amélioration dans une issue avant d'écrire du code.

## Les règles du projet, avant tout

La section « Principes » du [`README.md`](README.md) résume les principes non négociables ([`CLAUDE.md`](CLAUDE.md)
contient les consignes de travail détaillées du projet). Les trois qui comptent le plus pour une contribution :

1. **Uniquement des propos sourcés.** Une prise de parole est le mot pour mot de la personne, avec un lien vers la source
   d'origine. Une paraphrase de journaliste n'est jamais une citation.
2. **Tout ce qui est affiché repose sur des sources.** La synthèse d'un résultat n'utilise que les passages affichés,
   et la conclusion chiffrée est calculée à partir de leur classement, jamais rédigée librement par un modèle.
3. **Dépôt public.** Jamais de secret, de donnée personnelle, de corpus brut, de fichier audio ou vidéo, de transcription
   complète d'émission ni d'article de presse complet dans un commit. Les jeux de test utilisent de courts extraits de
   textes sous Licence Ouverte (Etalab) ou des données synthétiques.

## Installer et lancer

Voir le [`README.md`](README.md) pour le démarrage rapide et [`docs/ops/dev.md`](docs/ops/dev.md) pour
l'environnement de développement et le jeu de départ (macOS ou Linux ; Windows n'est pas pris en charge).

## Vérifications à lancer avant de proposer un changement

```bash
make lint        # ruff, mypy --strict, import-linter, eslint, tsc, prettier
make test        # tests rapides du backend (sans Docker)
make test-int    # tous les tests du backend, avec un vrai Postgres (Docker doit tourner)
cd frontend && pnpm test
```

Pour lancer automatiquement une partie de ces vérifications (formatage, détection de secrets, typage, lint) à chaque
commit :

```bash
cd backend && uv run pre-commit install
```

Les tests restent à lancer avec `make test`. L'intégration continue relance tout à chaque `push` et sur chaque
_pull request_.

## Commits

- **Conventional Commits**, en anglais : `feat(search): …`, `fix(api): …`, `docs: …`. Des commits petits et atomiques.
- Pas de signature DCO (`git commit -s`) pour l'instant : une contribution de code est publiée sous la licence du
  projet (AGPL-3.0-or-later). La question sera revue avant d'ouvrir les contributions (V2).
- Le code, les identifiants, les commentaires et les messages de commit sont en **anglais**. Les textes de l'interface
  et la documentation de `docs/` sont en **français**.

## Pull requests

- Le mainteneur travaille seul et commite directement sur `main`, sans branche ni _pull request_. Les règles
  ci-dessous valent pour ses commits comme pour une contribution extérieure.
- Une _pull request_ par sujet, développée en TDD : pour chaque comportement, le test d'abord (il échoue), puis le code
  qui le fait passer. Une correction de bug commence par un test qui reproduit le bug.
- Mettre à jour la documentation concernée. Une décision structurante (nouvelle dépendance importante, choix de modèle,
  principe du schéma) demande un ADR dans `docs/adr/`.
- Toute nouvelle dépendance est justifiée dans la description.

## Signaler une erreur sur une source ou une attribution

Une fois la plateforme en ligne, utilisez le modèle d'issue « Correction d'une source ». N'y mettez aucune donnée
personnelle.

## Sécurité

Pas d'issue publique pour une vulnérabilité : voir [`SECURITY.md`](SECURITY.md).

## Licences

Les contributions de code sont publiées sous [AGPL-3.0-or-later](LICENSE). Le régime des données est décrit dans
[`DATA_LICENSE.md`](DATA_LICENSE.md). Le [code de conduite](CODE_OF_CONDUCT.md) s'applique à tous les espaces du projet.
