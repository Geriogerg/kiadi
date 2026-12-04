# 0002. PostgreSQL 18 comme unique datastore (données, vecteurs, plein texte, file de tâches)

- Statut : accepted
- Date : 2026-11-25 (accepté le 2026-12-04)
- Décideur(s) : mainteneur

## Contexte
Besoin de transactions entre contenu, versions et index ; une seule sauvegarde ; VPS 8 Go.

## Options envisagées
1. **Postgres + pgvector + FTS + Procrastinate**.
2. Postgres + Qdrant + Meilisearch + Redis — meilleures performances spécialisées, 4 systèmes à opérer et synchroniser.

## Décision
Option 1. FTS natif d'abord ; pg_textsearch (licence PostgreSQL) ou ParadeDB (AGPL) à évaluer si le rappel lexical est insuffisant.

## Conséquences
+ Simplicité, cohérence transactionnelle, historique. − Limites de passage à l'échelle (> plusieurs millions de passages) ; réévaluer à 5 M passages ou p95 > 1 s.
