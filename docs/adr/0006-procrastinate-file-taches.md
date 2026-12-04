# 0006. File de tâches Procrastinate (PostgreSQL)

- Statut : accepted
- Date : 2026-11-25 (accepté le 2026-12-04)
- Décideur(s) : mainteneur

## Contexte
Tâches d'ingestion, d'indexation, d'archivage, de scoring ; pas d'envie d'ajouter Redis.

## Options envisagées
1. **Procrastinate** (MIT, Postgres) — ⚠️ cherche des mainteneurs.
2. Celery + Redis.
3. Dramatiq + Redis.
4. Prefect/Dagster — surdimensionnés.

## Décision
Option 1 derrière le port `TaskQueue` ; étapes idempotentes suivies en base (`pipeline_step`).

## Conséquences
Basculer vers Dramatiq si Procrastinate n'a plus de release pendant 12 mois ou bloque une montée de version Python/Postgres.
