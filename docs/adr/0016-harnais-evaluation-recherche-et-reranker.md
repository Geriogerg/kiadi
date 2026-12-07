# 0016. Harnais d'évaluation de la recherche et reranker

- Statut : proposed
- Date : 2026-12-07
- Décideur(s) : mainteneur

## Contexte
L'étape S09 (`docs/05-roadmap.md`) compare six systèmes de recherche (`docs/07-evaluation.md` §7.3) : plein texte seul, vecteurs Qwen3, vecteurs BGE-M3, hybride RRF, hybride + bge-reranker-v2-m3, hybride + Qwen3-Reranker-0.6B. ADR-0004 garde le reranker seulement s'il apporte +2 points de nDCG@10 et reste sous 3 s de p95 sur CPU.

Depuis ADR-0015, l'annotation (S08b) vient après le produit : le harnais se construit maintenant, sur des données synthétiques, et les chiffres viendront avec les qrels. Il fallait fixer dès maintenant ce qui change les chiffres sans en avoir l'air :
- d'où viennent les jugements de pertinence (le verrou d'ADR-0014 couvre `test.jsonl`, pas `qrels.jsonl`) ;
- ce qui compte comme pertinent (grades 0, 1, 2) ;
- comment traiter un passage que personne n'a jugé, et une hypothèse sans passage pertinent ;
- où le reranker se place dans la recherche.

Preuves disponibles :
- tests des métriques sur des cas calculés à la main (`backend/tests/unit/domain/test_ir_metrics.py`) ;
- contrat commun des rerankers, avec un faux en CI et les vrais modèles en local (`backend/tests/contract/test_reranker_contract.py`) ;
- ⚠️ aucun résultat sur le jeu v1 : `evals/results/` est vide jusqu'à S08b.

## Options envisagées
1. **Qrels lus dans `qrels.jsonl`**
   - Avantages : un seul fichier, déjà écrit par `paroles eval gold`.
   - Inconvénients : le fichier n'est pas verrouillé et mélange dev et test ; une évaluation « sur dev » pourrait lire des jugements de test.
2. **Qrels tirés des étiquettes *gold* du fichier du split** (`dev.jsonl` ou `test.jsonl`)
   - Avantages : les jugements de test sont ceux du fichier verrouillé ; l'empreinte SHA-256 du fichier entre dans chaque résultat.
   - Inconvénient : `qrels.jsonl` ne sert plus qu'à l'annotation.

Pour la pertinence :
1. **Seul le grade 2 (direct) compte** : des chiffres plus sévères, mais un passage périphérique que le classifieur verra et classera `nuanced` serait compté comme manqué.
2. **Grade ≥ 1 compte** : mesure ce que le classifieur aura sous les yeux. Le seuil reste réglable par configuration (`min_relevance`).

Pour le reranker :
1. **Reranker sur tous les candidats (200)** : plus de rappel possible, mais une latence hors de portée sur CPU.
2. **Reranker sur les 50 premiers passages de l'hybride**, la suite gardant l'ordre fusionné (`docs/03-architecture.md` §3.5).

## Décision
- **Qrels** : option 2, tirés des étiquettes *gold* du fichier du split. `paroles eval retrieval --split test` refuse un split dont le verrou est rompu.
- **Pertinence** : un passage est pertinent à partir du grade 1 (périphérique). Validé par le mainteneur le 7 décembre 2026.
- **Conventions de mesure** :
  - un passage non jugé compte comme non pertinent ; chaque résultat rapporte **judged@10**, la part de passages jugés dans les 10 premiers, pour voir les trous du *pool* (un reranker peut faire monter des passages jamais annotés : on étend alors le *pool* avec `build-pool --reranker`) ;
  - nDCG avec le grade comme gain et `log2(rang + 1)` comme remise, comme trec_eval ; le classement idéal part de tous les passages jugés de l'hypothèse ;
  - les métriques de qualité sont moyennées sur les hypothèses qui ont au moins un passage pertinent ; les autres sont comptées à part ; la latence couvre toutes les hypothèses ;
  - intervalles à 95 % par bootstrap percentile sur les hypothèses (1 000 tirages, graine 42), latences comprises ;
  - la latence d'une hypothèse couvre toute la recherche (embedding de la requête, base, reranker) ; la première hypothèse est cherchée une fois avant la mesure, pour ne pas compter le chargement du modèle.
- **Reranker** : option 2, sur les 50 premiers passages de l'hybride, désactivé par défaut (`PAROLES_RERANKER=none`) jusqu'à la décision chiffrée d'ADR-0004. Deux adaptateurs locaux, à révision épinglée, sans nouvelle dépendance (extra `ml`) :
  - bge-reranker-v2-m3 : classifieur de paires, score = sigmoïde du logit ;
  - Qwen3-Reranker-0.6B : modèle de langue, score = probabilité de « yes », gabarit de la fiche du modèle et instruction versionnée (`prompts/qwen3_reranker_instruction_v1.md`).
- **Résultats** : `evals/results/<date>_<révision>_<jeu>-<split>_<config>.json` (configuration, modèles et versions de prompt exacts, empreinte du split, métriques par hypothèse et classements), révision marquée `-dirty` si des fichiers suivis ont changé hors de `evals/results/` (chaque run y réécrit `LEADERBOARD.md`) ; `LEADERBOARD.md` régénéré à chaque run, avec le verdict du reranker calculé par le code et un tableau à part pour un autre seuil de pertinence.

## Conséquences
- Positives :
  - les chiffres de S08b sortiront d'une commande par configuration, sans code à écrire ;
  - aucun jugement de test ne peut entrer dans une évaluation sur dev ;
  - la décision sur le reranker est calculée, pas lue à l'œil.
- Négatives / dettes :
  - comparer deux embedders demande de reconstruire l'index entre les runs (ADR-0013 : un index, un modèle) ; l'ordre des runs est dans `docs/ops/eval-retrieval.md` ;
  - les qrels sont liés aux identifiants de passage : une nouvelle segmentation les rend caducs (suite connue de S08a) ;
  - le taux de « rien trouvé » correct sur les hypothèses hors corpus (§7.2) n'est pas mesuré : il dépend du classement de la position (S10).
- Première lecture (7 décembre 2026) : 50 passages synthétiques notés sur le CPU de la machine du mainteneur (float32, lots de 16, machine au repos, `tests/ml/test_reranker_latency.py`) : p95 de 4,43 s pour bge-reranker-v2-m3 et de 12,78 s pour Qwen3-Reranker-0.6B (p50 4,41 s et 12,49 s ; 4,40 s et 12,30 s à une seconde mesure). Le seuil de 3 s n'est pas tenu sur le top 50 ; le reranker reste désactivé, des accélérations sont à essayer avant S08b (`docs/05-roadmap.md`, S09). ⚠️ Mesure sur un portable, pas sur le CPU du VPS (S17).
- Suivi :
  - S08b : lancer les six configurations sur dev, puis réviser ADR-0004 avec les chiffres ;
  - réviser le seuil de pertinence si judged@10 ou l'accord sur les grades 1 montrent un problème.
