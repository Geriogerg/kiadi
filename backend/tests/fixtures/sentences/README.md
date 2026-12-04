# Phrases françaises difficiles à découper

`sentences_fr.txt` sert à comparer les segmenteurs de phrases (spaCy `fr_core_news_sm` et `pysbd`) à l'étape S06.

- **Origine** : texte synthétique écrit pour le projet (4 décembre 2026). Aucune phrase n'est une citation : les noms
  de personnes (M. Fontanelle, Mme Valcourt…) sont fictifs, et aucune phrase n'est attribuée à une personne réelle.
- **Licence** : celle du dépôt.
- **Format** : 50 cas séparés par une ligne vide. Chaque ligne d'un cas est une phrase attendue ; le texte d'entrée
  d'un cas est la jointure de ses lignes par une espace. Les lignes qui commencent par `#` sont des commentaires
  (le numéro et la difficulté du cas).
- **Difficultés couvertes** : abréviations (`M.`, `MM.`, `Mme`, `art.`, `etc.`, `cf.`, `n°`, `vol.`, `chap.`, `s.`),
  sigles à points (`O.N.U.`), nombres décimaux, heures, URL, points de suspension (`…` et `...`), guillemets français
  et ponctuation à l'intérieur, parenthèses, incises, points d'interrogation et d'exclamation répétés, phrase finale
  sans ponctuation.
