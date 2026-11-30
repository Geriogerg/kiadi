# 0005. Classification de position par LLM (Mistral Small, sortie structurée) avec baselines NLI

- Statut : proposed
- Date : 2026-11-25
- Décideur(s) : mainteneur

## Contexte
Discours politique nuancé (ironie, discours rapporté, conditionnel) ; principe « ne jamais conclure » ; budget ~5-10 €/mois.

## Options envisagées
1. **LLM API UE** (Mistral Small) — meilleure gestion du contexte.
2. NLI zéro-shot — gratuit, faible sur la nuance.
3. Modèle fine-tuné (X-Stance CC BY-NC) — interdit en production par la licence.
4. LLM ouvert auto-hébergé — infra GPU hors budget.

## Décision
Option 1 en production, 2 comme baseline et repli, 4 comme cible « souveraineté » future. Sorties : étiquette + drapeaux + span justificatif, jamais de prose affichée. Version de modèle datée épinglée.

## Conséquences
+ Qualité. − Dérive fournisseur (eval hebdomadaire), coût variable (cache + plafond). Résultats test à ajouter après S10.
