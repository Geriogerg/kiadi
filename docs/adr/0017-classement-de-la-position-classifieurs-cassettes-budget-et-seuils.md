# 0017. Classement de la position : classifieurs, cassettes, budget et seuils (S10)

- Statut : proposed (en partie remplacé par ADR-0030 : le NLI sert en production, sa licence est à trancher avant la mise en ligne publique)
- Date : 2026-12-07
- Décideur(s) : mainteneur

## Contexte
L'étape S10 (`docs/05-roadmap.md`) livre le classement de la position : un port `StanceClassifier`, un adaptateur Mistral de production, des baselines, un cache, un plafond de dépense et `paroles eval stance`. ADR-0005 a choisi un LLM Mistral en production, avec une baseline NLI. Depuis ADR-0015, l'annotation (S08b) vient après le produit : tout le code se fait maintenant, testé sur des exemples synthétiques ; le F1 mesuré, le seuil d'inversion critique définitif et la révision d'ADR-0005 attendent le split dev.

Plusieurs choix ne pouvaient pas attendre les chiffres :
- quel modèle Mistral épingler, alors que `mistral-small-2506` est retiré ;
- quel modèle NLI prendre comme baseline, alors qu'aucun modèle NLI multilingue à 3 classes n'a de données d'entraînement sous licence permissive ;
- comment tracer les appels payants, alors que Langfuse Cloud refuse son ancienne API d'ingestion depuis le 16 novembre 2026 et que son SDK officiel ajouterait une quinzaine de paquets ;
- comment rejouer des appels d'API en CI sans clé ni réseau (règle d'or de `docs/04-quality.md` §4.4) ;
- comment compter la dépense du mois et ce qu'un run d'évaluation y ajoute ;
- quels seuils bloquent une régression, avant d'avoir une seule mesure.

Preuves disponibles :
- contrat du port, sortie JSON validée, span localisé dans le passage : `backend/tests/unit/domain/test_stance.py`, `backend/tests/contract/test_stance_contract.py`, `backend/tests/unit/test_mistral_stance.py` ;
- cache, journal des coûts et budget : `backend/tests/unit/test_classify_stance.py`, `backend/tests/integration/test_stance_storage.py` ;
- métriques sur des cas calculés à la main : `backend/tests/unit/domain/test_stance_metrics.py`, `backend/tests/unit/domain/test_eval_stance.py` ;
- scores de la fiche du modèle NLI reproduits en local : `backend/tests/ml/test_nli_reference.py` ;
- lecture de contrôle des deux baselines sur les 30 cas synthétiques de `backend/tests/fixtures/stance/smoke.jsonl` (pas une mesure : 6 hypothèses, des intervalles sans valeur) : classe majoritaire `off_topic`, F1 macro 0,000 ; NLI, F1 macro 0,500, aucune inversion critique, mais aucun `nuanced` et 8 cas forts ou nuancés renvoyés en `off_topic` ;
- ⚠️ aucun résultat sur le jeu v1 : `evals/results/` ne contient que `LEADERBOARD.md` jusqu'à S08b ;
- ⚠️ aucun appel réel à Mistral : pas de clé au 7 décembre 2026.

## Options envisagées
**Modèle de production**
1. **Ministral 8B ou 14B** (`ministral-8b-2512`, `ministral-14b-2512`) : un peu moins cher en sortie, mais plus faible sur la nuance, et les sorties du classement sont courtes : l'écart de prix est négligeable.
2. **Mistral Small 4** (`mistral-small-2603`, disponible, Apache 2.0) : même prix en entrée que Ministral 8B ; raisonnement désactivable (`reasoning_effort: "none"`), donc un classifieur à température 0.
3. **Mistral Large 4** (`mistral-large-4-0`) : plafond de qualité, mais il raisonne toujours (pas de mode sans raisonnement) et coûte environ 4,5 fois plus. ⚠️ La documentation hésite entre disponibilité générale et préversion.

**Baseline NLI**
1. **Pas de NLI** : une baseline de moins, alors qu'ADR-0005 et `docs/07-evaluation.md` §7.3 la demandent.
2. **mDeBERTa-v3 XNLI** (`MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7`, poids MIT, 82 % d'exactitude XNLI en français, `tokenizer.json` fourni, donc sans nouvelle dépendance) : entraîné sur XNLI et ANLI, sous licences non commerciales (CC BY-NC) : utilisable pour l'évaluation, pas en production. Tous les modèles NLI multilingues à 3 classes examinés partagent ce défaut.

**Traces des appels**
1. **Langfuse maintenant** : traces riches, mais l'ancienne API d'ingestion est refusée et le SDK ajouterait une quinzaine de paquets ; S16 prévoit déjà Langfuse pour tous les appels LLM et ASR.
2. **Traces dans la base** : versions dans `stance_judgment`, une table `llm_usage` (une ligne par appel : moteur, modèle, prompt, jetons, tentatives, coût, issue) et un événement structlog par appel ; Langfuse reporté à S16.

**Rejeu en CI**
1. **vcrpy** : une dépendance de plus, et ses cassettes stockent les en-têtes (donc la clé) sauf filtrage explicite.
2. **Cassettes maison** sur un transport httpx : un fichier JSONL, une réponse par requête, la clé de rejeu étant l'empreinte de la méthode, du chemin et du corps canonique ; aucun en-tête stocké.

**Seuils**
1. **Attendre S08b** pour fixer les seuils : rien ne bloque une régression d'ici là.
2. **Fixer maintenant les bornes de la feuille de route** dans `evals/thresholds.yaml` (F1 macro ≥ 0,70, inversion critique ≤ 3 %), avant tout enregistrement, puis les réviser sur dev.

## Décision
- **Production : Mistral Small 4** (`mistral-small-2603`), épinglé dans `PAROLES_STANCE_MODEL` (un alias `-latest` est refusé), avec `reasoning_effort: "none"` envoyé explicitement, température 0, graine fixe et sortie JSON stricte. Point d'accès `api.eu.mistral.ai` par défaut : le seul qui garantit une inférence dans l'UE, au prix de +10 %. Mistral Large 4 sert seulement de plafond dans l'évaluation (`evals/configs/stance/mistral-large.yaml`, `reasoning_effort: low`).
- **Sortie** : une étiquette, des drapeaux, une confiance et une preuve recopiée mot pour mot du passage. Le code retrouve la preuve dans le passage (en tolérant les variantes d'espaces, d'apostrophes et de points de suspension) et stocke ses positions dans le texte original ; une preuve introuvable, une étiquette ou un drapeau inconnu, un JSON invalide donnent un code de rejet fixe, jamais le texte du modèle. Une nouvelle tentative corrective, puis le résultat est une erreur, jamais stockée comme étiquette.
- **Prompt** : `adapters/ml/prompts/stance_v1.md`, exemples écrits à la main avec des personnes fictives (sans split dev, ils ne peuvent pas venir de dev) ; `prompt_version` est l'empreinte de tout ce qui façonne la requête (prompt, schéma JSON, politique de contexte). Un test empêche les exemples de recopier un cas du *smoke eval*.
- **NLI : option 2, évaluation seulement**, révision épinglée `b5113eb38ab63efdd7f280f8c144ea8b13f978ce`, chargée en float32 (la fiche du modèle exclut le FP16), ordre des classes lu dans sa configuration. Jamais déployée, ni comme repli : même règle que X-Stance (ADR-0005). Correspondance des probabilités : hors sujet si `neutral` ≥ 0,5 ; sinon l'étiquette forte si son écart avec l'autre dépasse 0,2, `nuanced` en deçà (seuils provisoires, à régler sur dev).
- **Traces : option 2.** Langfuse passe à S16. `llm_usage` ne stocke ni l'hypothèse ni le passage ; le rôle `paroles_app` peut seulement y lire et insérer (migration `0014`).
- **Cache** : `stance_judgment` par `(passage_id, hypothesis_hash, engine, engine_version, prompt_version)`, l'hypothèse étant normalisée (`domain/hypothesis.py`) ; le premier jugement l'emporte en cas de course. `stance_judgment.passage_id` passe en `ON DELETE CASCADE` (migration `0013`) : sans cela, refaire les passages d'une prise de parole jugée échouerait.
- **Budget** : `PAROLES_LLM_MONTHLY_BUDGET_EUR` (10 € par défaut ; 0 ne classe rien), sur le mois UTC, d'après `llm_usage`. Il est vérifié avant chaque appel ; les appels en cours (au plus 4) peuvent le dépasser de leur propre coût, environ 0,0003 € chacun. Au-delà, les passages restent « non classés ». Un refus du fournisseur (4xx autre que 429 : clé, modèle, quota) arrête tout de suite avec une `ConfigurationError` ; 429, 5xx et erreurs réseau sont retentés, puis donnent une erreur. Chaque appel payé est journalisé, quelle que soit son issue.
- **Évaluation** : `paroles eval stance --config … (--dataset … [--split dev|test] | --cases FICHIER [--cassette F [--record]])`. Un run d'évaluation n'a ni budget, ni journal, ni cache : son coût est rapporté avec son résultat. Un appel d'échauffement précède la mesure de latence, comme pour la recherche (ADR-0016), sauf sur une cassette : la première requête n'y part pas une fois de plus, pour que le rejeu donne les chiffres de l'enregistrement. Métriques et conventions : `docs/07-evaluation.md` §7.2.
- **Rejeu : cassettes maison**, sans nouvelle dépendance. Une requête absente de la cassette est refusée avec « re-record » ; un enregistrement refusé (sans clé) n'efface pas la cassette existante.
- **Seuils : option 2**, posés le 7 décembre 2026 avant tout enregistrement. Sur les 17 cas synthétiques à étiquette forte, une inversion vaut 5,9 % : la borne de 3 % y veut dire **aucune inversion**.
- **Enregistrement reporté** (décision du mainteneur, 7 décembre 2026) : sans clé Mistral, la cassette du *smoke eval* et le test de CI qui la rejoue contre `evals/thresholds.yaml` ne sont pas commités ; ils sont une suite de S10.

## Conséquences
- Positives :
  - Tout le classement est testable sans réseau ni clé : un faux scripté en CI, les cassettes ensuite.
  - Chaque étiquette est traçable jusqu'au modèle, au prompt et au passage ; chaque euro dépensé est dans la base.
  - Une erreur du modèle ne devient jamais une étiquette ; une preuve qui n'est pas dans le passage est rejetée.
  - Aucune nouvelle dépendance (httpx, tenacity, pydantic et transformers étaient déjà là).
- Négatives / dettes :
  - Pas de traces Langfuse avant S16 : l'analyse d'un appel se fait avec `llm_usage` et les journaux.
  - La baseline NLI ne peut pas servir de repli en production (licence des données d'entraînement).
  - ⚠️ Prix en euros : la grille de Mistral est publiée en dollars ; les configurations prennent le prix catalogue majoré de 10 % (point d'accès UE), un dollar compté pour un euro, ce qui surestime un peu la dépense. Small 4 : 0,17 € et 0,66 € par million de jetons en entrée et en sortie ; Large 4 : 0,77 € et 2,31 €. À vérifier sur la facture du premier mois.
  - ⚠️ Avant le premier appel réel, désactiver l'usage des données pour l'entraînement dans la console Mistral (Admin › Privacy) : la documentation ne dit pas clairement si le trafic d'API payant y sert par défaut.
  - Tant que la cassette n'est pas enregistrée, rien en CI ne bloque une régression du classement.
  - Le seuil d'inversion lu sur la valeur ponctuelle est fragile sur peu de cas : 0 inversion sur 100 cas forts reste compatible avec un taux réel proche de 3 %.
- Suivi (conditions pour réviser cette décision) :
  - Clé disponible : enregistrer la cassette avec la configuration de production et ajouter le test de CI (`docs/ops/eval-stance.md` §4).
  - S08b : mesurer les cinq configurations sur dev ; régler l'étiquette de la classe majoritaire, les seuils NLI et le plancher de confiance sur dev ; décider si la borne d'inversion porte sur la valeur ou sur la borne haute de son intervalle ; réviser ADR-0005 avec les chiffres et l'analyse des 10 pires erreurs ; remplacer les exemples du prompt par des cas de dev, alors exclus de la mesure.
  - Tout changement de modèle, de prompt ou de seuil en production : un résultat sur `test` et une révision d'ADR-0005.
  - Mistral retire ou change le modèle épinglé : réévaluer avant de changer l'épinglage.
