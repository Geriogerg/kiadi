# Fiche du jeu d'évaluation v1 (*datasheet*)

Modèle : Gebru et al., « Datasheets for Datasets ». Rempli au 7 décembre 2026, avant l'annotation : les champs marqués _à compléter_ le seront quand elle sera finie.

## Motivation

- **Pourquoi ce jeu ?** Mesurer séparément deux briques de paroles (`docs/07-evaluation.md`) :
  - la **recherche** : trouve-t-on les passages pertinents pour une hypothèse ?
  - la **position** : classe-t-on correctement la relation entre un passage et l'hypothèse (va dans le sens, va contre, nuancé, ne se prononce pas) ?
- **Qui l'a créé ?** Le mainteneur du projet, seul, avec un second annotateur pour 30 % des items. Aucun financement.

## Composition

- **Unités** :
  - des **hypothèses** (`hypotheses.jsonl`) : des affirmations sur une personne publique, rédigées comme le ferait un utilisateur ;
  - des **items** (`items.jsonl`) : un couple (hypothèse, passage) par ligne, avec une copie du passage et de son contexte tels que l'annotateur les a vus, chaque étiquette d'annotateur et l'étiquette de référence (`gold`).
- **Taille visée** : 70 à 80 hypothèses, au moins 300 items pertinents avec une position. _Taille réelle : à compléter._
- **Composition visée des hypothèses** : au moins 20 % sensibles (violence, immigration, sécurité, laïcité, Europe, retraites…) et au moins 15 % hors corpus probable ; formulations affirmatives, négatives et modales.
- **Hypothèses réelles** (7 décembre 2026, avant que la recherche par affirmation existe) : **78** hypothèses sur les 17 personnes qui ont des prises de parole dans le corpus, de 7 pour les plus présentes à 1 pour François Hollande (une seule prise de parole).
  - 28 sensibles (36 %), 14 hors corpus probable (18 %, sur 12 sujets différents) ;
  - 48 affirmatives, 16 négatives, 14 modales ;
  - quelques-unes écrites comme sur un téléphone (sans majuscules ni accents) et deux volontairement orientées, comme en écrivent de vrais utilisateurs ;
  - les sujets couvrent les retraites, l'immigration, la sécurité, l'Europe, l'Ukraine, Israël et Gaza, mais aussi le budget, les impôts, les salaires, le logement, l'énergie, l'agriculture, l'école et la santé.
- **Rédaction des hypothèses** : rédigées par Claude (assistant de code) à la demande du mainteneur, à partir de la lecture des prises de parole de chaque personne, **sans** utiliser les systèmes de recherche évalués. Chaque hypothèse a été vérifiée contre le corpus par un second passage indépendant (présence du sujet, ou absence vérifiée avec plusieurs synonymes pour les hypothèses hors corpus), puis l'ensemble a été relu par le mainteneur, qui tient lieu de seconde relecture humaine. La position attendue de chaque hypothèse et ses preuves sont gardées hors du dépôt (`data/annotation/`), jamais montrées aux annotateurs. Les hypothèses ne changent plus une fois le *pool* construit.
- _Taille et composition des items : à compléter._
- **Source des passages** : comptes rendus des séances publiques de la 17ᵉ législature de l'Assemblée nationale (ADR-0011), seulement les personnes du registre qui y ont des prises de parole. C'est un style de débat parlementaire : les mesures devront être revues quand d'autres sources arriveront.
- **Étiquettes** : pertinence graduée 0, 1 ou 2 ; position parmi `supports`, `contradicts`, `nuanced` et `off_topic` (si la pertinence vaut 1 ou 2) ; drapeaux `reported_speech`, `irony_suspected`, `conditional`, `question`, `negation_scope` et `needs_context`. Définitions : `evals/annotation/GUIDE.md`.
- **Splits** : `dev` (environ 40 %) et `test` (environ 60 %, **verrouillé**), par hypothèse. _Répartition réelle : à compléter (`LOCK.json`)._
- **Données personnelles** : les passages sont des paroles publiques de personnes publiques, dans l'exercice de leur mandat. Les annotateurs n'apparaissent que sous un pseudonyme (`ann1`, `ann2`, `adjudication`).

## Collecte

- **Candidats (*pooling*)** : pour chaque hypothèse, l'union des 10 premiers passages de trois systèmes de recherche (plein texte, vecteurs du modèle de l'index, hybride), dédupliquée et mélangée (`paroles eval build-pool`). Quel système a proposé quoi est gardé à part (`origins.jsonl`). Les systèmes de S09 (autre modèle, rerankers) ajouteront leurs propres candidats.
- **Limite connue** : un passage qu'aucun système n'a remonté est supposé non pertinent.
- **Période** : _à compléter (dates de début et de fin de l'annotation)._

## Annotation

- **Outil** : Label Studio 1.23.2, en local (ADR-0014).
- **Passes** :
  1. tous les items, par `ann1` ;
  2. tous les items des hypothèses sensibles et un échantillon des autres, jusqu'à 30 % d'items doublement annotés, par `ann2`, dans un projet séparé (sans voir les premières étiquettes) ;
  3. l'arbitrage des désaccords par discussion (`adjudication`).
- **Annotateurs** :
  - `ann1` : le mainteneur ; _profil à compléter (sans identité)_ ;
  - `ann2` : _profil à compléter (sans identité)_.
- **Accord inter-annotateurs** : alpha de Krippendorff nominal sur la position, kappa de Cohen pondéré sur la pertinence (`paroles eval agreement`). Cible : α ≥ 0,67. _Valeurs : à compléter._

## Usages

- **Prévus** : comparer des systèmes de recherche (S09) et de classement de la position (S10), choisir un modèle, régler un seuil sur `dev`.
- **À éviter** :
  - régler quoi que ce soit sur `test`, qui est évalué une fois par version majeure ;
  - en tirer une conclusion sur les opinions des personnes : le jeu mesure des systèmes, pas des personnes.

## Distribution et licence

- Publié dans le dépôt, sous `evals/datasets/v1/`.
- Annotations sous **CC BY-SA 4.0** (ADR-0008). Les extraits de comptes rendus restent sous leur licence d'origine (**Licence Ouverte Etalab 2.0**), avec le lien vers la séance dans chaque item.

## Maintenance

- Le split test ne change jamais : une correction ou une extension donne une **v2** du jeu, dans un nouveau dossier.
- Les erreurs confirmées par des retours d'utilisateurs alimentent `dev` d'une version suivante, jamais `test`. Un
  cas qui en vient reprend le passage et un classement corrigé, sous une hypothèse réécrite ; jamais le commentaire
  du lecteur ni l'hypothèse qu'il a saisie (S25c, ADR-0036).
