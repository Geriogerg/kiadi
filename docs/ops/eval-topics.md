# Attribuer les thèmes et mesurer leur qualité (S14)

Procédure pour donner leurs thèmes aux passages, relire la liste des thèmes, annoter l'échantillon `topics_v1` et mesurer le F1. Décisions : ADR-0025. Les commandes `paroles` se lancent depuis `backend/`.

## 0. Avant de commencer

- **Liste des thèmes** : `data/registry/topics.yaml` (28 thèmes ; identifiant, libellé, définition, 3 à 5 phrases d'exemple inventées, attribuées à personne). `uv run paroles registry validate` la vérifie. Modifier une définition ou un exemple change la version de la liste, donc celle de la méthode : tous les passages sont réexaminés au prochain passage de la commande.
- **Modèle de vecteurs** : l'extra `ml` (`uv sync --all-groups --extra ml`). Le modèle ne calcule que les vecteurs des définitions et des exemples ; les passages sont comparés par leurs vecteurs déjà en base (`paroles index embed`).
- **Base** : `make migrate` (migration 0021).
- **Arbitre Mistral** (facultatif, payant) : `PAROLES_MISTRAL_API_KEY` dans `.env`, mêmes précautions que pour la position (`docs/ops/eval-stance.md` §0). Aucun appel réel n'a été fait à S14 : demander un accord avant le premier.

## 1. Attribuer les thèmes

```sh
uv run paroles topics assign                       # similarité seule, gratuit
uv run paroles topics assign --threshold 0.6       # un autre seuil : une autre méthode, tout est réexaminé
uv run paroles topics assign --arbitrate --budget-eur 2   # avec l'arbitre pour les thèmes proches du seuil
```

- Un passage reçoit chaque thème dont le cosinus avec le centroïde atteint le seuil (`PAROLES_TOPIC_THRESHOLD`, 0,55) ; il peut en avoir plusieurs, ou aucun.
- Avec `--arbitrate`, un thème dont le cosinus est à moins de la marge du seuil (`PAROLES_TOPIC_MARGIN`, 0,05) est soumis à Mistral, qui répond seulement par des identifiants de thèmes parmi ceux proposés. `--budget-eur` est obligatoire dans ce cas : la commande s'arrête quand il est atteint, et chaque appel est inscrit au registre (`llm_usage`, motif `topics`).
- La commande est **incrémentale** : elle examine les passages publics d'une personne active que la méthode courante n'a pas encore examinés (`passage.topics_examined_by`), par lots de 200. Interrompue, elle reprend où elle s'est arrêtée.
- Chaque étiquette (`passage_topic`) renvoie à sa méthode (`topic_method` : version de la liste, modèle, seuil, marge, arbitre). La version de méthode (`centroid-<12 caractères>`) est l'empreinte de ces paramètres.
- À lancer **après chaque import** et après chaque changement de la liste. Aucune planification avant S17.

Sur la base de développement (9 décembre 2026) : 5 083 passages examinés en une dizaine de secondes, 2 402 avec un thème, 2 736 étiquettes.

## 2. Choisir le seuil : ce que disent les scores

Les cosinus sont resserrés : sur les 5 083 passages, le meilleur score d'un passage a pour médiane 0,546 (5 % sous 0,45, 5 % au-dessus de 0,644).

| Seuil | Passages avec au moins un thème |
|---|---|
| 0,50 | 79 % |
| 0,55 | 47 % |
| 0,60 | 18 % |

À la lecture, les thèmes attribués entre 0,48 et 0,52 sont souvent faux ; 0,55 est donc le seuil provisoire. ⚠️ Ce n'est pas une mesure : le seuil et la marge se règlent sur la moitié `dev` de `topics_v1` (§4), jamais sur `test`.

## 3. Relire la liste avec BERTopic

`notebooks/bertopic_exploration.ipynb` regroupe les passages par leurs vecteurs en base, sans rien écrire, et compare chaque groupe aux thèmes attribués. BERTopic n'est pas une dépendance du projet :

```sh
uv run --with bertopic --with jupyterlab jupyter lab ../notebooks/bertopic_exploration.ipynb
```

Le carnet est commité sans ses sorties (elles contiennent des extraits du corpus). Ce qu'il a montré le 9 décembre 2026, à vérifier lors de la relecture de la liste :

- le groupe « Nouvelle-Calédonie » est surtout étiqueté « Institutions et vie démocratique », pas « Outre-mer » ;
- « Institutions et vie démocratique » attire le vocabulaire de procédure (746 passages à 0,55) ;
- trois groupes nets sont presque sans thème (77 à 79 %) : les accompagnants d'élèves en situation de handicap, la sidérurgie et sa nationalisation, les violences faites aux femmes ;
- les groupes de pure procédure (rappels au règlement, suspensions de séance) ont peu de thèmes, ce qui est voulu.

## 4. Annoter l'échantillon (S08b)

```sh
uv run paroles eval topics-sample --dataset ../evals/datasets/topics_v1 --out ../data/annotation/topics \
  --exclude ../evals/datasets/v1/items.jsonl
```

- Tire 200 passages parmi ceux que la recherche montre par défaut, une personne après l'autre, graine 42 ; `--exclude` écarte les passages du jeu `v1`.
- Écrit `sample.jsonl` dans le jeu (une seule fois : c'est ce qui a été annoté) et, dans `--out` (non commité), `tasks.json` et `label_studio.xml` (un choix par thème, plus « Aucun de ces thèmes »).
- Dans Label Studio (`make annotate`, `docs/ops/annotation.md`) : créer un projet avec `label_studio.xml`, importer `tasks.json`, cocher pour chaque passage tous les thèmes dont il parle vraiment, puis exporter en JSON.

```sh
uv run paroles eval topics-import --dataset ../evals/datasets/topics_v1 --export CHEMIN/export.json
```

Refuse un export où un passage manque, est annoté deux fois ou porte un thème hors de la liste ; écrit `dev.jsonl`, `test.jsonl` (verrouillé) et `LOCK.json` (version de la liste). Compléter ensuite `evals/datasets/topics_v1/DATASHEET.md`.

**Ne pas changer la liste entre le tirage et la mesure** : une mesure avec une autre version de la liste est refusée, et il faudrait réannoter.

## 5. Mesurer

```sh
uv run paroles eval topics --config ../evals/configs/topics/centroid.yaml --dataset ../evals/datasets/topics_v1 --split dev
uv run paroles eval topics --config ../evals/configs/topics/centroid-arbiter.yaml --dataset ../evals/datasets/topics_v1 --split dev   # payant
```

- Les passages sont vectorisés à partir de leur texte annoté : la mesure n'a pas besoin de la base.
- Le rapport donne le F1 micro et le F1 macro avec leur intervalle (rééchantillonnage), la précision et le rappel, les chiffres de chaque thème annoté au moins une fois (un thème jamais annoté n'a pas de mesure, et n'entre pas dans la moyenne), et, avec l'arbitre, le nombre d'appels et le coût du run.
- Le résultat est écrit dans `evals/results/` et `LEADERBOARD.md` est régénéré. La borne `topics: micro_f1 ≥ 0,75` de `evals/thresholds.yaml` est vérifiée et son respect affiché.
- Clés d'une configuration (`evals/configs/topics/`) : `embedder`, `threshold`, `arbiter`, `margin`, et pour l'intervalle `resamples` (1 000) et `seed` (42) ; une clé inconnue est refusée. Un test garde `threshold` et `margin` égaux aux réglages par défaut de l'application.

Ordre conseillé : régler `threshold` sur `dev` avec `centroid.yaml` ; si le F1 micro reste sous 0,75, essayer l'arbitre (sur accord, en disant le coût attendu), puis un seuil par thème ou des scores centrés par thème (changement de méthode : nouvel ADR) ; lire `test` **une seule fois**, à la fin. Reporter ensuite le seuil retenu dans `PAROLES_TOPIC_THRESHOLD` (`settings.py`, `.env.example`, les deux configurations) et relancer `paroles topics assign`.
