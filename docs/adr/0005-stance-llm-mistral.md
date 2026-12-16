# 0005. Classification de position par LLM (Mistral Small, sortie structurée) avec baselines NLI

- Statut : accepted (en partie remplacé par ADR-0010 : une synthèse générée est désormais affichée ; précisé par ADR-0017 : modèle Mistral Small 4 épinglé, NLI en évaluation seulement, cassettes, budget ; en partie remplacé par ADR-0030 : en production, la position vient d'un modèle NLI local, Mistral reste éteint jusqu'à la couche LLM)
- Date : 2026-11-25 (accepté le 2026-12-04)
- Décideur(s) : mainteneur

## Contexte
Discours politique nuancé (ironie, discours rapporté, conditionnel) ; budget ~5-10 €/mois.

## Options envisagées
1. **LLM API UE** (Mistral Small) — meilleure gestion du contexte.
2. NLI zéro-shot — gratuit, faible sur la nuance.
3. Modèle fine-tuné (X-Stance CC BY-NC) — interdit en production par la licence.
4. LLM ouvert auto-hébergé — infra GPU hors budget.

## Décision
Option 1 en production, 2 comme baseline et repli, 4 comme cible « souveraineté » future. Sorties : étiquette + drapeaux + span justificatif. Depuis ADR-0010, le LLM rédige aussi une synthèse, fondée sur les seuls passages affichés. Version de modèle datée épinglée.

## Conséquences
+ Qualité. − Dérive fournisseur (eval hebdomadaire), coût variable (cache + plafond). Résultats test à ajouter après S10.
