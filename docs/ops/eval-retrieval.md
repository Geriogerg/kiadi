# Mesurer la recherche (S09)

Procédure pour comparer les six systèmes de `docs/07-evaluation.md` §7.3 sur le jeu v1, une fois l'annotation faite (S08b). Décisions et conventions de mesure : ADR-0016 ; décision sur l'embedder et le reranker : ADR-0004. Les commandes `paroles` se lancent depuis `backend/`.

## 0. Avant de commencer

- Le jeu v1 a ses splits (`paroles eval split`) : `evals/datasets/v1/dev.jsonl` porte les étiquettes *gold* ; les qrels en sont tirés (jamais de `qrels.jsonl`).
- Le *pool* couvre tous les systèmes mesurés (`docs/ops/annotation.md` §2) ; sinon judged@10 et judged@20 baissent et les systèmes absents du *pool* sont sous-estimés.
- L'extra `ml` est installé (`uv sync --all-groups --extra ml`) et les modèles sont téléchargés (épinglés dans `paroles.settings`).
- La base de développement contient le jeu de départ complet, avec l'index d'un seul modèle (ADR-0013).
- Les fichiers suivis par git sont commités : sinon la révision du résultat finit en `-dirty`. `evals/results/` ne compte pas : chaque run y réécrit `LEADERBOARD.md`.

## 1. Les configurations

Une par fichier dans `evals/configs/`, nommée d'après le fichier :

| Fichier | Système |
|---|---|
| `lexical.yaml` | (1) plein texte seul |
| `dense-qwen3.yaml` | (2) vecteurs Qwen3-Embedding-0.6B |
| `dense-bge-m3.yaml` | (3) vecteurs BGE-M3 |
| `hybrid-qwen3.yaml` | (4) hybride RRF avec Qwen3 |
| `hybrid-qwen3-bge-reranker.yaml` | (5) (4) + bge-reranker-v2-m3 sur le top 50 |
| `hybrid-qwen3-qwen3-reranker.yaml` | (6) (4) + Qwen3-Reranker-0.6B sur le top 50 |

Le plein texte (`lexical`, et la moitié plein texte de `hybrid`) ne cherche ni les noms de la personne ni les mots de position (`hybrid-rrf@2`, ADR-0022) : un résultat de `hybrid-rrf@1` ne se compare pas à un résultat de `@2`. `uv run python ../scripts/fulltext_misses.py` compte, en lecture seule, les hypothèses sans résultat plein texte sur la base configurée.

Clés : `retriever` (`lexical`, `dense`, `hybrid`), `embedder`, `reranker`, `ks` (rangs mesurés, par défaut 5, 10, 20, 50), `candidates` (100), `rerank_depth` (50), `min_relevance` (1 : un passage périphérique compte), `resamples` (1 000) et `seed` (42) du bootstrap. Une clé inconnue est refusée.

Si BGE-M3 l'emporte en (2)/(3), **copiez** (4), (5) et (6) avec `embedder: bge-m3` (par exemple `hybrid-bge-m3.yaml`, `hybrid-bge-m3-bge-reranker.yaml`), sans modifier les fichiers Qwen3 : le verdict du reranker compare chaque configuration à celle du même embedder sans reranker. Le *pool* doit alors contenir aussi les rerankers avec BGE-M3 (`docs/ops/annotation.md` §2).

## 2. L'ordre des runs

L'index ne contient qu'un modèle à la fois : on groupe les runs par embedder.

```sh
# Index Qwen3
uv run paroles eval retrieval --config ../evals/configs/lexical.yaml --dataset ../evals/datasets/v1
uv run paroles eval retrieval --config ../evals/configs/dense-qwen3.yaml --dataset ../evals/datasets/v1
uv run paroles eval retrieval --config ../evals/configs/hybrid-qwen3.yaml --dataset ../evals/datasets/v1
uv run paroles eval retrieval --config ../evals/configs/hybrid-qwen3-bge-reranker.yaml --dataset ../evals/datasets/v1
uv run paroles eval retrieval --config ../evals/configs/hybrid-qwen3-qwen3-reranker.yaml --dataset ../evals/datasets/v1

# Index BGE-M3 (puis revenir à Qwen3, le modèle de production, s'il n'est pas battu)
uv run paroles index embed --model bge-m3 --replace
uv run paroles eval retrieval --config ../evals/configs/dense-bge-m3.yaml --dataset ../evals/datasets/v1
uv run paroles index embed --model qwen3-embedding-0.6b --replace
```

`eval retrieval` charge l'embedder et le reranker nommés par la configuration, pas ceux de `.env`. Une configuration dont l'embedder n'est pas celui de l'index est refusée (`ConfigurationError`), sans résultat écrit.

**Latence** : première lecture, avant le jeu annoté : 50 passages synthétiques notés sur le CPU de la machine du mainteneur (float32, lots de 16, machine au repos, `tests/ml/test_reranker_latency.py`) : p95 de 4,43 s pour bge-reranker-v2-m3 et de 12,78 s pour Qwen3-Reranker-0.6B (p50 4,41 s et 12,49 s ; 4,40 s et 12,30 s à une seconde mesure) ; le seuil de 3 s n'est pas tenu sur le top 50. Mesurer sur CPU (`PAROLES_EMBEDDING_DEVICE=cpu`, `PAROLES_RERANKER_DEVICE=cpu`, les valeurs par défaut), machine au repos. Le seuil de 3 s de p95 vaut pour le CPU du serveur : le confirmer sur le VPS en S17.

## 3. Les résultats

- Chaque run écrit `evals/results/<AAAA-MM-JJ>_<révision>_<jeu>-<split>_<config>.json` (un run de test ne remplace jamais celui de dev ; relancer la même configuration sur le même split, le même jour et à la même révision remplace le fichier) : configuration, modèles et versions de prompt exacts, empreinte SHA-256 du split, métriques avec leur intervalle à 95 %, et pour chaque hypothèse son classement, ses métriques et sa latence (pour l'analyse d'erreurs).
- `evals/results/LEADERBOARD.md` est régénéré à chaque run (ou par `uv run paroles eval leaderboard --results ../evals/results`) : la dernière mesure de chaque configuration, un tableau par jeu, split et seuil de pertinence, la meilleure valeur de chaque colonne en gras, et le verdict du reranker (+0,02 de nDCG@10 par rapport à la même configuration sans reranker, et p95 sous 3 s).
- Commitez les résultats et le classement avec le code qui les a produits.

## 4. Après les mesures

- Réviser ADR-0004 avec les chiffres : l'embedder, et le reranker s'il passe le seuil (`PAROLES_RERANKER`).
- `--split test` est réservé à la mesure finale, une fois les choix faits sur dev ; la commande refuse un split test dont le verrou est rompu.
