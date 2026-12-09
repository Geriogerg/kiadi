# Vectoriser les passages sur une machine avec GPU (S07, ADR-0013)

`paroles index embed` vectorise les passages publics qui n'ont pas de vecteur, de la base vers la base. Sur le
VPS (CPU seul), c'est lent pour un gros volume ; sur le GPU d'un Mac (MPS), le jeu de départ (4 479 passages) a pris
13 min 43 s avec Qwen3-Embedding-0.6B (environ 5,4 passages par seconde). À ce rythme, 300 000 passages
prendraient environ 15 heures sur le Mac. Une carte CUDA louée à l'heure devrait aller bien plus vite : à mesurer.

Trois commandes font passer le travail par des fichiers, **sans jamais ouvrir la base à la machine GPU** :

| Où | Commande | Ce qu'elle fait |
|---|---|---|
| Serveur | `paroles index export-texts --out FICHIER` | écrit `{"passage_id", "text"}` pour chaque passage **public** d'une personne active, sans vecteur ; le texte masqué ne sort jamais de la base |
| Machine GPU | `paroles index embed-file FICHIER --out VECTEURS` | vectorise, sans base ; relancée, elle reprend où elle s'était arrêtée |
| Serveur | `paroles index import-vectors VECTEURS [--replace]` | lit tout le fichier, puis enregistre les vecteurs |

Une ligne de vecteur : `{"passage_id", "model_id": "<dépôt>@<commit>", "embedding": "<base64>"}`, les valeurs en
float16 little-endian (la précision de `halfvec`), environ 2,7 ko par ligne, soit à peu près 800 Mo pour
300 000 passages. Un fichier ne contient les vecteurs que d'un seul modèle.

## 1. Sur le serveur : exporter

```bash
cd backend
uv run paroles index export-texts --out ../data/cache/a-vectoriser.jsonl
```

`data/cache/` n'est pas suivi par git. Le fichier ne contient que des passages déjà publics, mais c'est une copie du
corpus : on le supprime après l'import.

## 2. Sur la machine GPU : vectoriser

Cloner le dépôt **au même commit** que le serveur : les révisions des modèles sont épinglées dans
`paroles.settings` (`PAROLES_QWEN3_EMBEDDING_REVISION`, `PAROLES_BGE_M3_REVISION`), et le `model_id` écrit dans le
fichier doit être celui que le serveur attend.

```bash
cd backend
uv sync --extra ml
# Linux avec CUDA : remplacer le torch CPU du verrou par une version CUDA (le verrou reste intact).
uv pip install --reinstall torch --index-url https://download.pytorch.org/whl/cu128
# La commande ne se connecte pas à la base, mais les réglages exigent une adresse : une valeur factice suffit.
export PAROLES_DATABASE_URL=postgresql+psycopg://inutilise@127.0.0.1/inutilise
uv run --no-sync paroles index embed-file a-vectoriser.jsonl --out vecteurs.jsonl --device cuda --batch 128
```

- `--no-sync` empêche `uv run` de remettre le torch CPU du verrou.
- ⚠️ Choisir l'index CUDA (`cu128`, `cu126`…) qui correspond au pilote de la machine ; voir
  `nvidia-smi` et la page d'installation de PyTorch.
- `--model bge-m3` vectorise avec BGE-M3 au lieu du modèle configuré.
- Sur un Mac : `--device mps` (ou `auto`) ; le torch du verrou suffit.
- Le premier lancement télécharge le modèle (environ 1,2 Go pour Qwen3, 2,3 Go pour BGE-M3).
- **Reprise** : relancée avec le même `--out`, la commande saute les passages déjà dans le fichier et ajoute les
  autres. Elle refuse d'ajouter les vecteurs d'un autre modèle à un fichier existant. Si la machine s'est arrêtée au
  milieu d'une ligne, la commande indique le numéro de la ligne malformée : supprimer cette dernière ligne et relancer.

## 3. Sur le serveur : importer

```bash
uv run paroles index import-vectors ../data/cache/vecteurs.jsonl
uv run paroles index embed   # les passages créés depuis l'export, sur CPU
rm ../data/cache/a-vectoriser.jsonl ../data/cache/vecteurs.jsonl
```

- Le fichier entier est vérifié avant toute écriture : une ligne malformée arrête l'import, avec son numéro, et rien
  n'est écrit.
- Sont **ignorés**, et comptés : les passages inconnus (une prise de parole révisée depuis l'export a été redécoupée,
  et ses passages dont le texte a changé ont un nouvel identifiant), ceux qui ne sont plus publics, et ceux qui ont déjà un vecteur.
- L'index ne contient les vecteurs que d'un seul modèle (ADR-0013). Si le fichier est d'un autre modèle que celui de
  l'index, l'import est refusé. `--replace` efface d'abord **tous** les vecteurs, change le modèle de l'index et
  l'inscrit dans l'audit (`vector_index.model_replaced`). Jusqu'à la fin de l'import, la recherche vectorielle ne
  trouve que les passages déjà importés. Penser ensuite à régler `PAROLES_EMBEDDER` sur le nouveau modèle : la
  recherche refuse une requête vectorisée par un autre modèle que celui de l'index.

## Précision

Sur CUDA, le modèle tourne en float16 ; les requêtes, sur le CPU du serveur, en float32. Les vecteurs diffèrent donc
très légèrement sous le même `model_id`. L'écart est accepté (ADR-0013). ⚠️ Il n'a pas été mesuré.
