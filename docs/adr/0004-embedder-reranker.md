# 0004. Choix de l'embedder et du reranker (à compléter avec les résultats S09)

- Statut : accepted
- Date : 2026-11-25 (accepté le 2026-12-04)
- Décideur(s) : mainteneur

## Contexte
Recherche hybride sur passages politiques en français ; requêtes sur CPU.

## Options envisagées
1. Qwen3-Embedding-0.6B (Apache 2.0)
2. BGE-M3 (MIT)
3. Rerankers : bge-reranker-v2-m3 vs Qwen3-Reranker-0.6B vs aucun

## Décision
⚠️ Provisoire : Qwen3-Embedding-0.6B + bge-reranker-v2-m3. Décision finale sur `evals/results` (dev) : reranker conservé seulement si +2 pts nDCG@10 et p95 < 3 s CPU.

## Conséquences
Réindexation complète si changement d'embedder (une colonne/un index par modèle).
Précisé par ADR-0013 (S07) : un seul index, d'un seul modèle imposé par la base ; changer de modèle efface les vecteurs puis les recalcule (`paroles index embed --replace`).
