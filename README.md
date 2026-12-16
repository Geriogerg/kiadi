# paroles

> **Projet en cours de construction.** Rien n'est encore en ligne : ce dépôt contient les fondations techniques
> (backend, API et site en squelette) et le chemin d'entrée des données (format d'entrée unique, import, adaptateur
> des comptes rendus de l'Assemblée nationale). Le backend contient aussi le découpage en passages, les vecteurs et la
> recherche hybride (`paroles index`, `paroles search`), le classement de la position et la synthèse, un harnais
> d'évaluation et l'API de recherche par affirmation (`/v1/claims`). Le harnais n'a pas encore de données annotées :
> rien de cela n'est mesuré. Depuis le 15 décembre 2026 (ADR-0030), le projet vise d'abord un produit **sans modèle de
> langage (LLM)**, testé en local : depuis S32, la position des passages vient d'un modèle NLI local, sans réseau ni
> dépense, et la synthèse attendra.
> `paroles` est un nom de code provisoire.

`paroles` est une plateforme ouverte, en cours de construction, qui vise à indexer des **prises de parole publiques,
réelles et sourcées**, de personnalités publiques (la France d'abord). On y saisira une **hypothèse**, et la plateforme
présentera les passages qui vont dans son sens et ceux qui vont contre, chacun avec son contexte et un lien vers sa source
d'origine, puis une conclusion chiffrée. Une synthèse rédigée automatiquement viendra plus tard (ADR-0030).

## Principes

1. **Uniquement des propos sourcés.** Seuls les mots de la personne sont repris, tels que publiés par leur source et
   toujours reliés à celle-ci (avec l'horodatage pour un audio ou une vidéo). Une paraphrase de journaliste n'est jamais
   une citation. Des erreurs de transcription ou d'attribution restent possibles : elles peuvent être signalées.
2. **Tout ce qui est affiché repose sur des sources.** Les passages sont classés en deux colonnes, « Pour » et
   « Contre ». Quand une synthèse rédigée automatiquement sera ajoutée, elle le sera à partir de ces seuls passages, et
   chacune de ses phrases renverra aux passages qui la fondent. La conclusion (par exemple « 75 % pour, 9 passages
   sur 12 ») est calculée à partir du classement des passages : elle mesure les passages trouvés dans les sources couvertes, pas l'opinion de la personne.
   Le classement est automatique et peut être erroné.
3. **Traçabilité complète.** Chaque prise de parole garde sa source, son archive, son contributeur et l'historique de
   ses modifications. Chaque résultat produit par un modèle garde le moteur utilisé, sa version et celle du prompt.
4. **Deux couches de données.** Les données collectées par la plateforme et celles ajoutées par les contributeurs
   suivent le même parcours de vérification. Un contenu que la vérification automatique contredit n'est pas publié ;
   un contenu invérifiable est masqué de la recherche par défaut ; un contenu communautaire est publié avec son statut
   de vérification et son contributeur. La vérification automatique n'est pas infaillible.
5. **Langue d'origine.** Une citation est toujours affichée dans sa langue d'origine. Une traduction automatique est
   signalée comme telle et ne sert jamais de citation.

## Démarrage rapide

Le poste de référence est un Mac avec Docker ; les mêmes commandes fonctionnent sous Linux.
Postgres tourne dans Docker ; l'API et le site tournent en natif.

1. Installer Docker, uv, Node 24, pnpm et jq (sous macOS : `brew install uv jq`, Node par un gestionnaire de versions).

2. À la racine du dépôt :

   ```bash
   bash scripts/check-env.sh                  # vérifie les outils
   cp .env.example .env                       # puis choisir les deux mots de passe dans .env
   cd backend && uv sync --all-groups && cd ..
   cd frontend && pnpm install && cd ..
   ```

   Sans `--extra ml` (torch, transformers), la recherche par affirmation répond 503.

3. Lancer, chacun dans son terminal :

   ```bash
   make db     # Postgres dans Docker
   make migrate && make seed   # la première fois, et après chaque nouvelle migration
   make models # une fois : les poids des modèles (environ 1,8 Go ; avec --extra ml)
   make api    # API sur http://localhost:8000 (vérification : /healthz), hors ligne
   make web    # site sur http://localhost:3000
   ```

`make help` liste les autres commandes. Charger les personnes et le jeu de départ (Assemblée nationale), changer de
port, pièges connus : [`docs/ops/dev.md`](docs/ops/dev.md).

Voir le site sur un jeu publié, sans rien installer d'autre que Docker et sans clé : `make demo`
([`docs/ops/demo.md`](docs/ops/demo.md) ; aucun jeu n'est encore publié).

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
| [`docs/11-format-entree.md`](docs/11-format-entree.md) | Format d'entrée des données (`paroles.statement/1`) |
| [`docs/adr/`](docs/adr/) | Décisions d'architecture |
| [`docs/ops/`](docs/ops/) | Environnement de développement, démo, déploiement, sauvegardes et restauration |

## Contribuer

Voir [`CONTRIBUTING.md`](CONTRIBUTING.md), le [code de conduite](CODE_OF_CONDUCT.md) et la
[politique de sécurité](SECURITY.md).

## Licences

- Code : [AGPL-3.0-or-later](LICENSE).
- Données : voir [`DATA_LICENSE.md`](DATA_LICENSE.md). Les propos cités restent sous le régime de leur source.
- Documentation : CC BY-SA 4.0.

---

**In English.** `paroles` (working title) is an open platform, under construction and not yet online, that aims to index
real, sourced public statements of public figures. A user enters a hypothesis; the platform shows the passages for and against it, with
their context and original source, and a percentage conclusion; a summary built only from those passages comes later. Documentation is in French.
