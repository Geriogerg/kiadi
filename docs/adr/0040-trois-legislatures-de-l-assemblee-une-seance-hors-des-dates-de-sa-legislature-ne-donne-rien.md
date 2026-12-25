# 0040. Trois législatures de l'Assemblée nationale : une séance datée hors de sa législature ne donne rien, et une parenthèse en romain n'est retirée que dans des formes fixes

- Statut : proposed
- Date : 2026-12-25
- Décideur(s) : mainteneur (plan de S35a et sa liste de tests approuvés le 25 décembre 2026)

## Contexte

S35 ajoute au jeu de départ (17ᵉ législature) les comptes rendus de la 16ᵉ et de la 15ᵉ. Les trois archives ont le même
XML. L'adaptateur `an-syceron` les lisait presque telles quelles, sauf sur deux points trouvés en lisant les archives
entières (605 séances pour la 16ᵉ, 1 562 pour la 15ᵉ) :

1. **Une séance mal rangée.** L'archive de la 16ᵉ contient `CRSANR5L16S2021O1N144`, une séance du 1er février 2021, donc de
   la 15ᵉ. L'archive de la 15ᵉ la contient aussi, sous son vrai numéro `CRSANR5L15S2021O1N144` : les mêmes
   224 paragraphes, à un mot et cinq espaces près. La page du site de l'Assemblée n'existe que sous le vrai numéro. Un
   réimport reconnaît une prise de parole à sa source et à son numéro dans la source : les mêmes mots seraient donc
   entrés deux fois, dont une avec un lien mort.
2. **Des didascalies d'autres formes.** Avec la version 6, seize réactions de la salle restaient dans les 210 372 prises
   de parole de la 15ᵉ (tous orateurs confondus), donc attribuées à l'orateur. Plusieurs sont entièrement en romain, une
   forme que la version 6 laissait toujours à l'orateur.

## Options envisagées

**La séance mal rangée**

1. **Les dates de chaque législature** — une règle générale, qui vaut pour toute séance mal rangée, et qui se voit dans
   le rapport ; il faut ajouter les dates de chaque nouvelle législature.
2. **Une liste d'identifiants à écarter** — exacte, mais elle ne dit rien d'une prochaine erreur de l'archive.
3. **Reconnaître les doublons par leur texte à l'import** — plus large, mais deux prises de parole courtes peuvent avoir
   les mêmes mots, et la règle toucherait toutes les sources.

**Les didascalies en romain**

1. **Des formes fixes du compte rendu** — peu de risque de retirer des mots de l'orateur ; une forme nouvelle demande
   une nouvelle règle.
2. **Toute parenthèse qui parle d'une réaction** — plus simple, mais retire des mots de l'orateur (« (quelques
   applaudissements, tout au plus) »).

## Décision

- **Option 1 pour les dates** : 15ᵉ du 21 juin 2017 au 21 juin 2022, 16ᵉ du 22 juin 2022 au 9 juin 2024, 17ᵉ depuis le
  18 juillet 2024. Une séance hors de ces dates, ou d'une législature inconnue, ne donne aucune entrée ; `paroles adapt
  an` la compte et la nomme. ⚠️ Le 21 juin 2017 est la date couramment citée, pas relue sur une page de l'Assemblée ; la
  première séance de l'archive est postérieure.
- **Option 1 pour les didascalies** (adaptateur v7) : les formes sont décrites dans `docs/11-format-entree.md` §11.10,
  chacune avec son test, et des tests gardent les parenthèses de l'orateur.
- **La 14ᵉ n'est pas lue** : l'Assemblée ne publie pas d'archive de ce format pour elle.

## Conséquences

- Positives : aucun mot en double ni lien mort ; il ne reste dans les trois archives aucune didascalie que les tests
  `slow` sachent reconnaître ; le texte de la 17ᵉ et de la 16ᵉ est exactement celui de la version 6, donc un réimport de
  la 17ᵉ ne crée aucune révision pour cette raison.
- Négatives / dettes : à la prochaine législature, toutes les séances seront comptées comme mal rangées tant que ses
  dates ne sont pas dans `_TERMS` ; si une archive range mal une séance que sa vraie archive n'a pas, ses mots sont
  perdus (le rapport la nomme, à vérifier à la main).
- Négatives / dettes : la 15ᵉ ne donne l'heure que de 2 % des paragraphes, donc presque aucun repère dans la séance.
- Suivi : regarder la ligne « Sittings dated outside their legislature » à chaque nouvelle archive, et lancer les tests
  `slow` de `backend/tests/unit/test_an_syceron.py`.
