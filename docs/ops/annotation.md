# Annoter le jeu d'évaluation (S08)

Procédure pour construire `evals/datasets/v1/` avec Label Studio (ADR-0014). Étiquettes et cas difficiles : `evals/annotation/GUIDE.md`. Formats : `docs/07-evaluation.md` §7.1. Les commandes `paroles` se lancent depuis `backend/`.

## 0. Avant de commencer

- La base de développement contient le **jeu de départ complet** (les 17 personnes qui ont des prises de parole), segmenté et vectorisé avec le modèle de l'index (`paroles index embed`, voir `docs/ops/gpu-batch.md`).
- `.env` contient `ANNOTATION_PORT`, `LABEL_STUDIO_USERNAME` (un identifiant en forme d'e-mail, qui ne quitte pas la machine) et `LABEL_STUDIO_PASSWORD` (voir `.env.example`).
- Les fichiers de tâches et les exports de Label Studio vont dans `data/annotation/`, **jamais dans le dépôt** : un export peut nommer des utilisateurs.

## 1. Écrire les hypothèses

Fait pour la v1 (7 décembre 2026, 78 hypothèses, ADR-0015) : ne plus les modifier une fois le *pool* construit. Une hypothèse ajoutée plus tard prend le numéro suivant (`v1-079`…).

`evals/datasets/v1/hypotheses.jsonl`, une hypothèse par ligne :

```json
{"id":"v1-001","person_qid":"Q…","text":"Personne X veut créer des jardins partagés dans chaque quartier","sensitive":false,"expected_in_corpus":true,"phrasing":"affirmative"}
```

- `id` : `v1-` et un numéro ; ne change plus une fois le *pool* construit.
- `person_qid` : l'identifiant Wikidata d'une personne du registre (`data/registry/persons.yaml`).
- `text` : l'hypothèse comme un utilisateur l'écrirait, **avec le nom de la personne** (l'annotateur ne voit que ce texte).
- `sensitive` : sujet sensible (au moins 20 % des hypothèses ; elles sont toutes doublement annotées).
- `expected_in_corpus` : `false` pour les hypothèses hors corpus probable (au moins 15 %).
- `phrasing` : `affirmative`, `negative` ou `modal`.
- `note` : facultatif.

## 2. Construire le *pool*

```sh
uv run paroles eval build-pool --dataset ../evals/datasets/v1
```

- La commande ajoute à `items.jsonl` les 20 premiers passages de chaque système, pour chaque hypothèse : plein texte, vecteurs et hybride. 20 est la profondeur de la métrique principale (Recall@20) : chaque passage qu'elle compte est jugé (`--k 20` par défaut, R13). Quel système a proposé quoi va dans `origins.jsonl`.
- Elle s'arrête si une hypothèse nomme une personne absente de la base.
- Relancée (plus d'hypothèses, un autre modèle avec `PAROLES_EMBEDDER`, un `--k` plus grand), elle n'ajoute que les candidats nouveaux.
- **Étendre le *pool* à tous les systèmes évalués en S09** (`docs/ops/eval-retrieval.md`), pour que chacun soit mesuré sur des passages jugés :
  1. avec l'index Qwen3 : `uv run paroles eval build-pool --dataset ../evals/datasets/v1 --reranker bge-reranker-v2-m3`, puis la même commande avec `--reranker qwen3-reranker-0.6b` ;
  2. reconstruire l'index avec BGE-M3 (`uv run paroles index embed --model bge-m3 --replace` ; le chemin GPU de `docs/ops/gpu-batch.md` ne convient pas : `export-texts` n'exporte que les passages sans vecteur) et relancer `build-pool` avec `PAROLES_EMBEDDER=bge-m3`, sans puis avec chacun des deux `--reranker` : on ne sait qu'après l'annotation quel embedder l'emporte ;
  3. revenir à l'index Qwen3 avant de mesurer.
- Comptez une vingtaine de candidats par hypothèse, jusqu'à 40 : sur la base de développement reconstruite après R09 (9 décembre 2026, adaptateur v6, 5 083 passages, index Qwen3), le *pool* des 78 hypothèses v1 compte 1 729 candidats au rang 20 (22,2 par hypothèse, médiane 20, 41 au plus), contre 936 au rang 10 (12,0 ; médiane 10) : le volume à annoter est multiplié par 1,85. Le plein texte en apporte peu (337 des 1 729, contre 1 542 pour les vecteurs). Avant la reconstruction (4 479 passages), c'était 1 707 contre 924. Chaque reranker ou embedder ajouté au *pool* (ci-dessus) en ajoute encore.

## 3. Lancer Label Studio

```sh
make annotate        # http://127.0.0.1:8080, compte de .env
make annotate-down   # à la fin d'une séance (les annotations restent dans le volume)
```

Pour chaque passe, créez un **projet** : *Create Project*, puis dans *Labeling Setup* > *Custom template*, collez `evals/annotation/label_studio.xml`.

La première fois, vérifiez dans le navigateur que la position et les drapeaux n'apparaissent que si la pertinence vaut 1 ou 2.

## 4. Les trois passes

| Passe | Tâches | Projet | Annotateur |
|---|---|---|---|
| 1 | `uv run paroles eval export-ls --dataset ../evals/datasets/v1 --pass first --out ../data/annotation/v1-pass1.json` | « v1 passe 1 » | `ann1` |
| 2 | `… --pass second --share 0.3 --out ../data/annotation/v1-pass2.json` (après l'import de la passe 1) | « v1 passe 2 », **un autre projet** : dans Label Studio Community, un annotateur voit les annotations déjà faites sur une tâche | `ann2` |
| 3 | `… --pass adjudication --out ../data/annotation/v1-arbitrage.json` (après `gold`) | « v1 arbitrage » ; la tâche affiche les étiquettes précédentes | `adjudication` |

Le second annotateur reçoit un lien d'invitation (*Organization* > *Add People*) : l'inscription sans lien est fermée.

## 5. Importer les étiquettes

Dans le projet : *Export* > *JSON*, enregistré dans `data/annotation/`. Puis :

```sh
uv run paroles eval import-ls ../data/annotation/export-pass1.json --dataset ../evals/datasets/v1 --annotator 1=ann1
```

- `--annotator ID=PSEUDONYME` associe un numéro d'utilisateur de Label Studio (visible dans *Organization*) à un pseudonyme. Un utilisateur sans pseudonyme arrête l'import.
- Une étiquette plus récente du même annotateur remplace l'ancienne : on peut réimporter un export après correction.
- Les tâches passées (*Skip*) ne comptent pas.

## 6. Étiquettes de référence, accord, arbitrage

```sh
uv run paroles eval gold --dataset ../evals/datasets/v1        # gold + qrels.jsonl, liste des conflits
uv run paroles eval agreement --dataset ../evals/datasets/v1   # alpha, kappa, matrice de confusion
```

- Les cibles :
  - 30 % d'items doublement annotés ;
  - tous les items des hypothèses sensibles ;
  - alpha ≥ 0,67 sur la position.
- En dessous de 0,67 :
  1. lisez la matrice de confusion ;
  2. révisez le guide (jurisprudence) ;
  3. réannotez, dans un nouveau projet, les items concernés.
- Les conflits passent par la passe d'arbitrage, puis `import-ls --annotator N=adjudication`, puis `gold` à nouveau.

## 7. Découper et verrouiller

Quand chaque item a son étiquette de référence (aucun conflit, tout annoté) :

```sh
uv run paroles eval split --dataset ../evals/datasets/v1 --seed 42 --test-ratio 0.6
```

- La commande écrit `dev.jsonl`, `test.jsonl` et `LOCK.json`. Elle refuse un dossier qui a déjà un split test.
- Commitez tout le dossier. Ensuite :
  - un hook pre-commit refuse toute modification de `test.jsonl` ou `LOCK.json` ;
  - un test de la CI compare `test.jsonl` à l'empreinte de `LOCK.json`.
- Toute correction passe par un nouveau dossier, `evals/datasets/v2/`.

Complétez enfin `evals/datasets/v1/DATASHEET.md` (tailles, répartition, accord, profils des annotateurs sans identité, dates).
