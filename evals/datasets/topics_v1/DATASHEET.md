# Fiche du jeu d'évaluation des thèmes, topics_v1 (*datasheet*)

Modèle : Gebru et al., « Datasheets for Datasets ». Rempli au 9 décembre 2026, avant l'annotation : les champs marqués _à compléter_ le seront quand elle sera finie (S08b).

## Motivation

- **Pourquoi ce jeu ?** Mesurer si les thèmes attribués automatiquement à un passage (retraites, santé, école…) sont les bons. Les thèmes servent à la page de profil d'une personne : la liste de ses thèmes et le filtre de sa chronologie.
- **Qui l'a créé ?** Le mainteneur du projet, seul. Aucun financement.

## Composition

- **Unités** : un passage par ligne (`dev.jsonl`, `test.jsonl`), avec une copie de son texte tel que l'annotateur l'a vu et la liste des thèmes qui s'y appliquent (`topics`, vide si aucun thème de la liste ne convient).
- **Taille visée** : 200 passages, 100 dans chaque moitié. _Taille réelle : à compléter (`LOCK.json`)._
- **Thèmes** : la liste fermée de `data/registry/topics.yaml` (identifiant, libellé, définition, phrases d'exemple inventées qui ne sont attribuées à personne). `LOCK.json` garde la version de la liste et ses identifiants au moment de l'annotation : une mesure avec une autre liste est refusée.
- **Source des passages** : comptes rendus des séances publiques de la 17ᵉ législature de l'Assemblée nationale (ADR-0011). C'est un style de débat parlementaire : la mesure devra être refaite quand d'autres sources arriveront.
- **Moitiés** : `dev` et `test` (**verrouillée**), selon l'empreinte de l'identifiant du passage. _Répartition réelle : à compléter._
- **Données personnelles** : les passages sont des paroles publiques de personnes publiques, dans l'exercice de leur mandat. L'annotateur n'apparaît nulle part dans les fichiers.

## Collecte

- **Tirage** : `paroles eval topics-sample` tire les passages parmi ceux que la recherche montre par défaut, une personne après l'autre, pour que les personnes qui parlent le plus ne remplissent pas l'échantillon. Le tirage est reproductible (graine 42) et fait une seule fois : `sample.jsonl` n'est jamais réécrit.
- **Aucun système évalué n'a choisi les passages** : le tirage ne regarde ni les vecteurs ni les thèmes déjà attribués.
- **Limite connue** : un tirage au hasard contient surtout les thèmes fréquents. Un thème rare peut n'avoir aucun passage annoté : sa mesure est alors absente (jamais 0), et la moyenne par thème ne compte que les thèmes annotés au moins une fois.
- **Période** : _à compléter (dates de début et de fin de l'annotation)._

## Annotation

- **Outil** : Label Studio, en local (ADR-0014). Le fichier de tâches et la configuration d'étiquetage sont produits par `paroles eval topics-sample` à partir de la liste des thèmes.
- **Consigne** : cocher tous les thèmes dont le passage parle vraiment (pas une simple mention en passant), ou « Aucun de ces thèmes ». Une réponse est obligatoire pour chaque passage.
- **Passes** : une seule, par le mainteneur. _Profil à compléter (sans identité)._ Pas de double annotation dans cette version : aucun accord inter-annotateurs n'est mesuré.
- **Import** : `paroles eval topics-import` refuse un export où un passage manque, est annoté deux fois ou porte un thème hors de la liste, puis écrit les deux moitiés et verrouille `test`.

## Usages

- **Prévus** : mesurer les thèmes attribués (`paroles eval topics`), régler le seuil et la marge sur `dev`, comparer avec et sans arbitrage par un LLM.
- **À éviter** :
  - régler quoi que ce soit sur `test` ;
  - en tirer une conclusion sur les sujets dont parle une personne : le jeu mesure un système, pas des personnes.

## Distribution et licence

- Publié dans le dépôt, sous `evals/datasets/topics_v1/`.
- Annotations sous **CC BY-SA 4.0** (ADR-0008). Les extraits de comptes rendus restent sous leur licence d'origine (**Licence Ouverte Etalab 2.0**).

## Maintenance

- La moitié `test` ne change jamais. Une liste de thèmes modifiée (définition, exemples, thème ajouté ou retiré) demande une nouvelle annotation, dans un nouveau dossier (`topics_v2`).
