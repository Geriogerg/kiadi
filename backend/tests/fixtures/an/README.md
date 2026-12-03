# Fixtures : comptes rendus de l'Assemblée nationale (format Syceron)

Deux séances **synthétiques**, écrites à la main pour les tests de l'adaptateur `an-syceron` (étape S04).
Elles reprennent exactement la structure des comptes rendus publiés en données ouvertes par l'Assemblée
nationale (`data.assemblee-nationale.fr`, archive `syseron.xml.zip` de la 17ᵉ législature) : espace de noms,
éléments `paragraphe`, attributs `id_acteur`, `code_grammaire`, `roledebat`, `valeur_ptsodj`, `id_syceron`,
`stime`, didascalies en `italique`, `br` et `exposant`.

Les orateurs (`PA000001`…, « Alice Exemple », « Bruno Exemple »…), les identifiants et **tous les textes sont
inventés** : aucun propos d'une personne réelle. Une séance réelle aurait obligé les tests à attribuer les mots
d'un député à un identifiant Wikidata fictif. La vérification sur les données réelles se fait par un test `slow`
sur l'archive locale (non versionnée, `data/raw/`) et par la conversion complète de la législature.
