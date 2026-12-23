# Fixture : débats de l'« Assemblée d'Exemple » (source inventée)

`debats.csv` est la source de l'adaptateur d'exemple `exemple` (S37b, voie A d'ADR-0031) : le modèle à copier
pour proposer un adaptateur (`docs/11-format-entree.md` §11.10). **Tout est inventé** : l'assemblée, ses séances,
le domaine (`exemple.example`, réservé aux exemples), les orateurs (« Alice Exemple », « Bruno Exemple »…), leurs
identifiants Wikidata (`Q100000001`…) et tous les textes. Aucun propos d'une personne réelle.

Une ligne par prise de parole, en UTF-8, colonnes : `seance`, `intervention`, `date` (`AAAA-MM-JJ`), `qid`
(identifiant Wikidata de l'orateur), `orateur` (le nom que donne la source), `texte`, `url` (la page du compte
rendu). La source se dirait publiée sous la Licence Ouverte (`etalab-2.0`).

Les huit lignes couvrent chaque cas du rapport de l'adaptateur :

| Lignes | Cas | Résultat |
|---|---|---|
| I-1, I-2 (séance 1) ; I-1, I-2 (séance 2) | orateur connu, nommé comme dans le registre | une entrée chacune (quatre) ; I-1 de la séance 2 a deux paragraphes dans une même cellule |
| I-3 (séance 1) | `Q100000009` n'est pas une personne active du registre | laissée de côté, comptée |
| I-4 (séance 1) | l'identifiant de Bruno Exemple, le nom d'une autre personne | laissée de côté, comptée |
| I-5 (séance 1) | texte vide | laissée de côté, comptée |
| I-3 (séance 2) | une date qui n'existe pas (30 février) | laissée de côté, comptée avec sa ligne (10) |

Une fixture d'adaptateur réel suit la même règle : un court extrait (quelques prises de parole), la licence de la
source et l'adresse où elle se télécharge dans ce README, et des orateurs fictifs quand les tests attribueraient
sinon les mots d'une personne réelle à un identifiant inventé.
