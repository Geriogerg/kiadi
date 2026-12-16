# 0010. Résultat avec synthèse et conclusion chiffrée ; neutralité reportée ; TDD

- Statut : accepted (en partie remplacé par ADR-0030 : la synthèse est reportée à la couche LLM ; colonnes et conclusion calculée par le code inchangées)
- Date : 2026-12-02
- Décideur(s) : mainteneur
- Remplace en partie : ADR-0005 (« jamais de prose affichée »), principes 2 et 3 de `CLAUDE.md` avant cette date

## Contexte
Jusqu'ici, deux principes encadraient le produit :
- **« La plateforme ne conclut jamais »** : pas de verdict, de score, de ratio ni de prose générée au sujet d'une personne ; seulement des étiquettes et des passages, côte à côte.
- **Neutralité** : grille d'équilibre entre cinq familles politiques dans `persons.yaml` (au moins 4 personnes par famille, vérifié par un test), métriques d'équité par famille, hypothèses d'évaluation symétriques, sous-agent `neutrality-reviewer`, test de formulations interdites, page `/couverture` par famille.

Le mainteneur veut un résultat plus directement utile, et ne veut pas investir maintenant dans la neutralité. La seule exigence gardée est celle des **sources** : chaque élément affiché repose sur des propos réels, cités mot pour mot et liés à leur source.

## Options envisagées
1. **Garder les deux principes** : sûr juridiquement, mais le résultat ne répond pas à la question posée par l'utilisateur.
2. **Synthèse et conclusion, sans exigence de source sur la synthèse** : simple, mais une synthèse libre d'un LLM peut inventer ou déformer des propos.
3. **Synthèse et conclusion fondées uniquement sur les passages sourcés affichés**, neutralité reportée.

## Décision
**Option 3.**

- **Résultat d'une recherche** :
  1. deux colonnes, « Pour » et « Contre », avec les passages sourcés (citation exacte, lien source, horodatage), plus les passages nuancés ;
  2. une **synthèse** de ce que la personne a dit sur le sujet, générée par le LLM **à partir des seuls passages affichés** ; chaque phrase de la synthèse renvoie aux passages qui la fondent, et toute citation entre guillemets doit figurer mot pour mot dans un passage (vérifié par le code, sinon la synthèse n'est pas affichée) ;
  3. une **conclusion chiffrée**, calculée par le code (pas par le LLM) à partir des étiquettes : le côté majoritaire et sa part, par exemple « 75 % pour (9 passages sur 12) ». Par défaut, la part est calculée sur les passages « pour » et « contre » ; les passages nuancés sont comptés à part et affichés. La formule exacte est fixée à S11 et publiée dans la méthodologie.
- **Traçabilité** : la synthèse stocke `engine`, `engine_version`, `prompt_version` et la liste des passages utilisés, comme les jugements de position.
- **Neutralité reportée** : plus de famille politique dans `persons.yaml` (les 30 personnes sont gardées, triées par nom), plus de grille d'équilibre ni de seuil `PAROLES_REGISTRY_MIN_PERSONS_PER_FAMILY`, plus de sous-agent `neutrality-reviewer`, de test de formulations interdites, de métriques d'équité par famille, d'hypothèses symétriques ni de page `/couverture`. Le schéma de `persons.yaml` refuse tout champ inconnu.
- **Gardé** : citations exactes et sourcées uniquement (`is_direct_quote`), traductions automatiques jamais présentées comme citations, traçabilité complète, couches de données et vérification des contributions (ADR-0009), personnes privées interdites, checklist juridique (`docs/08-legal-checklist.md`), pages de recherche en `noindex` et partage par lien opaque.
- **Méthode de développement** : TDD (test d'abord, rouge, puis vert, puis refactorisation), inscrit dans la skill `/step`, `CLAUDE.md` et `docs/04-quality.md` §4.4.

## Conséquences
- Positives : le résultat répond directement à la question ; la synthèse reste vérifiable (chaque phrase pointe vers des passages sourcés) ; moins de travail avant la démo (pas de grille, pas d'équité par famille, pas de relecture de neutralité).
- Négatives / dettes :
  - **risque juridique plus élevé** : une conclusion du type « 75 % pour » sur une hypothèse saisie par un tiers ressemble davantage à une imputation de la plateforme (diffamation, point 3 de la checklist juridique) ; à soumettre au juriste avant la mise en ligne publique ;
  - le pourcentage dépend de la couverture des sources : il mesure les passages trouvés, pas l'opinion de la personne ; la méthodologie doit le dire ;
  - une erreur de classement change maintenant un chiffre affiché, pas seulement une carte (risque R2) ;
  - la perception de partialité (R3) et le déséquilibre de couverture (R4) ne sont plus mesurés.
- Suivi : rouvrir la neutralité (grille, métriques d'équité, relecture des formulations) avant la mise en ligne publique, ou plus tôt sur décision du mainteneur ; réviser la conclusion chiffrée sur avis juridique.
