# Évaluations

Plan d'évaluation : `docs/07-evaluation.md`.

| Dossier | Contenu |
|---|---|
| `datasets/<version>/` | un jeu d'évaluation par version (`v1` : S08). `test.jsonl` est **verrouillé** : une correction donne une nouvelle version. Fichiers : `docs/07-evaluation.md` §7.1 ; fiche : `DATASHEET.md`. |
| `annotation/` | le guide d'annotation (`GUIDE.md`) et la configuration de Label Studio (`label_studio.xml`, ADR-0014). |
| `configs/` | une configuration par système évalué (`<nom>.yaml`) ; recherche : les six systèmes de `docs/07-evaluation.md` §7.3 (S09). |
| `results/` | un JSON par run (`<date>_<révision>_<jeu>-<split>_<config>.json`) et `LEADERBOARD.md`, régénéré à chaque run. Procédure : `docs/ops/eval-retrieval.md`. |

Construire et annoter un jeu : `docs/ops/annotation.md`.

Licence des annotations : CC BY-SA 4.0. Les extraits de comptes rendus de l'Assemblée nationale restent sous la Licence Ouverte Etalab 2.0 (ADR-0008).
