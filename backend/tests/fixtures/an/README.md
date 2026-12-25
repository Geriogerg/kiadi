# Fixtures : comptes rendus de l'Assemblée nationale (format Syceron)

Des séances **synthétiques**, écrites à la main pour les tests de l'adaptateur `an-syceron` (étapes S04 et
R09).
Elles reprennent exactement la structure des comptes rendus publiés en données ouvertes par l'Assemblée
nationale (`data.assemblee-nationale.fr`, archive `syseron.xml.zip` de chaque législature) : espace de noms,
éléments `paragraphe`, attributs `id_acteur`, `code_grammaire`, `roledebat`, `valeur_ptsodj`, `id_syceron`,
`stime`, didascalies en `italique`, `br` et `exposant`.

- `CRSANR5L17S9999O1N001` et `…N002` (S04) : discours (`PAROLE_GENERIQUE`), interruptions, présidence,
  procédure, didascalies, orateur hors registre.
- `CRSANR5L17S9999O1N003` (R09) : défense d'un amendement et réponse du rapporteur (`DISC_ARTICLES_*`), question
  orale (`QOSD_*`), rappel au règlement (`RAP_REGLEMENT_*`), présidence sous ces mêmes codes, et une note du
  compte rendu qui porte un `id_acteur` sans nommer d'orateur (`SUSP_SEAN_PRES_*`). Les codes et la forme des
  noms (« Mme Alice Exemple (EX) », « M. Bruno Exemple, rapporteur ») suivent l'archive réelle.

Deux dossiers reprennent la forme des deux législatures précédentes (S35), eux aussi synthétiques :

- `16/CRSANR5L16S9999O1N001` : la forme de la 16ᵉ, la même que celle de la 17ᵉ.
- `15/CRSANR5L15S9999O1N001` : la forme de la 15ᵉ, sans heure (`stime`) ni `seanceRef`, avec `horaireGmt` ; une question
  au Gouvernement (`QG_*`), la réponse d'une ministre et une discussion générale (`DISC_GENERALE_*`).
- `16/CRSANR5L16S2021O1N999` et `15/CRSANR5L15S2021O1N999` : la même séance inventée du 1er février 2021, mal rangée
  dans la 16ᵉ puis à sa place dans la 15ᵉ, comme l'archive réelle le fait pour une séance de ce jour-là.

Les orateurs (`PA000001`…, « Alice Exemple », « Bruno Exemple »…), les identifiants et **tous les textes sont
inventés** : aucun propos d'une personne réelle. Une séance réelle aurait obligé les tests à attribuer les mots
d'un député à un identifiant Wikidata fictif. La vérification sur les données réelles se fait par un test `slow`
sur l'archive locale (non versionnée, `data/raw/`) et par la conversion complète de la législature.
