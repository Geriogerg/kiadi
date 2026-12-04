# 0001. Monolithe modulaire hexagonal (Python) + frontend Next.js

- Statut : accepted
- Date : 2026-11-25 (accepté le 2026-12-04)
- Décideur(s) : mainteneur

## Contexte
Projet maintenu par une seule personne, plusieurs années ; besoin de remplacer modèles/fournisseurs sans réécriture.

## Options envisagées
1. **Microservices** (ingestion, ML, API séparés) — isolation, mais coût d'exploitation prohibitif seul.
2. **Monolithe modulaire hexagonal** — un paquet `paroles`, ports/adaptateurs, frontières vérifiées par import-linter ; 3 points d'entrée (api, worker, cli).

## Décision
Option 2.

## Conséquences
+ Un seul déploiement, refactorisations simples, tests de contrat par port. − Discipline requise (import-linter en CI). Réviser si un composant a un profil de charge radicalement différent (ex. ASR auto-hébergé sur GPU).
