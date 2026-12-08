# Fixtures : comptes rendus de l'Assemblée nationale (format Syceron)

Trois séances **synthétiques**, écrites à la main pour les tests de l'adaptateur `an-syceron` (étapes S04 et
R09).
Elles reprennent exactement la structure des comptes rendus publiés en données ouvertes par l'Assemblée
nationale (`data.assemblee-nationale.fr`, archive `syseron.xml.zip` de la 17ᵉ législature) : espace de noms,
éléments `paragraphe`, attributs `id_acteur`, `code_grammaire`, `roledebat`, `valeur_ptsodj`, `id_syceron`,
`stime`, didascalies en `italique`, `br` et `exposant`.

- `CRSANR5L17S9999O1N001` et `…N002` (S04) : discours (`PAROLE_GENERIQUE`), interruptions, présidence,
  procédure, didascalies, orateur hors registre.
- `CRSANR5L17S9999O1N003` (R09) : défense d'un amendement et réponse du rapporteur (`DISC_ARTICLES_*`), question
  orale (`QOSD_*`), rappel au règlement (`RAP_REGLEMENT_*`), présidence sous ces mêmes codes, et une note du
  compte rendu qui porte un `id_acteur` sans nommer d'orateur (`SUSP_SEAN_PRES_*`). Les codes et la forme des
  noms (« Mme Alice Exemple (EX) », « M. Bruno Exemple, rapporteur ») suivent l'archive réelle.

Les orateurs (`PA000001`…, « Alice Exemple », « Bruno Exemple »…), les identifiants et **tous les textes sont
inventés** : aucun propos d'une personne réelle. Une séance réelle aurait obligé les tests à attribuer les mots
d'un député à un identifiant Wikidata fictif. La vérification sur les données réelles se fait par un test `slow`
sur l'archive locale (non versionnée, `data/raw/`) et par la conversion complète de la législature.
