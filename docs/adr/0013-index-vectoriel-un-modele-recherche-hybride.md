# 0013. Embeddings : un index, un modèle ; modèles locaux épinglés (extra `ml`) ; échange par fichiers JSONL ; recherche plein texte « la moitié des mots »

- Statut : accepted
- Date : 2026-12-07
- Décideur(s) : mainteneur

## Contexte
L'étape S07 (`docs/05-roadmap.md`) construit la recherche hybride des passages d'une personne : plein texte (`passage.tsv`, configuration `paroles_fr`) et vecteurs (`passage.embedding`, `halfvec(1024)`), fusionnés par RRF. ADR-0004 a choisi Qwen3-Embedding-0.6B, BGE-M3 en alternative, à trancher sur les évaluations de S08-S09. Il prévoyait « une colonne/un index par modèle » en cas de changement d'embedder. Contraintes :

- **Traçabilité** (principe 3) : chaque vecteur nomme son modèle et ses poids exacts.
- **Jamais deux modèles dans un même index** (critère d'acceptation de S07) : des vecteurs de deux modèles ne sont pas comparables, et une recherche qui les mélangerait rendrait des voisins sans aucun sens.
- **Visibilité** (principe 4) : la recherche ne montre que du contenu public ; le texte masqué ne doit pas quitter la base.
- **Exploitation** par une seule personne : un VPS sans GPU dans l'UE (S17), un Mac M5 pour le développement, éventuellement un GPU loué à l'heure pour vectoriser un gros volume.
- **CI** : pas de vrai modèle en CI (`tests never call real external APIs`, marqueur `ml`), mypy `--strict`.

Preuves (tests et mesures de S07, sur la machine du mainteneur, le 2026-12-07) :
- `backend/tests/ml/test_embedder_reference.py` : les deux adaptateurs redonnent les scores de l'exemple de leur fiche de modèle, à 0,01 près (mêmes poids, même pooling, même format d'instruction).
- `backend/tests/ml/test_embedder_latency.py` : vectoriser une requête sur CPU prend en médiane **81 ms** (Qwen3) et **37 ms** (BGE-M3), pour 400 ms exigées. ⚠️ Mesuré sur le CPU du Mac (4 fils torch), bien plus rapide qu'un cœur de VPS : la mesure sur le VPS est à faire en S17.
- `backend/tests/integration/test_search.py::test_vector_search_keeps_scanning_the_index_until_it_has_enough_passages_of_the_person` : avec 420 passages dont 20 d'une même personne, l'index HNSW seul renvoie 3 de ses 20 passages (le filtre par personne s'applique après les 40 candidats de `hnsw.ef_search`) ; avec `hnsw.iterative_scan = relaxed_order`, les 20, dans l'ordre exact.
- `backend/tests/integration/test_search_quality.py` (marqueurs `ml` et `integration`) : corpus synthétique de `backend/tests/fixtures/search/` (deux personnes fictives, 200 passages, 18 hypothèses dont 6 paraphrases sans aucun mot plein commun avec leur passage). La recherche vectorielle seule met le bon passage au 1ᵉʳ rang pour 17 hypothèses sur 18 (au 5ᵉ pour la dernière, avec Qwen3). Avec un plein texte qui retient les passages ayant **n'importe quel** mot de l'hypothèse, la fusion faisait tomber 4 paraphrases aux rangs 8 à 53 ; avec la règle de la moitié des mots, toutes reviennent dans les 5 premiers (rang 1, et 5 pour une avec Qwen3).
- `scripts/explain_search.py`, sur la base de développement (4 479 passages, vecteurs Qwen3), 3 personnes et 5 hypothèses : plein texte en 2,4 ms de médiane (7,0 ms au plus), vecteurs en 3,6 ms (10,6 ms au plus) ; une recherche complète, vectorisation de la requête comprise, en 101 ms de médiane. À cette taille, le planificateur préfère un parcours exact à l'index HNSW.
- `scripts/search_scale_check.py`, sur 300 020 passages synthétiques (vecteurs aléatoires, le pire cas pour HNSW), dans un conteneur jetable :

| Personne | Passages | Plein texte (médiane / max) | Vecteurs (médiane / max) | Plan vectoriel | Lignes rendues |
|---|---|---|---|---|---|
| la plus présente | 12 416 | 25,5 / 39,9 ms | 47,6 / 58,8 ms | HNSW, parcours itératif (12 plans sur 12) | 100 |
| médiane | 369 | 1,2 / 7,6 ms | 0,7 / 0,7 ms | exact (index de la personne) | 100 |
| la plus rare | 20 | 0,1 / 6,2 ms | 0,1 / 0,1 ms | exact | 20 |

  L'index HNSW y fait 781 Mo et se construit en 75 s.

## Options envisagées

### A. Où vivent les vecteurs de plusieurs modèles
1. **Une colonne ou une table par modèle** (piste d'ADR-0004) — permet de construire le nouvel index pendant que l'ancien sert encore. Mais chaque modèle demande une migration, la requête doit choisir sa colonne, et rien n'empêche un vecteur d'un modèle d'atterrir dans la colonne d'un autre.
2. **Une colonne, et `embedding_model` libre** — simple, mais deux modèles peuvent cohabiter : seule une discipline applicative l'empêche.
3. **Une colonne, un modèle imposé par la base** (retenue) — une table à une ligne `embedding_index(model_id)` et une clé étrangère `passage.embedding_model → embedding_index.model_id`. PostgreSQL refuse un vecteur d'un autre modèle, et refuse de changer le modèle tant qu'un vecteur l'utilise. Inconvénient : changer de modèle efface tous les vecteurs d'abord ; pendant la reconstruction, la recherche vectorielle ne trouve que les passages déjà refaits.

### B. Comment exécuter les modèles
1. **sentence-transformers** — une ligne par modèle, mais ajoute scipy, scikit-learn et Pillow (métadonnées du paquet) pour deux fonctions de pooling qu'on écrit en dix lignes.
2. **Service d'embedding externe (API)** — rien à installer, mais envoie chaque requête des utilisateurs à un tiers et rend la recherche dépendante du réseau.
3. **torch + transformers en local, dans un extra optionnel `ml`** (retenue) — un seul adaptateur (`TransformersEmbedder`) : pooling sur le dernier token (Qwen3, padding à gauche) ou sur le token CLS (BGE-M3), vecteurs normés, poids en safetensors seulement, chargés au premier usage. La CI n'installe pas l'extra ; mypy ignore les deux bibliothèques (`follow_imports = "skip"`) et donne le même résultat avec ou sans. Sous Linux, torch vient de l'index CPU de PyTorch (pas de roues CUDA sur le VPS).

### C. Comment vectoriser sur une machine avec GPU
1. **Donner accès à la base à la machine GPU** — une seule commande, mais il faut ouvrir la base de production à une machine louée.
2. **Parquet** — compact et typé, mais une dépendance de plus (pyarrow) pour un format d'échange.
3. **JSON Lines** (retenue) — `paroles index export-texts` (passages publics sans vecteur), `paroles index embed-file` (sans base, reprend où il s'est arrêté), `paroles index import-vectors`. Un vecteur s'écrit en float16 little-endian, en base64 (la précision de `halfvec`, environ 2,7 ko par ligne). Lisible, sans dépendance, lu ligne à ligne.

### D. Quels passages trouve le plein texte
1. **Tous les mots** (`plainto_tsquery`, ET) — une hypothèse entière ne trouve presque rien.
2. **N'importe quel mot** (OU, plan approuvé de S07) — les mots courants des débats (« doivent », « faut », « plus ») ramènent des dizaines de passages. La fusion RRF (k = 60) place presque tout passage trouvé par les deux recherches devant un passage trouvé par les seuls vecteurs, même au 1ᵉʳ rang : les paraphrases sont enterrées (preuve ci-dessus).
3. **Au moins la moitié des mots, arrondie au supérieur** (retenue, l'équivalent du `minimum_should_match` d'autres moteurs) — une requête d'un ou deux mots garde n'importe lequel ; au-delà, un passage doit en contenir la moitié. On les compte avec `ts_delete` : la longueur du `tsvector` du passage, moins celle qui reste une fois les mots de la requête retirés.
4. **Changer la fusion** (k plus petit, poids, seuil de score) — touche une formule standard et bien comprise, et dépend de l'échelle des scores ou du corpus.

## Décision
- **A3** : un index, un modèle, imposé par la base (migration 0012). Changer de modèle : `paroles index embed --replace` (ou `import-vectors --replace`), qui efface tous les vecteurs, change le modèle et l'inscrit dans l'audit (`vector_index.model_replaced`). Ceci précise la conséquence d'ADR-0004 : pas de colonne par modèle.
- **B3** : torch et transformers en local, dans l'extra `ml`, à une révision Hugging Face épinglée (hash de commit, jamais une branche). `model_id = "<dépôt>@<commit>"` est stocké avec chaque vecteur. Qwen3 reçoit la consigne de requête versionnée `adapters/ml/prompts/qwen3_embedding_query_v1.md` ; les documents n'en ont pas. BGE-M3 est épinglé sur `refs/pr/130` (`9a0624b…`), les safetensors des poids de BAAI : la branche principale n'a que `pytorch_model.bin`, que transformers convertirait en appelant le Hub.
- **C3** : échange par fichiers JSON Lines (`docs/ops/gpu-batch.md`). Seuls les passages publics reçoivent un vecteur et sont exportés : le texte masqué ne sort jamais de la base.
- **D3** : le plein texte retient les passages contenant au moins la moitié des mots de l'hypothèse (les mots vides français sont retirés de la requête avant), classés par `ts_rank_cd`. Le vectoriel utilise `hnsw.iterative_scan = relaxed_order` et une CTE matérialisée re-triée (`ORDER BY distance + 0`). La fusion RRF (k = 60) se fait dans l'application.
  *Amendée par [ADR-0022](0022-plein-texte-sans-le-nom-de-la-personne-ni-les-verbes-de-position.md) (R12) : la requête plein texte perd d'abord les noms de la personne et les mots de position.*
- L'import (`paroles import`) ne vectorise pas : `paroles index embed`, lancé à la main, rattrape les passages sans vecteur.

## Conséquences
- Positives :
  - Le mélange de modèles est impossible, pas seulement évité : la base le refuse (tests `test_a_vector_must_be_of_the_model_of_the_index`, `test_vectors_of_a_model_replaced_meanwhile_are_refused`).
  - Les requêtes ne quittent pas le serveur ; aucune clé d'API pour vectoriser.
  - Un GPU loué n'a jamais accès à la base ; il ne voit que des passages déjà publics.
  - La CI reste légère (ni torch ni modèle) ; les vrais modèles sont testés en local (`uv run pytest -m ml`).
- Négatives / dettes :
  - Changer de modèle rend la recherche vectorielle partielle jusqu'à la fin de la reconstruction (sur le jeu de départ, 13 min 43 s sur le GPU du Mac). L'effacement réécrit toutes les lignes de `passage` dans une transaction qui les verrouille : `--replace` se lance quand rien d'autre n'écrit, suivi d'un `VACUUM ANALYZE`.
  - Un vecteur calculé en float16 sur un GPU CUDA et une requête calculée en float32 sur CPU diffèrent un peu sous le même `model_id` : écart accepté, non mesuré. ⚠️
  - Le plein texte analyse toujours la requête en français (`paroles_fr`), alors que les passages dans une autre langue ont un `tsvector` `simple` : ils ne sont trouvés que par les vecteurs. Limite acceptée pour le MVP.
  - La règle de la moitié des mots retire au plein texte des passages qui n'ont qu'un mot de l'hypothèse : la recherche vectorielle doit les trouver si le sujet est le même.
  - `hnsw.max_scan_tuples` (20 000 par défaut) peut arrêter le parcours avant 100 résultats pour une personne rare dans un très grand index. À 300 000 passages, le planificateur évite ce cas : parcours exact pour les personnes de 20 et 369 passages, HNSW pour celle de 12 416, qui rend bien ses 100 lignes. ⚠️ Les personnes de 1 000 à 5 000 passages n'ont pas été mesurées.
  - Le défaut de `paroles_fr` (`unaccent` s'applique avant le filtre des mots vides, si bien que « à », « été », « même » restent des lexèmes) est contourné côté requête par une liste de mots vides ; les `tsvector` des passages les contiennent toujours.
- Suivi (conditions pour réviser cette décision) :
  - S08-S09 : comparer Qwen3-Embedding-0.6B et BGE-M3 sur `evals/` (rappel@20, nDCG@10). Sur les 6 paraphrases du corpus synthétique, BGE-M3 classe tout au 1ᵉʳ rang, Qwen3 une fois au 5ᵉ : trop peu pour trancher. BGE-M3 est aussi deux fois plus rapide sur CPU.
  - S08 : régler le seuil « la moitié des mots » sur le split `dev` si l'évaluation le justifie (jamais sur `test`).
  - S17 : mesurer la vectorisation des requêtes sur le VPS ; si elle dépasse 400 ms, envisager une instruction plus courte ou un modèle ONNX/int8 (nouvel ADR).
  - Si une reconstruction partielle devient gênante (gros volume, site public), revenir à A1 : construire le nouvel index à côté, puis basculer.
