# 0025. Thèmes des passages : similarité aux centroïdes d'une taxonomie contrôlée, arbitrage LLM facultatif

- Statut : proposed
- Date : 2026-12-09
- Décideur(s) : mainteneur (étape S14 de la feuille de route)
- Précise : [ADR-0013](0013-index-vectoriel-un-modele-recherche-hybride.md) (un seul modèle de vecteurs),
  [ADR-0014](0014-jeu-evaluation-label-studio-jsonl-split-verrouille.md) (annotation, moitié verrouillée),
  [ADR-0017](0017-classement-de-la-position-classifieurs-cassettes-budget-et-seuils.md) (budget et registre des appels)

## Contexte

S14 ajoute la page d'une personne, avec les thèmes qu'elle a abordés et une chronologie filtrable par thème. Il faut
donc donner des thèmes aux passages. État au 9 décembre 2026, sur la base de développement :

- 5 083 passages publics de 29 personnes, tous avec un vecteur Qwen3-Embedding-0.6B ; les tables `topic` et
  `passage_topic` existaient (migration 0001) mais étaient vides ;
- aucun passage annoté par thème : l'annotation est prévue à S08b, avec celle du jeu `v1` ;
- un seul mainteneur, un budget LLM mensuel limité, et la règle « chaque appel payant demande un accord ».

Un thème sert à **retrouver** des prises de parole. Il n'entre ni dans la recherche par hypothèse, ni dans la
conclusion, ni dans la synthèse.

## Options envisagées

**D1. D'où viennent les thèmes**

1. **Une liste fixe écrite à la main** (`data/registry/topics.yaml`) : identifiant, nom, définition, 3 à 5 phrases
   d'exemple écrites pour la liste. Lisible, stable, explicable sur la page de méthodologie ; demande une relecture
   humaine et ne découvre rien seule.
2. Des groupes trouvés automatiquement (BERTopic) : découvre les sujets du corpus, mais les groupes changent à
   chaque import, n'ont pas de nom et ne se comparent pas d'une personne à l'autre.

**D2. Comment un passage reçoit un thème**

1. **Similarité aux centroïdes** : chaque thème a un centroïde (direction moyenne des vecteurs de sa définition et de
   ses exemples, calculés par le modèle de l'index) ; un passage a les thèmes dont le cosinus dépasse un seuil.
   Gratuit, rapide (les vecteurs des passages sont déjà en base), reproductible ; qualité inconnue sans annotation.
2. Un LLM pour chaque passage : sans doute plus juste, mais payant à chaque import et à chaque changement de la
   liste (5 083 appels aujourd'hui, bien plus avec les prochaines sources).
3. **La similarité, plus un LLM pour les seuls thèmes proches du seuil** (dans une marge) : le coût ne porte que sur
   les cas douteux. Le LLM ne répond que par des identifiants de thèmes parmi ceux qu'on lui propose.

**D3. Où se fait le calcul**

1. **En Python, sur les vecteurs lus en base** (`math.sumprod`) : 28 thèmes × 5 083 passages en une dizaine de
   secondes, aucune dépendance nouvelle.
2. En SQL avec pgvector (une table de centroïdes) : utile à grande échelle, mais une table et des requêtes de plus
   pour un calcul qui n'est pas sur le chemin d'une requête d'utilisateur.

**D4. Ce qui est gardé**

1. **L'étiquette avec sa méthode** : `passage_topic.method_version` renvoie à `topic_method`, qui dit la version de
   la liste, le modèle de vecteurs, le seuil, la marge et l'arbitre. Chaque passage garde la méthode qui l'a examiné
   (`passage.topics_examined_by`), qu'il ait reçu un thème ou non : la commande reprend où elle s'est arrêtée.
2. Seulement l'étiquette et un nom de version libre : impossible de dire plus tard ce que la version voulait dire.

## Décision

- **D1 : option 1.** BERTopic reste un carnet d'exploration (`notebooks/bertopic_exploration.ipynb`), hors de
  l'application, pour relire la liste.
- **D2 : option 3, l'arbitre éteint par défaut.** `paroles topics assign` étiquette par similarité ;
  `--arbitrate --budget-eur N` ajoute l'arbitre Mistral (`topics_v1.md`, sortie JSON stricte, dépense inscrite au
  registre des appels sous le motif `topics`). Aucun appel réel n'a été fait à S14.
- **D3 : option 1.**
- **D4 : option 1** (migration 0021). Les étiquettes sont des données dérivées : remplacées à chaque nouvelle
  méthode, supprimées avec leur passage.
- **Seuil 0,55 et marge 0,05, provisoires.** Sur les 5 083 passages, le meilleur cosinus d'un passage a pour médiane
  0,546 (5 % sous 0,45, 5 % au-dessus de 0,644). À 0,50, 79 % des passages reçoivent un thème, avec des erreurs
  nettes à la lecture juste sous ce seuil ; à 0,55, 47 % (2 402 passages, 2 736 étiquettes) ; à 0,60, 18 %.
  ⚠️ Ces chiffres décrivent des scores, pas une qualité : aucune mesure n'existe avant l'annotation.
- **La mesure est construite, pas encore faite** : `paroles eval topics-sample`, `topics-import` et `eval topics`
  (F1 micro et macro, par thème, intervalle par rééchantillonnage), jeu `topics_v1` de 200 passages en deux moitiés
  dont une verrouillée, borne « F1 micro ≥ 0,75 » dans `evals/thresholds.yaml`.

## Conséquences

- Positives :
  - étiqueter tout le corpus prend une dizaine de secondes et ne coûte rien ; changer une définition aussi ;
  - chaque étiquette est rattachée à une méthode décrite en base ;
  - la page d'une personne peut dire honnêtement comment les thèmes sont attribués (`/methodologie#themes`).
- Négatives / dettes :
  - ⚠️ **qualité non mesurée** : le critère « F1 micro ≥ 0,75 » de S14 n'est pas démontré ;
  - un seuil unique convient mal à tous les thèmes : « Institutions et vie démocratique » attire le vocabulaire de
    procédure d'un débat parlementaire (746 passages sur 5 083 à 0,55), et des groupes nets du corpus restent presque
    sans thème (accompagnants d'élèves en situation de handicap, violences faites aux femmes, sidérurgie), d'après le
    carnet BERTopic ;
  - la liste de 28 thèmes est un premier jet à relire ; la changer oblige à réannoter le jeu d'évaluation ;
  - un thème retiré de la liste garde sa ligne et ses étiquettes jusqu'à la prochaine exécution de
    `paroles topics assign`, qui met la liste à jour puis remplace les étiquettes ;
  - la revue du schéma (S14) note que la pagination de la chronologie relit l'index de la personne depuis le
    début à chaque page : sans effet aujourd'hui (514 prises de parole au plus par personne), à revoir vers
    50 000.
- Suivi (conditions pour réviser cette décision) :
  - S08b : annoter `topics_v1`, régler seuil et marge sur la moitié `dev`, mesurer avec et sans arbitre (payant,
    sur accord) ; si le F1 micro reste sous 0,75, essayer un seuil par thème ou des scores centrés par thème avant
    un LLM pour chaque passage ;
  - S17 : planifier `paroles topics assign` après chaque import ;
  - passer le calcul en SQL si le corpus dépasse le million de passages.
