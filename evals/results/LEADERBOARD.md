# Classement des évaluations

Généré par `paroles eval retrieval`, `paroles eval stance`, `paroles eval topics`, `paroles eval verification` ou `paroles eval leaderboard` : ne pas modifier à la main. Méthode : `docs/07-evaluation.md` §7.2–7.4 ; intervalles à 95 % par bootstrap sur les hypothèses (sur les passages pour les thèmes ; de Wilson sur les cas pour la vérification).

## verification_text_v1 · dev

### Vérification

| Configuration | Faux positifs | Rappel (dans le périmètre) | Rappel (tous les vrais cas) | Part en revue | Accord | Montrés à tort | Cas | Date | Révision | Résultat |
|---|---|---|---|---|---|---|---|---|---|---|
| verbatim | **0.000** [0.000–0.021] | **1.000** [0.926–1.000] | **0.632** [0.519–0.731] | **0.207** [0.163–0.258] | **0.967** [0.939–0.983] | 9 | 276 | 2026-12-17 | `58dfb3d` | [JSON](2026-12-17_58dfb3d_verification_text_v1-dev_verbatim.json) |
