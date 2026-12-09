# Fixtures : thèmes

Taxonomie écrite pour les tests de l'étape S14 (thèmes des passages, page profil).

- **Origine** : texte **synthétique** rédigé pour le projet (9 décembre 2026). Les définitions et les exemples sont
  des phrases inventées, attribuées à personne ; aucun nom de personne n'y figure.
- **Licence** : celle du code du dépôt.
- **`topics.yaml`** : six thèmes au format de `data/registry/topics.yaml` (`slug`, `label_fr`, `definition_fr`,
  `examples`). Chacun reprend le vocabulaire d'un passage cible de la séance fictive de `tests/fixtures/search`
  (`t-a-retraite`, `t-a-hopital`, `t-a-ecole`, `t-b-banque`, `t-b-langues`, `t-a-nucleaire`) : le faux modèle
  d'embedding des tests (`HashingEmbedder`) ne rapproche que les textes qui partagent des mots.
- Ce n'est **pas** la taxonomie du site, qui est dans `data/registry/topics.yaml`.
