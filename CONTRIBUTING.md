# Contribuer

Merci de votre intérêt pour le projet. Il est en cours de construction : le plus utile aujourd'hui est de signaler un
problème ou de proposer une amélioration dans une issue avant d'écrire du code.

## Les règles du projet, avant tout

La section « Principes » du [`README.md`](README.md) résume les principes non négociables ([`CLAUDE.md`](CLAUDE.md)
contient les consignes de travail détaillées du projet). Les trois qui comptent le plus pour une contribution :

1. **Uniquement des propos sourcés.** Une prise de parole est le mot pour mot de la personne, avec un lien vers la source
   d'origine. Une paraphrase de journaliste n'est jamais une citation.
2. **La plateforme ne conclut jamais.** Aucun texte, dans l'interface, les prompts, les tests, la documentation ou les
   messages de commit, ne dit ce qu'une personne pense ou soutient, ni ne donne de verdict, de score ou de ratio.
3. **Dépôt public.** Jamais de secret, de donnée personnelle, de corpus brut, de fichier audio ou vidéo, de transcription
   complète d'émission ni d'article de presse complet dans un commit. Les jeux de test utilisent de courts extraits de
   textes sous Licence Ouverte (Etalab) ou des données synthétiques.

## Installer et lancer

Voir le [`README.md`](README.md) pour le démarrage rapide et [`docs/ops/windows.md`](docs/ops/windows.md) pour les
particularités de Windows.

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

Les tests restent à lancer avec `make test`. L'intégration continue relance tout sur chaque _pull request_.

## Commits

- **Conventional Commits**, en anglais : `feat(search): …`, `fix(api): …`, `docs: …`. Des commits petits et atomiques.
- **DCO** : chaque commit est signé avec `git commit -s`. Par cette signature (`Signed-off-by:`), vous certifiez avoir le
  droit de soumettre le code sous la licence du projet, selon le [Developer Certificate of Origin](https://developercertificate.org/).
- Le code, les identifiants, les commentaires et les messages de commit sont en **anglais**. Les textes de l'interface
  et la documentation de `docs/` sont en **français**.

## Pull requests

- Une _pull request_ par sujet, avec des tests pour ce qui change. Une correction de bug commence par un test qui échoue.
- Mettre à jour la documentation concernée. Une décision structurante (nouvelle dépendance importante, choix de modèle,
  principe du schéma) demande un ADR dans `docs/adr/`.
- Toute nouvelle dépendance est justifiée dans la description.
- Un changement de texte d'interface ou de prompt est relu sous l'angle de la neutralité.

## Signaler une erreur sur une source ou une attribution

Une fois la plateforme en ligne, utilisez le modèle d'issue « Correction d'une source ». N'y mettez aucune donnée
personnelle.

## Sécurité

Pas d'issue publique pour une vulnérabilité : voir [`SECURITY.md`](SECURITY.md).

## Licences

Les contributions de code sont publiées sous [AGPL-3.0-or-later](LICENSE). Le régime des données est décrit dans
[`DATA_LICENSE.md`](DATA_LICENSE.md). Le [code de conduite](CODE_OF_CONDUCT.md) s'applique à tous les espaces du projet.
