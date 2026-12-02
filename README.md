# paroles

> **Projet en cours de construction.** Rien n'est encore en ligne : ce dépôt contient les fondations techniques
> (squelette du backend, de l'API et du site). `paroles` est un nom de code provisoire.

`paroles` est une plateforme ouverte, en cours de construction, qui vise à indexer des **prises de parole publiques,
réelles et sourcées**, de personnalités publiques (la France d'abord). On y saisira une **hypothèse**, et la plateforme
présentera les passages qui s'y rapportent, chacun avec son contexte et un lien vers sa source d'origine.

## Principes

1. **Uniquement des propos sourcés.** Seuls les mots de la personne sont repris, tels que publiés par leur source et
   toujours reliés à celle-ci (avec l'horodatage pour un audio ou une vidéo). Une paraphrase de journaliste n'est jamais
   une citation. Des erreurs de transcription ou d'attribution restent possibles : elles peuvent être signalées.
2. **La plateforme ne conclut jamais.** L'affirmation saisie reste « Votre hypothèse ». Les passages sont présentés côte
   à côte, dans deux colonnes toujours affichées, « Va dans ce sens » et « Va contre », même quand l'une est vide.
   Pas de verdict, pas de score, pas de ratio, pas de « position » calculée. Chaque étiquette qualifie la relation
   entre un passage et l'hypothèse, jamais la personne ; elle est produite automatiquement et peut être erronée.
3. **Neutralité.** Un objectif de couverture équilibrée entre sensibilités politiques, suivi avec une grille de
   référence, une méthodologie qui sera publique, un code ouvert. Cet objectif ne garantit pas que les sources couvertes
   soient exhaustives.
4. **Traçabilité complète.** Chaque prise de parole garde sa source, son archive, son contributeur et l'historique de
   ses modifications. Chaque résultat produit par un modèle garde le moteur utilisé, sa version et celle du prompt.
5. **Deux couches de données.** Les données collectées par la plateforme et celles ajoutées par les contributeurs
   suivent le même parcours de vérification. Un contenu que la vérification automatique contredit n'est pas publié ;
   un contenu invérifiable est masqué de la recherche par défaut ; un contenu communautaire est publié avec son statut
   de vérification et son contributeur. La vérification automatique n'est pas infaillible.
6. **Langue d'origine.** Une citation est toujours affichée dans sa langue d'origine. Une traduction automatique est
   signalée comme telle et ne sert jamais de citation.

## Démarrage rapide (Windows 11)

Le poste de référence est Windows 11 avec **Git Bash** et Docker Desktop. Postgres tourne dans Docker ; l'API et le site
tournent en natif.

1. Installer les outils, dans PowerShell :

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1
   ```

2. Dans Git Bash, à la racine du dépôt :

   ```bash
   bash scripts/check-env.sh                  # vérifie les outils
   cp .env.example .env                       # puis choisir les deux mots de passe dans .env
   cd backend && uv sync --all-groups && cd ..
   cd frontend && pnpm install && cd ..
   ```

3. Lancer, chacun dans son terminal :

   ```bash
   make db     # Postgres dans Docker
   make migrate && make seed   # la première fois, et après chaque nouvelle migration
   make api    # API sur http://localhost:8000 (vérification : /healthz)
   make web    # site sur http://localhost:3000
   ```

`make help` liste les autres commandes. En cas de port déjà pris ou d'autre surprise sous Windows :
[`docs/ops/windows.md`](docs/ops/windows.md).

Sous Linux et macOS, les mêmes commandes `make` fonctionnent une fois Docker, uv, Node et pnpm installés.

## Vérifications

```bash
make lint        # ruff, mypy --strict, import-linter, eslint, tsc, prettier
make test        # tests rapides du backend
make test-int    # tous les tests du backend, avec un vrai Postgres
cd frontend && pnpm test
```

## Documentation

| Document | Contenu |
|---|---|
| [`docs/01-hypotheses.md`](docs/01-hypotheses.md) | Contraintes, hypothèses de travail, décisions structurantes |
| [`docs/02-tech-study.md`](docs/02-tech-study.md) | Étude technique |
| [`docs/03-architecture.md`](docs/03-architecture.md) | Architecture, modèle de données, API |
| [`docs/04-quality.md`](docs/04-quality.md) | Qualité, tests, intégration continue |
| [`docs/05-roadmap.md`](docs/05-roadmap.md) | Feuille de route |
| [`docs/07-evaluation.md`](docs/07-evaluation.md) | Évaluation des modèles |
| [`docs/08-legal-checklist.md`](docs/08-legal-checklist.md) et [`docs/09-risks.md`](docs/09-risks.md) | Points juridiques et risques |
| [`docs/10-licensing.md`](docs/10-licensing.md) | Choix des licences |
| [`docs/adr/`](docs/adr/) | Décisions d'architecture |

## Contribuer

Voir [`CONTRIBUTING.md`](CONTRIBUTING.md), le [code de conduite](CODE_OF_CONDUCT.md) et la
[politique de sécurité](SECURITY.md).

## Licences

- Code : [AGPL-3.0-or-later](LICENSE).
- Données : voir [`DATA_LICENSE.md`](DATA_LICENSE.md). Les propos cités restent sous le régime de leur source.
- Documentation : CC BY-SA 4.0.

---

**In English.** `paroles` (working title) is an open platform, under construction and not yet online, that aims to index
real, sourced public statements of public figures. A user enters a hypothesis; the platform shows the related passages side by side with
their context and original source, and never draws a conclusion. Documentation is in French.
