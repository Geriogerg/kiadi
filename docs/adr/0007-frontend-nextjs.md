# 0007. Frontend Next.js 16 auto-hébergé, client API généré

- Statut : accepted
- Date : 2026-11-25 (accepté le 2026-12-04)
- Décideur(s) : mainteneur

## Contexte
Pages profil partageables (SSR, aperçus sociaux), connaissance de React, déploiement sans Vercel.

## Options envisagées
1. **Next.js 16** (output standalone).
2. React Router 8 framework mode.
3. SvelteKit 3.
4. SPA Vite.

## Décision
Option 1 ; types uniquement via openapi-typescript ; aucune logique métier côté front.

## Conséquences
+ Écosystème, SSR. − Complexité du framework ; React Router 8 reste l'alternative si Next devient pénible hors Vercel.
