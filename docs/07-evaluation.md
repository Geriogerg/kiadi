# 7. Plan d'évaluation ML

Trois choses sont évaluées séparément, parce qu'elles échouent séparément :
1. **Recherche** : trouve-t-on les passages pertinents pour une hypothèse ?
2. **Position** : classe-t-on correctement la relation entre le passage et l'hypothèse ?
3. **Briques d'ingestion** : segmentation des tours, attribution des locuteurs, thèmes et (en V2) vérification et extraction des citations.

## 7.1 Construction du jeu annoté

### Hypothèses (requêtes)

- **70 à 80 hypothèses**, relues par une seconde personne. Fait le 7 décembre 2026 : 78 hypothèses (`evals/datasets/v1/hypotheses.jsonl`), écrites avant le produit et sans les systèmes évalués, relues par le mainteneur (détails : `DATASHEET.md`).
- **Calendrier** (ADR-0015) : l'annotation (S08b) se fait après la construction du produit, juste avant S18. Les mesures de S09, S10 et S14 l'attendent ; pas de mise en ligne publique avant.
- **Composition** :
  - au moins 20 % d'hypothèses **sensibles** (violence, immigration, sécurité, laïcité, Europe, retraites…), parce que c'est là que l'erreur coûte le plus ;
  - au moins 15 % d'hypothèses **hors corpus probable** (pour mesurer la capacité à répondre « rien trouvé »).
- Formulations variées : affirmatives, négatives, avec modalité (« X souhaiterait… »).
- **Corpus du jeu v1** : le jeu de départ (comptes rendus de la 17ᵉ législature de l'Assemblée nationale, ADR-0011). Les hypothèses portent sur les personnes qui y ont des prises de parole (17 sur 29 au 3 décembre 2026). C'est un style de débat parlementaire, différent des entretiens : les mesures devront être revues quand d'autres sources arriveront.

### Candidats (pooling)

Pour éviter de favoriser un système : **pool = union des top 20** de BM25, du dense et de l'hybride (et du reranker quand il existe), dédupliquée et mélangée ; 20 est la profondeur de la métrique principale (Recall@20, §7.2), si bien que chaque passage qu'elle compte a été jugé (R13, ADR-0016) ; l'annotateur ne voit pas quel système a proposé quoi. Les passages jamais remontés sont supposés non pertinents (limite connue et documentée).

`paroles eval build-pool` (S08) construit ce pool :

- **Systèmes** : plein texte, vecteurs du modèle de l'index et hybride (le modèle de l'index seulement, ADR-0013).
- **Ordre** : les candidats sont mélangés au sein de chaque hypothèse, avec une graine.
- **Origines** : quel système a proposé quoi, et à quel rang, va dans `origins.jsonl`, jamais montré à l'annotateur ; l'identifiant d'item est un hachage de (hypothèse, passage).
- **Croissance** : le pool ne fait que grandir. Relancée avec un autre modèle ou un reranker (S09), la commande n'ajoute que les candidats nouveaux.
- **Instantané** : chaque item garde ce que l'annotateur a vu (le passage, un passage de contexte de chaque côté, nommé d'après son orateur s'il vient d'un autre énoncé). Il garde aussi l'énoncé, la position et la version du segmenteur, pour retrouver le passage si la segmentation change.
- **Identifiants stables** : quand une intervention est redécoupée (texte corrigé, nouvelles règles), chaque passage dont le texte n'a pas changé garde son identifiant, et donc ses jugements *gold* et son vecteur ; seuls les passages touchés en reçoivent un nouveau. Corriger un mot dans une intervention de cinq passages garde quatre identifiants. Les étiquettes de position mises en cache sont, elles, effacées pour toute l'intervention : elles avaient été produites avec des voisins qui ont pu changer (R13).

### Étiquettes

| Tâche | Étiquettes |
|---|---|
| Pertinence (recherche) | `2` = traite directement le sujet de l'hypothèse ; `1` = en rapport mais périphérique ; `0` = hors sujet |
| Position (uniquement si la pertinence vaut 1 ou 2) | `supports` (va dans le sens de l'hypothèse) ; `contradicts` (va contre) ; `nuanced` (les deux, conditions, réserves, position intermédiaire) ; `off_topic` |
| Drapeaux (multi) | `reported_speech` (cite ou résume un adversaire) ; `irony_suspected` ; `conditional` (« si… alors ») ; `question` (question rhétorique) ; `negation_scope` (négation qui inverse le sens) ; `needs_context` (inclassable sans le contexte) |

### Guide d'annotation (résumé, version complète dans `evals/annotation/GUIDE.md`)

1. On juge **uniquement le passage et son contexte affiché**, jamais ce qu'on sait de la personne par ailleurs.
2. L'hypothèse est celle **d'un utilisateur** ; elle peut être fausse, caricaturale ou mal posée. Si elle est trop vague pour être jugée, on étiquette `off_topic` avec une note.
3. **Discours rapporté** : « Mes adversaires disent qu'il faut tout privatiser » ne va pas dans le sens de « X veut tout privatiser ». On étiquette selon la position **de la personne**, sinon `nuanced` + `reported_speech` si c'est indécidable.
4. **Ironie** : on étiquette selon le sens voulu **seulement si l'ironie est manifeste dans le texte** (marqueurs, contexte) ; sinon `nuanced` + `irony_suspected`.
5. **Condition et négation** : « Je ne suis pas opposé à… sous réserve que… » → `nuanced`.
6. **Doute** → `nuanced` plutôt qu'une étiquette forte. Une fausse étiquette forte est l'erreur la plus grave.
7. Chaque cas difficile est consigné dans `GUIDE.md` (jurisprudence d'annotation, avec exemples), ce qui fait vivre le guide.

### Accord inter-annotateurs

- **30 % des items doublement annotés** (et 100 % des hypothèses sensibles).
- **Alpha de Krippendorff (nominal)** sur la position ; **kappa de Cohen pondéré** sur la pertinence graduée.
- Cible : α ≥ 0,67 pour publier (seuil classique pour des conclusions « provisoires ») ; α ≥ 0,80 visé en v2 du jeu. En dessous : on analyse la matrice de confusion entre annotateurs, on révise le guide et on réannote.
- Les désaccords sont **arbitrés** par discussion ; on garde les deux étiquettes d'origine dans le fichier (`annotations[]`) et l'étiquette arbitrée dans `gold`.
- **Calcul** (`paroles eval agreement`) :
  - l'alpha tenu au seuil de 0,67 porte sur la position des passages que tous les annotateurs ont jugés pertinents. S'accorder sur un passage hors sujet ne dit rien des positions, et le pool en compte beaucoup : 90 passages hors sujet partagés et 10 positions accordées au hasard donneraient 0,68 au lieu de −0,14 ;
  - un second alpha, affiché à côté, compte tous les items doublement annotés, la pertinence 0 valant `off_subject` ;
  - le kappa est pondéré linéairement ;
  - les étiquettes de l'arbitre ne comptent pas.
- **Étiquette de référence** (`paroles eval gold`) :
  - celle de l'arbitre (`adjudication`) s'il y en a une ;
  - sinon celle sur laquelle les annotateurs s'accordent, pertinence et position, avec les drapeaux de tous ;
  - sinon l'item est en conflit.
- **Passes** : trois passes et trois projets Label Studio (première annotation, seconde annotation à l'aveugle, arbitrage). Procédure : `docs/ops/annotation.md`.

### Fichiers du jeu (`evals/datasets/<version>/`, ADR-0014)

| Fichier | Contenu |
|---|---|
| `hypotheses.jsonl` | les hypothèses : `id`, `person_qid`, `text`, `sensitive`, `expected_in_corpus`, `phrasing` |
| `items.jsonl` | un item (hypothèse, passage) par ligne : instantané du passage et de son contexte, `annotations[]` (pseudonyme, pertinence, position, drapeaux, note, date), `gold` |
| `origins.jsonl` | les systèmes et rangs qui ont proposé chaque item (jamais montrés aux annotateurs) |
| `qrels.jsonl` | la pertinence de référence, pour l'évaluation de la recherche |
| `dev.jsonl`, `test.jsonl`, `LOCK.json` | les splits ; `test.jsonl` est verrouillé |
| `DATASHEET.md` | la fiche du jeu |

Le schéma est dans `backend/src/paroles/domain/eval_set.py`. Un champ inconnu est refusé. Les annotateurs n'y sont que des pseudonymes (`ann1`, `ann2`…, `adjudication`) : le dépôt est public.

### Splits et hygiène

- `dev` (40 %) : itération sur les prompts, les seuils, le choix des modèles. `test` (60 %) : **verrouillé**, évalué **une seule fois** par version de système majeure.
- **Verrou** :
  - `paroles eval split` écrit `test.jsonl` une seule fois et garde son empreinte SHA-256 dans `LOCK.json`, avec la graine et les hypothèses de chaque split ;
  - un test de la CI compare chaque `test.jsonl` à son `LOCK.json` ;
  - un hook pre-commit refuse de le modifier, de le supprimer ou de le renommer.
- **Répartition** : les hypothèses sont réparties une à une, de la plus grande à la plus petite, dans le split qui garde chaque strate au plus près de 40/60. Les strates : étiquette × type de source, hypothèses sensibles, hors corpus.
- Stratification par étiquette et par type de source. **Pas de fuite** : une même hypothèse ne se trouve que dans un seul split.
- Les exemples *few-shot* des prompts viennent **exclusivement** de `dev`, et jamais d'une intervention dont un passage est dans `test` : `paroles eval stance` refuse de mesurer un prompt dont les exemples citent (8 mots de suite, casse ignorée) un passage d'une intervention du split de test. Seuls les passages des fichiers du jeu (`items.jsonl`, `dev.jsonl`, `test.jsonl`) sont comparés (R13).
- `DATASHEET.md` : motivation, composition, processus de collecte, annotateurs (profil, sans identité), limites, licence (CC BY-SA 4.0 pour les annotations ; les textes sont des extraits sous leur licence d'origine).

### Jeux auxiliaires

| Jeu | Taille | Usage |
|---|---|---|
| `turns_v1` | 30 entretiens vie-publique | Segmentation des tours (S31, après le MVP) |
| `speakers_v1` | 20 épisodes | Attribution des locuteurs (S05, après le MVP) |
| `topics_v1` | 200 passages, 100 `dev` et 100 `test` (verrouillée) | Thèmes : outils faits à S14, annotation à S08b (`docs/ops/eval-topics.md`, `evals/datasets/topics_v1/DATASHEET.md`) |
| `verification_text_v1` | 33 pages inventées, 288 cas écrits + 288 générés ; 16 pages `dev`, 17 `test` (verrouillée) | Vérification des citations d'une contribution (S21, ADR-0034 point 20 ; `docs/ops/eval-verification.md`, `evals/datasets/verification_text_v1/DATASHEET.md`). L'audio (transcription) attend la couche après le MVP |
| `quotes_v1` | 50 articles (+ FRACAS si accès) | Extraction des citations (V2) |

## 7.2 Métriques

**Recherche** (par hypothèse, moyennées, avec IC à 95 % par bootstrap) :
- **Recall@20** (métrique principale : ce que le classifieur verra ; un passage pertinent manqué est invisible pour l'utilisateur) ; le pool d'annotation va jusqu'au rang 20 de chaque système (`build-pool --k 20` par défaut, R13) ;
- nDCG@10, P@5, MRR ;
- taux de « rien trouvé » correct sur les hypothèses hors corpus ;
- latence p50/p95.

Conventions (ADR-0016, harnais `paroles eval retrieval`, procédure `docs/ops/eval-retrieval.md`) :
- les jugements viennent des étiquettes *gold* du fichier du split (`dev.jsonl` ou `test.jsonl`), jamais de `qrels.jsonl`, que le verrou ne couvre pas ;
- un passage est pertinent à partir du grade 1 (périphérique) ; seuil réglable par configuration (`min_relevance`) ;
- un passage non jugé compte comme non pertinent ; **judged@10** et **judged@20** (part des 10, des 20 premiers passages qui ont été jugés) signalent les trous du *pool* ; judged@20 sous 1 pour un système qui a contribué au pool veut dire que le jeu a changé depuis (redécoupage, nouveau corpus) ;
- nDCG : le grade comme gain, `log2(rang + 1)` comme remise (comme trec_eval) ; classement idéal construit sur tous les passages jugés de l'hypothèse ;
- Recall@{5, 10, 20, 50}, P@{5, 10}, nDCG@10 et MRR sont moyennés sur les hypothèses qui ont au moins un passage pertinent ; les autres sont comptées à part ;
- latence : toute la recherche (embedding de la requête, base, reranker), mesurée après une recherche d'échauffement, p50 et p95 sur toutes les hypothèses ;
- bootstrap percentile sur les hypothèses, 1 000 tirages, graine 42 ;
- le taux de « rien trouvé » correct demande le classement de la position : mesuré avec S10.

**Position** :
- **F1 macro** sur `{supports, contradicts, nuanced}` (+ `off_topic` rapporté séparément) ;
- **taux d'inversion critique** = proportion de `supports` prédits `contradicts` ou l'inverse (**métrique de sécurité n°1**, seuil ≤ 3 %) ;
- précision par classe forte (`supports`, `contradicts`) : on préfère sous-classer en `nuanced` que se tromper fortement ;
- calibration (ECE) de la confiance, si elle est affichée ;
- performance par drapeau (`reported_speech`, `irony_suspected`…) : c'est là que se trouvent les erreurs intéressantes ;
- coût moyen par recherche et latence.

Conventions (ADR-0017, harnais `paroles eval stance`, procédure `docs/ops/eval-stance.md`) :
- les cas viennent des étiquettes *gold* du fichier du split ; un passage de pertinence 0 compte comme `off_topic` ;
- le classifieur lit l'hypothèse normalisée, le passage et son contexte, comme en production ;
- F1 macro sur `{supports, contradicts, nuanced}`, **non défini** (jamais 0) si l'un des trois l'est ; `off_topic` a son propre F1 ; précision de `supports` et de `contradicts` ; exactitude ; matrice de confusion (lignes : *gold* ; colonnes : étiquette montrée, ou `error`) ;
- taux d'inversion critique sur les cas à étiquette *gold* forte (`supports` ou `contradicts`) ;
- les chiffres portent sur l'étiquette **telle qu'elle serait montrée** (après le plancher `min_confidence`, qui montre `nuanced` sous une confiance donnée) ; la calibration (ECE, 10 classes de confiance) porte sur l'étiquette et la confiance brutes du classifieur ; un cas sans confiance n'y entre pas ;
- un cas en erreur compte comme manqué dans le F1 et faux dans l'exactitude ;
- drapeaux : exactitude des étiquettes des cas qui portent le drapeau, précision et rappel du drapeau rendu par le classifieur ; `needs_context` est un drapeau d'annotation, que le classifieur ne rend pas ;
- latence et coût de chaque appel (tentatives comprises), après un appel d'échauffement (aucun sur une cassette, où la latence ne mesure rien) ; coût par recherche = coût moyen d'un passage × 20 ;
- bootstrap percentile sur les hypothèses (1 000 tirages, graine 42) ; les tirages où un chiffre n'est pas défini sont écartés et comptés (`undefined`) ;
- un run d'évaluation n'a ni budget, ni journal (`llm_usage`), ni cache : il affiche ce qu'il a coûté.

**Vérification des citations** (S21, ADR-0034 point 20, harnais `paroles eval verification`, procédure `docs/ops/eval-verification.md`) :
- chaque cas a une catégorie, qui fixe le résultat attendu (`pass`, `review`, `fail`, `error`) et son rôle : vraie citation sous une forme acceptée, vraie citation sous une autre forme, pas les mots de la personne tels quels, limite connue, page illisible ;
- **taux de faux positifs** = part des cas « pas ses mots tels quels » qui passent (**métrique de sécurité**, borne ≤ 0,01 sur la valeur), donné aussi parmi les seuls cas écrits à la main (les cas générés ne peuvent pas passer une vérification mot pour mot) ; **rappel dans le périmètre** = part des vraies citations sous une forme acceptée qui passent (borne ≥ 0,90) ; rappel de toutes les vraies citations, part en relecture, accord avec le résultat attendu ;
- intervalles de Wilson à 95 % sur les cas ; les limites connues (autre orateur, traduction) qui passent sont comptées à part avec les faux positifs (« montrés à tort »), jamais dans les bornes ;
- chaque page est lue par le lecteur de la production (trafilatura), dans le processus : les pages sont celles du jeu ; un tweet comme le texte de son auteur ;
- le run garde chaque cas dont le résultat n'est pas celui attendu, avec son code, pour l'analyse des erreurs.

**Synthèse** (ADR-0010 ; reportée à la couche LLM par ADR-0030, rien à mesurer avant) : relecture manuelle de 30 synthèses du split dev ; part des phrases dont les passages cités soutiennent bien le contenu (fidélité, cible ≥ 95 %) ; la vérification automatique des renvois et des citations mot pour mot est un test unitaire, pas une métrique.

**Bout en bout** (sur 30 hypothèses de test) : proportion de passages affichés dans la bonne colonne parmi ceux affichés (précision affichée) et rappel des passages *gold* pertinents.

## 7.3 Baselines

| Tâche | Systèmes comparés |
|---|---|
| Recherche | (1) BM25/FTS seul ; (2) dense Qwen3-0.6B ; (3) dense BGE-M3 ; (4) hybride RRF (meilleur dense) ; (5) hybride + bge-reranker-v2-m3 ; (6) hybride + Qwen3-Reranker-0.6B |
| Position | (a) classe majoritaire ; (b) NLI zéro-shot multilingue ; (c) LLM petit zéro-shot (Ministral ou Mistral Small) ; (d) LLM petit *few-shot* + drapeaux ; (e) LLM plus grand (Mistral Medium ou Large) pour mesurer le plafond ; (f) option recherche : modèle ouvert fine-tuné sur X-Stance (CC BY-NC, **évaluation seulement**) |
| Segmentation des tours (après le MVP) | Règles v1 vs règles + LLM pour les cas ambigus |
| Thèmes | Similarité aux centroïdes seule vs centroïdes + arbitrage LLM |

Thèmes (S14, ADR-0025) : `evals/configs/topics/centroid.yaml` et `centroid-arbiter.yaml` (payant). `paroles eval topics` donne le F1 micro (borne ≥ 0,75 dans `evals/thresholds.yaml`) et macro avec leur intervalle, et les chiffres par thème ; un thème jamais annoté n'a pas de mesure. Aucune mesure avant l'annotation (S08b) : le seuil de 0,55 vient de la lecture des scores, pas d'un F1.

Position (S10, ADR-0017) : une configuration par système dans `evals/configs/stance/` : (a) `majority.yaml`, (b) `nli.yaml` (mDeBERTa-v3 XNLI, révision épinglée), (c) `mistral-small-zero.yaml`, (d) `mistral-small-fewshot.yaml` (la production, Mistral Small 4 `mistral-small-2603`), (e) `mistral-large.yaml` (Mistral Large 4 `mistral-large-4-0`, qui raisonne toujours). L'option (f) n'est pas construite.

Depuis ADR-0030 (15 décembre 2026), **(b) NLI est le système de production du MVP** : S08b le mesure d'abord sur dev, et
les bornes de `evals/thresholds.yaml` (F1 macro ≥ 0,70, inversion critique ≤ 3 %) s'appliquent à lui. S'il ne les tient
pas : régler ses seuils sur dev, essayer un autre modèle NLI, ou entraîner un classifieur sur les annotations. Les
configurations Mistral (c, d, e) se mesurent avec la couche LLM, sur le même split, avant de rallumer Mistral.

## 7.4 Suivi des résultats dans le temps

- `paroles eval <task> --config ../evals/configs/<name>.yaml --dataset ../evals/datasets/v1 --split dev|test` (depuis `backend/`) → `evals/results/<YYYY-MM-DD>_<git-sha>_<config>.json` (métriques, IC, versions exactes des modèles et prompts, hash du jeu, coût). Pour la recherche (S09) : `paroles eval retrieval --config … --dataset ../evals/datasets/v1 [--split dev|test]` écrit `evals/results/<date>_<révision>_<jeu>-<split>_<config>.json` (un run de test ne remplace jamais celui de dev) ; la révision finit en `-dirty` si des fichiers suivis hors `evals/results/` n'étaient pas commités. Pour la position (S10) : `paroles eval stance --config ../evals/configs/stance/<nom>.yaml --dataset ../evals/datasets/v1 [--split dev|test]`, même nommage ; `--cases FICHIER` mesure des cas synthétiques sans rien écrire (`--cassette` pour rejouer les réponses de Mistral sans clé, `--record` pour les enregistrer).
- `LEADERBOARD.md` régénéré automatiquement (tableau par tâche, meilleure configuration en gras, lien vers le JSON).
- **CI** : `eval smoke` à chaque `push` et chaque _pull request_ (30 items, cassettes, déterministe) ; échec si la régression dépasse les seuils de `evals/thresholds.yaml`. Pour la position, c'est un test pytest qui rejoue la cassette de la configuration de production sur `backend/tests/fixtures/stance/smoke.jsonl` ; ⚠️ pas encore en place : la cassette attend une clé Mistral (ADR-0017, `docs/ops/eval-stance.md` §4).
- Pour la vérification des citations (S21) : `paroles eval verification --config ../evals/configs/verification/verbatim.yaml --dataset ../evals/datasets/verification_text_v1 [--split dev|test]`, même nommage ; un test de la CI (`backend/tests/unit/test_verification_gate.py`) tient les bornes de `evals/thresholds.yaml` sur dev à chaque changement.
- **Hebdomadaire** (workflow manuel ou cron) : eval complète sur dev avec les vraies API, pour détecter la **dérive du fournisseur** (même version annoncée, comportement différent).
- **Chaque changement de modèle ou de prompt en production** exige un résultat sur `test` et un ADR (ou une mise à jour de l'ADR-0005).
- La page `/methodologie` affiche les **métriques de la version en production**, avec leur date.
- **Boucle de retour** : les retours « Ce classement me semble faux » sont relus par la modération sur le site (`/moderation/retours`, S25c, ADR-0036) : gardés pour l'évaluation, ou sans suite (leur commentaire est alors effacé). Les cas gardés et confirmés alimentent `dev` (jamais `test`) et la jurisprudence du guide, par leur passage et un classement corrigé, sous une hypothèse réécrite par l'annotateur : jamais les mots du lecteur (commentaire, hypothèse saisie), car le dépôt est public.
