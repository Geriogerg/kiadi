# Fixtures : recherche hybride de passages

Corpus et hypothèses écrits pour les tests de la recherche hybride (plein texte + vecteurs) de l'étape S07.

- **Origine** : texte **synthétique** rédigé pour le projet (7 décembre 2026). Les orateurs « A » et « B » sont fictifs ;
  aucun texte n'est le propos d'une personne réelle ni la reprise d'un discours réel, et aucun nom de personne n'y figure.
- **Licence** : celle du code du dépôt.
- **`corpus.jsonl`** : 200 lignes `{"key", "person", "text"}`. Chaque `text` est un passage de débat d'une assemblée
  fictive, en français, de 60 à 150 mots (découpage sur les espaces), d'un seul paragraphe terminé par un point.
  - **Cibles** (`t-…`, 24 : 12 pour A, 12 pour B) : chacune traite d'un seul sujet, distinct des autres (âge de départ
    à la retraite, frais bancaires, langues régionales…), et en reprend le vocabulaire plusieurs fois.
  - **Distracteurs** (`d-…`, 176 : 88 par personne) : procédure parlementaire et sujets étrangers aux cibles (musées,
    routes, forêts, poste, alertes météo…). Une cinquantaine sont des **négatifs difficiles** : ils emploient en passant
    un ou deux mots d'un sujet cible (« retraite aux flambeaux », « nappes de brouillard ») sans en traiter.
- **`queries.jsonl`** : 18 lignes `{"query", "person", "expected", "kind"}`. `expected` donne la clé de la cible
  attendue, qui appartient toujours à `person`.
  - `lexical` (12) : hypothèse courte (6 à 14 mots) qui partage 2 à 4 mots pleins, ou leurs formes fléchies, avec sa
    cible ; aucun autre passage de la même personne n'en partage autant.
  - `paraphrase` (6) : hypothèse qui ne partage aucun mot plein (nom, verbe, adjectif, radicaux compris) avec sa cible,
    seulement le sens. Elles sont destinées aux tests avec un vrai modèle d'embedding.
