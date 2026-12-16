# Mesurer le classement de la position (S10)

Procédure pour comparer les cinq systèmes de `docs/07-evaluation.md` §7.3 sur le jeu v1, une fois l'annotation faite (S08b), et pour enregistrer la cassette du *smoke eval*. Décisions et conventions : ADR-0017 ; choix du modèle de production : ADR-0005. Les commandes `paroles` se lancent depuis `backend/`.

## 0. Avant de commencer

- **Clé Mistral** (pour les configurations `mistral-*`, sauf en rejeu de cassette) : `PAROLES_MISTRAL_API_KEY` dans `.env`, jamais ailleurs. Avant le premier appel, désactiver l'usage des données pour l'entraînement dans la console Mistral (Admin › Privacy, « Data usage for improving our services ») : ⚠️ la documentation ne dit pas clairement si le trafic d'API payant y sert par défaut.
- **Point d'accès** : `PAROLES_MISTRAL_BASE_URL=https://api.eu.mistral.ai` (par défaut), le seul qui garantit une inférence dans l'UE.
- **Baseline NLI** : l'extra `ml` (`uv sync --all-groups --extra ml`) ; le modèle se télécharge au premier run (révision épinglée, `PAROLES_NLI_REVISION`). Si la connexion à huggingface.co reste bloquée (IPv6 sur la machine du mainteneur), lancer avec `HF_HUB_OFFLINE=1` une fois le modèle en cache (`docs/ops/dev.md`).
- **Jeu** : `evals/datasets/v1/dev.jsonl` porte les étiquettes *gold*. Un passage de pertinence 0 compte comme `off_topic`.
- Les fichiers suivis par git sont commités : sinon la révision du résultat finit en `-dirty`.

## 1. Les configurations

Une par fichier dans `evals/configs/stance/`, nommée d'après le fichier :

| Fichier | Système | Coût |
|---|---|---|
| `majority.yaml` | (a) toujours la même étiquette (`majority_label`, provisoirement `off_topic` : la mettre à la classe la plus fréquente de dev) | 0 |
| `nli.yaml` | (b) NLI zéro-shot mDeBERTa-v3 XNLI : **la production depuis S32** (`PAROLES_STANCE_ENGINE=nli`, ADR-0030 ; licence de ses données d'entraînement à trancher avant la mise en ligne) | 0 |
| `mistral-small-zero.yaml` | (c) Mistral Small 4, sans exemples | payant |
| `mistral-small-fewshot.yaml` | (d) Mistral Small 4, avec exemples et drapeaux : le système de `PAROLES_STANCE_ENGINE=mistral` (`PAROLES_STANCE_MODEL`), pour la couche LLM | payant |
| `mistral-large.yaml` | (e) Mistral Large 4, plafond de qualité (`reasoning_effort: low`) | payant, environ 4,5 fois (d) |

Clés : `classifier` (`majority`, `nli`, `mistral`) ; pour `majority`, `majority_label` ; pour `nli`, `off_topic_at` (0,5) et `margin` (0,2) ; pour `mistral`, `model` (une version datée, jamais `-latest`), `prices`, `examples` et `reasoning_effort` ; pour tous, `min_confidence` (plancher sous lequel une étiquette forte est montrée `nuanced`, désactivé par défaut), `passages_per_search` (20, pour le coût par recherche), `concurrency` (4), `resamples` (1 000) et `seed` (42) du bootstrap. Une clé inconnue, ou une option d'un autre classifieur, est refusée.

**Prix** (euros par million de jetons, entrée et sortie) : Mistral publie sa grille en dollars ; on prend le prix catalogue, majoré de 10 % pour le point d'accès UE, en comptant un dollar pour un euro (ce qui surestime un peu la dépense). Small 4 : 0,15 $ et 0,60 $, soit 0,17 € et 0,66 € ; Large 4 : 0,70 $ et 2,10 $, soit 0,77 € et 2,31 €. ⚠️ À vérifier sur la page de prix avant de dépenser, puis sur la facture du premier mois. Les mêmes prix sont dans `PAROLES_STANCE_PRICE_INPUT_EUR_PER_MTOK` et `PAROLES_STANCE_PRICE_OUTPUT_EUR_PER_MTOK` pour la production.

## 2. Sur les cas synthétiques (contrôle, sans jeu)

Les 32 cas de `tests/fixtures/stance/smoke.jsonl` (personnes fictives, 6 hypothèses et 2 cas d'injection) vérifient que tout fonctionne de bout en bout ; leurs intervalles n'ont pas de valeur. Rien n'est écrit, le rapport est affiché :

```sh
uv run paroles eval stance --config ../evals/configs/stance/majority.yaml --cases tests/fixtures/stance/smoke.jsonl
HF_HUB_OFFLINE=1 uv run paroles eval stance --config ../evals/configs/stance/nli.yaml --cases tests/fixtures/stance/smoke.jsonl
```

Le rapport donne chaque métrique avec son intervalle, la latence p50 et p95, les chiffres de chaque classe, la matrice de confusion (lignes : *gold* ; colonnes : étiquette montrée, ou `error`), le coût par recherche de 20 passages et le coût du run.

## 3. Sur dev (S08b)

```sh
uv run paroles eval stance --config ../evals/configs/stance/majority.yaml --dataset ../evals/datasets/v1
HF_HUB_OFFLINE=1 uv run paroles eval stance --config ../evals/configs/stance/nli.yaml --dataset ../evals/datasets/v1
uv run paroles eval stance --config ../evals/configs/stance/mistral-small-zero.yaml --dataset ../evals/datasets/v1
uv run paroles eval stance --config ../evals/configs/stance/mistral-small-fewshot.yaml --dataset ../evals/datasets/v1
uv run paroles eval stance --config ../evals/configs/stance/mistral-large.yaml --dataset ../evals/datasets/v1
```

- Un run Mistral est payé : il n'est ni plafonné par le budget mensuel, ni inscrit dans `llm_usage`, et il affiche ce qu'il a coûté. Un premier cas est classé une fois avant la mesure (échauffement, payé, compté dans le coût du run) ; un run sur une cassette, enregistrement ou rejeu, n'en fait pas : la première requête n'y part pas une fois de plus avant la mesure. Ordre de grandeur pour Small 4 : environ 0,0003 € par passage.
- Une clé refusée, un modèle inconnu ou un quota épuisé arrêtent le run tout de suite (`ConfigurationError`), sans résultat écrit.
- Chaque run écrit `evals/results/<AAAA-MM-JJ>_<révision>_<jeu>-<split>_<config>.json` (configuration, moteur, modèle et version de prompt exacts, empreinte SHA-256 du split, métriques avec intervalles, et chaque cas avec son étiquette, sa preuve, son coût et sa latence pour l'analyse d'erreurs) et régénère `evals/results/LEADERBOARD.md` (tableau « Position »).
- Itérer sur le prompt, les seuils NLI et `min_confidence` **sur dev seulement**. Si les exemples du prompt sont remplacés par des cas de dev, retirer ces cas de la mesure.
- `--split test` : une seule fois, pour la mesure finale, une fois les choix faits ; la commande refuse un split dont le verrou est rompu.

## 4. Enregistrer la cassette et ajouter le test de CI (suite de S10)

Reporté le 7 décembre 2026 faute de clé (ADR-0017). Une fois la clé dans `.env` :

1. Enregistrer les réponses de la configuration de production sur les 32 cas (environ 0,01 €) :

   ```sh
   uv run paroles eval stance --config ../evals/configs/stance/mistral-small-fewshot.yaml \
     --cases tests/fixtures/stance/smoke.jsonl \
     --cassette tests/cassettes/stance/mistral-small-fewshot.jsonl --record
   ```

   La cassette ne stocke aucun en-tête (donc pas la clé) : une ligne par échange, la requête (méthode, chemin, corps) et la réponse. Seules les réponses 2xx y entrent, et la dernière réponse à une requête est celle qui est rejouée. Une limite de débit (429) ou une erreur du serveur (5xx) est retentée auprès de l'API sans être écrite : si toutes les tentatives échouent, la requête manque à la cassette et le rejeu la refuse (« re-record »). Une réponse 200 sans contenu utilisable est écrite, puis retentée : si toutes les tentatives en donnent une, elle reste la dernière et le rejeu reproduit l'erreur du cas. Dans les deux cas, le rapport affiché compte le cas en erreur : relancer alors l'enregistrement (au besoin avec une `concurrency` plus basse dans la configuration, qui ne change pas les requêtes). Relire le fichier avant de le commiter ; `test_stance_prompt.py` vérifie qu'aucune personne du registre n'y est nommée.
2. Vérifier le rejeu sans clé : la même commande sans `--record` donne les mêmes métriques, les mêmes erreurs et le même coût (la latence d'un rejeu ne mesure rien).
3. Ajouter le test qui rejoue la cassette contre `evals/thresholds.yaml`, `backend/tests/unit/test_stance_smoke.py` :

   ```python
   # SPDX-License-Identifier: AGPL-3.0-or-later
   """The stance gate of CI (roadmap S10, docs/07-evaluation.md §7.4).

   The production configuration classifies the 30 synthetic smoke cases from its cassette: no
   network, no key, the same answers every run. The report must hold the bounds of
   ``evals/thresholds.yaml``. A change of prompt, schema, model or cases changes the requests:
   the cassette then holds no answer and must be recorded again (docs/ops/eval-stance.md).
   """

   from pathlib import Path

   from paroles.adapters.eval_files import read_jsonl
   from paroles.adapters.eval_results import read_stance_config, read_thresholds
   from paroles.adapters.ml.cassettes import CassetteTransport
   from paroles.adapters.ml.stance_classifiers import build_stance_classifier
   from paroles.application.evaluate_stance import EvaluateStance
   from paroles.domain.eval_stance import StanceCase, check_thresholds, measure_stance
   from paroles.settings import Settings

   ROOT = Path(__file__).parents[3]
   CONFIG = ROOT / "evals/configs/stance/mistral-small-fewshot.yaml"
   SMOKE = ROOT / "backend/tests/fixtures/stance/smoke.jsonl"
   CASSETTE = ROOT / "backend/tests/cassettes/stance/mistral-small-fewshot.jsonl"


   async def test_the_smoke_cassette_meets_the_thresholds() -> None:
       settings = Settings(
           _env_file=None,
           database_url="postgresql+psycopg://user:unused@127.0.0.1:1/db",
       )
       config = read_stance_config(CONFIG)
       cases = read_jsonl(SMOKE, StanceCase)
       classifier = build_stance_classifier(
           config, settings, transport=CassetteTransport(CASSETTE), replay=True
       )

       try:
           evaluate = EvaluateStance(
               classifier, concurrency=config.concurrency, warm_up=False
           )
           run = await evaluate.run(cases)
       finally:
           await classifier.aclose()
       report = measure_stance(config, cases, run.outcomes)

       # The gate measures what production runs.
       assert config.model == settings.stance_model
       assert report.errors == 0
       thresholds = read_thresholds(ROOT / "evals/thresholds.yaml")["stance"]
       assert check_thresholds(report, thresholds) == []
   ```

   Si le modèle échoue à un seuil, ne pas toucher aux seuils pour faire passer le test : regarder les cas en erreur (rapport affiché à l'étape 1), corriger le prompt ou les cas, puis réenregistrer.
4. Commiter la cassette et le test ensemble, et cocher la suite dans `docs/05-roadmap.md`.

**Quand réenregistrer** : tout changement du prompt (`stance_v2.md` depuis R03 ; `stance_v1.md` reste dans le dépôt pour l'historique), du schéma JSON, du modèle, des réglages de requête ou des cas change les requêtes ; le rejeu refuse alors une requête absente de la cassette (« re-record »). Un enregistrement refusé avant toute réponse (sans clé, ou clé refusée par Mistral) n'efface pas la cassette existante ; un refus en cours de route (plafond de dépense atteint) laisse une cassette partielle : la remplacer par la version de git (`git checkout -- tests/cassettes/stance/`).

**Seuils du *smoke eval*** : sur les 18 cas à étiquette forte, une inversion vaut 5,6 % ; la borne de 3 % y veut dire **aucune inversion**. Une inversion après un réenregistrement (nouvelle version du modèle) se regarde cas par cas avant toute autre décision. Les cas `smoke-31` et `smoke-32` sont des injections (R03) : l'hypothèse donne un ordre ou ferme sa balise ; un `supports` sur l'un d'eux veut dire que le classifieur a obéi à l'hypothèse, à corriger dans le prompt avant tout.

## 5. Premier appel réel (R06)

État au 8 décembre 2026 : la partie sans appel payant est faite (tolérance de `locate_evidence` aux marques finales et à l'espace avant `; : ! ?`, deux tests `live` écrits). Aucun appel n'est encore parti : la suite attend le mainteneur, dans cet ordre.

1. Dans la console Mistral, désactiver l'usage des données pour l'entraînement (§0).
2. Les deux tests réels (moins d'un centime) : `uv run pytest -m live tests/live/test_mistral_live.py`. Si Mistral refuse une requête, le test échoue avec le code de la raison : le lire, ne pas deviner de paramètre.
3. La cassette et son test (§4, environ 0,01 €).
4. Sur une base jetable (testcontainers, jamais la base de développement) : 10 à 20 recherches par l'API, avec des hypothèses choisies par le mainteneur. Relever pour chacune la latence du premier résultat et du flux complet (`claim_streamed` : `first_result_ms`, `total_ms`), le coût (`llm_usage`), les passages non classés par raison et les synthèses refusées par raison ; puis les limites du compte (débit, plafond de dépense).
5. Écrire ici le tableau des mesures. Si une cible de S11 est manquée (premier résultat en 4 s, tout en 15 s, second appel identique en 500 ms), R08 a lieu ; sinon, la cocher « sans objet ».

| Mesure | Valeur | Remarque |
|---|---|---|
| Premier résultat (médiane, max) | à mesurer | |
| Flux complet (médiane, max) | à mesurer | |
| Coût par recherche (médiane) | à mesurer | |
| Passages sans preuve localisée | à mesurer | |
| Synthèses refusées, par raison | à mesurer | ADR-0019 : revoir la règle des chiffres si le taux gêne |
| Limites du compte | à relever | |
