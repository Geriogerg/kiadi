# 0014. Jeu d'évaluation v1 : Label Studio pour l'annotation, format JSONL et split verrouillé

- Statut : accepted
- Date : 2026-12-07
- Décideur(s) : mainteneur

## Contexte
L'étape S08 (`docs/05-roadmap.md`) construit le jeu d'évaluation v1 : environ 300 triplets (hypothèse, passage, position) et des jugements de pertinence pour la recherche, annotés selon `docs/07-evaluation.md` §7.1. S09 (recherche) et S10 (position) mesureront leurs systèmes dessus. Contraintes :

- **Annotation à l'aveugle** : le *pool* de candidats est l'union des top 10 de plusieurs systèmes, et l'annotateur ne doit pas voir lequel a proposé un passage, ni à quel rang.
- **Double annotation** de 30 % des items (et de 100 % des hypothèses sensibles) par une seconde personne qui ne voit pas les premières étiquettes. Les désaccords sont arbitrés, et les deux étiquettes d'origine sont gardées à côté de l'étiquette arbitrée.
- **Dépôt public** : les fichiers du jeu sont publics pour toujours ; aucun nom ni e-mail d'annotateur ne doit y entrer. Les textes sont de courts extraits de comptes rendus de l'Assemblée nationale (licence Etalab).
- **Split test verrouillé**, évalué une fois par version majeure ; aucune hypothèse dans les deux splits.
- **Exploitation par une seule personne**, pas de nouvelle dépendance sans justification, pas de second magasin de données applicatif sans ADR.
- ~15 h d'annotation : l'ergonomie de l'outil compte.

Preuves :
- Faits sur Label Studio 1.23.2 vérifiés le 2026-12-07 dans sa documentation et son code source (version, licence Apache-2.0, stockage SQLite dans le volume, `visibleWhen`/`whenChoiceValue="1,2"`, `required` appliqué seulement quand le champ est visible, l'`alias` d'un choix stocké dans l'export, `completed_by` numérique dans l'export JSON, champs propres dans `data` conservés).
- **Vérification de bout en bout** le 2026-12-07, sur une instance jetable de `heartexlabs/label-studio:1.23.2` (digest `sha256:afcc516a…`) :
  - le serveur accepte `evals/annotation/label_studio.xml` et les tâches de `paroles eval export-ls` ;
  - il refuse une tâche à laquelle manque un champ ;
  - après des annotations de deux utilisateurs (dont une tâche passée), `paroles eval import-ls` refuse l'utilisateur non associé à un pseudonyme, puis importe 3 étiquettes et compte 1 tâche passée ;
  - `gold`, `agreement` et `export-ls --pass adjudication` donnent le conflit attendu.
  - ⚠️ L'affichage dans le navigateur (position et drapeaux masqués tant que la pertinence n'est pas 1 ou 2) n'a pas été vu : les annotations ont été créées par l'API.
- Tests : `backend/tests/unit/test_label_studio.py` (tâches sans système ni rang ; lecture de l'export ; la configuration a exactement les étiquettes du schéma) ; `backend/tests/integration/test_build_pool.py` ; `backend/tests/unit/test_locked_splits.py` ; `backend/tests/unit/test_check_locked_splits_script.py` ; `backend/tests/unit/domain/test_agreement.py` (alpha de l'exemple de Krippendorff 2011 : 0,743 ; kappa pondéré du tableau Siskel-Ebert : 0,4269).

## Options envisagées
1. **Label Studio Community, en local** (Docker, profil `annotation`)
   - Avantages :
     - interface éprouvée, avec raccourcis clavier ;
     - champs conditionnels (la position n'apparaît que pour un passage pertinent) ;
     - plusieurs comptes, donc un second annotateur sans accès au dépôt ;
     - un projet par passe empêche le second annotateur de voir les premières étiquettes ;
     - aucune dépendance Python.
   - Inconvénients :
     - une image Docker de 1,4 Go ;
     - son propre stockage SQLite (un outil, pas un magasin de l'application) ;
     - nous dépendons de son format d'export, qui ajoute des champs d'une version à l'autre ;
     - la version 1.23.2 désactive par défaut les jetons d'API « legacy » (sans effet sur l'usage par l'interface).
2. **Une page maison** (`paroles eval annotate` : `http.server` sur 127.0.0.1, une page HTML, écriture directe du JSONL)
   - Avantages :
     - pas d'image ;
     - le format nous appartient de bout en bout ;
     - exactement nos étiquettes.
   - Inconvénients :
     - environ 300 lignes d'interface à écrire et à tester ;
     - une ergonomie moindre ;
     - le second annotateur a besoin du dépôt.
3. **Un annotateur en terminal** (Typer) : le moins cher, mais pénible pour lire un passage et son contexte pendant 15 h, et peu commode pour un second annotateur.

## Décision
**Option 1, Label Studio 1.23.2 épinglé**, en local seulement (port lié à 127.0.0.1, `make annotate`, inscription fermée sans lien d'invitation, télémétrie coupée). Le reste vit dans le dépôt, dans un format à nous :

- **Un dossier par version du jeu**, `evals/datasets/<version>/`, en JSON Lines validés par des modèles Pydantic stricts (`paroles.domain.eval_set`) :
  - `hypotheses.jsonl` ;
  - `items.jsonl` : un item (hypothèse, passage) par ligne, avec l'instantané de ce que voit l'annotateur, `annotations[]` et `gold` ;
  - `origins.jsonl` : quel système a proposé quoi, à quel rang ; jamais montré aux annotateurs ;
  - `qrels.jsonl`, `dev.jsonl`, `test.jsonl`, `LOCK.json`.
- **Label Studio n'est qu'un passage** : `export-ls` écrit les tâches, `import-ls` relit l'export. Les numéros d'utilisateur deviennent des pseudonymes (`ann1`, `ann2`, `adjudication`) par une correspondance donnée en ligne de commande. Les exports et les fichiers de tâches restent dans `data/annotation/`, non versionné.
- **Trois passes**, un projet Label Studio chacune :
  1. tout le *pool* ;
  2. les items des hypothèses sensibles et un échantillon tiré au sort jusqu'à 30 % d'items doublement annotés ;
  3. l'arbitrage des conflits, étiquettes précédentes affichées.
- **L'étiquette de référence** (`gold`) : celle de l'arbitre s'il y en a une, sinon celle sur laquelle les annotateurs s'accordent (pertinence et position). Les drapeaux sont l'union de ceux des annotateurs. Sinon, l'item est en conflit.
- **Le *pool* ne fait que grandir** : relancé avec un autre modèle ou un reranker (S09), `build-pool` n'ajoute que les passages nouveaux ; l'identifiant d'item est un hachage de (hypothèse, passage), qui ne dit rien des systèmes.
- **Split** :
  - par hypothèse, réparti glouton avec une graine pour approcher 40/60 dans chaque strate (étiquette × type de source, hypothèses sensibles, hors corpus) ;
  - `test.jsonl` est écrit une seule fois (création exclusive), et `LOCK.json` garde son SHA-256 ;
  - quatre verrous : la commande refuse un dossier qui a déjà un split test ; un test (en CI) compare chaque `test.jsonl` à son `LOCK.json` ; un hook pre-commit en sh POSIX refuse de modifier, supprimer ou renommer un split verrouillé ; le hook Claude existant bloque l'édition.
- **Accord inter-annotateurs**, calculé à la main en fractions exactes, sans dépendance :
  - alpha de Krippendorff nominal sur la position des passages que tous les annotateurs ont jugés pertinents (celui que le seuil de 0,67 juge), et un second alpha sur tous les items, où un passage hors sujet compte comme la valeur `off_subject` ;
  - kappa de Cohen pondéré (linéaire) sur la pertinence ;
  - matrice de confusion.

## Conséquences
- Positives :
  - l'annotation se fait dans un outil mûr ;
  - les fichiers du jeu sont lisibles, versionnés, validés ligne à ligne, et ne dépendent pas de l'outil ;
  - aucun nom d'annotateur ne peut entrer dans un fichier : le schéma n'accepte qu'un pseudonyme ;
  - S09 peut étendre le *pool* sans refaire l'annotation déjà faite.
- Négatives / dettes :
  - une image de 1,4 Go à télécharger pour annoter ;
  - les fichiers du jeu sont gros pour Git : environ 3 Ko par item, quelques Mo pour 1 500 items. Le contrôle des gros fichiers de pre-commit (1 Mo) exclut donc `evals/datasets/`, qui a sa propre limite de 20 Mo ;
  - le format d'export de Label Studio peut changer : à chaque montée de version, refaire la vérification de bout en bout ci-dessus ;
  - les passages jamais remontés par un système sont supposés non pertinents (limite connue du *pooling*) ;
  - un item garde l'identifiant du passage au moment du *pool* : si la segmentation change, il faudra retrouver le passage par l'énoncé, la position (`char_start`, `char_end`) et la version du segmenteur, conservés dans l'instantané ;
  - le *pool* dense ne vient que du modèle de l'index (Qwen3) : les passages que seul BGE-M3 trouverait seront ajoutés en S09.
- Suivi (conditions pour réviser cette décision) :
  - si l'export de Label Studio change de forme, ou si l'outil ne convient pas après la première heure d'annotation, la page maison (option 2) reste possible : seuls `adapters/label_studio.py` et la commande d'import changeraient ;
  - si l'alpha reste sous 0,67 après une révision du guide, revoir les étiquettes elles-mêmes (fusion de `nuanced` et `off_topic`, par exemple) dans une v2 du jeu.
