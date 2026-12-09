# 0022. Plein texte : ni le nom de la personne ni les verbes de position dans la requête

- Statut : accepted
- Date : 2026-12-09
- Décideur(s) : mainteneur (étape R12 de la feuille de route)
- Amende : [ADR-0013](0013-index-vectoriel-un-modele-recherche-hybride.md), décision D3

## Contexte

ADR-0013 (D3) retient en plein texte les passages qui contiennent au moins la moitié des mots de la requête, mots
vides retirés. Sa preuve utilisait des requêtes sans nom. Les hypothèses que les utilisateurs écrivent, comme celles
de `evals/datasets/v1/hypotheses.jsonl`, commencent par le nom de la personne et un verbe de position : « Élise
Exemple veut interdire la corrida ». Les passages sont les mots de la personne : ils ne contiennent presque jamais
son nom, ni « veut », « soutient », « est contre ». Sur une hypothèse courte, ces trois mots sont plus de la moitié de
la requête : le plein texte ne trouve rien, et la recherche « hybride » se comporte comme les vecteurs seuls (constat
M-07 de [la relecture du backend](../reviews/2026-12-backend.md)).

Mesure avant le changement (`scripts/fulltext_misses.py`, lecture seule, base de développement : 1 948 interventions,
4 479 passages, 17 personnes ; les 78 hypothèses de v1 ont toutes une personne avec des passages) :
**60 hypothèses sur 78 sans aucun résultat plein texte** (`hybrid-rrf@1`).

## Options envisagées

1. **Retirer de la requête plein texte les noms de la personne et une courte liste de mots de position**, puis
   appliquer la règle de la moitié aux mots restants. Simple, sans dépendance ; la liste est versionnée.
   Inconvénient : une liste écrite à la main, en français ; un mot de la liste qui est aussi un mot du sujet
   (« contre » dans « la lutte contre la fraude ») n'est plus cherché en plein texte.
2. **Abaisser le seuil de la moitié** (un tiers, un mot) : ramène des résultats, mais aussi les mots fréquents des
   débats (« faut », « plus ») ; ADR-0013 a écarté « n'importe quel mot » pour cette raison.
3. **Extraire le sujet de l'hypothèse par un modèle** (LLM ou analyse syntaxique) : plus juste sur les tournures
   rares, mais un appel payant ou une dépendance lourde par recherche, et un résultat moins prévisible.

## Décision

Option 1.

- Les mots retirés sont ceux des noms de la personne : `attribution_names()` (nom affiché et alias vérifiés) et
  `search_aliases` (alias de Wikidata). Ces alias servent ici à la recherche seulement, jamais à l'attribution
  (CLAUDE.md). Chaque mot d'un nom est retiré où qu'il soit : « Exemple veut… » perd « Exemple ». La comparaison
  ignore la casse et les accents et porte sur des mots entiers.
- Les mots de position sont une liste courte (`STANCE_WORDS`, `domain/search.py`) : vouloir, souhaiter, soutenir,
  favorable, défavorable, opposé, contre, penser, trouver, estimer, croire, considérer, prêt, accepter, refuser,
  pourrait, partisan, hostile, dans les formes des hypothèses de v1. « est », « serait », « pour », « ne », « pas »
  sont déjà des mots vides.
- La règle de la moitié s'applique aux mots restants. Une requête qui n'a plus aucun mot ne trouve rien en plein
  texte (la recherche vectorielle, inchangée, la sert seule).
- Le retrait se fait dans l'adaptateur du plein texte (`SqlLexicalIndex.search`), qui lit les noms de la personne : la
  recherche par affirmation, `paroles search`, l'évaluation et le pool d'annotation font tous la même requête.
- `RETRIEVAL_VERSION` passe à `hybrid-rrf@2` : la méthode des recherches enregistrées change, les anciennes se
  relisent sous leur méthode.

Mesure après le changement (même script, même base, `hybrid-rrf@2`) :

| Hypothèses de v1 sans résultat plein texte | `hybrid-rrf@1` | `hybrid-rrf@2` |
|---|---|---|
| Toutes (78) | 60 | 22 |
| Attendues dans le corpus (64) | 47 | 12 |
| Écrites pour ne pas y être (`expected_in_corpus: false`, 14) | 13 | 10 |

Après la reconstruction de la base (R09, 9 décembre 2026, 5 083 passages au lieu de 4 479), les chiffres de
`hybrid-rrf@2` ne changent pas : 22 sur 78, les mêmes hypothèses, dont 12 des 64 attendues.

Le critère de R12 (« moins de 20 sur 78 ») n'est pas atteint au sens strict : il en reste 22. Mais 10 d'entre elles
sont des hypothèses écrites pour ne pas être dans le corpus, pour lesquelles ne rien trouver est la bonne réponse
(v1-043, « … est contre le nucléaire », ne trouvait avant que par le nom et « contre »). Parmi les 64 attendues, 12
restent sans résultat : des requêtes de 6 à 10 mots de sujet dont aucun passage de cette petite base ne contient la
moitié. La liste n'a pas été allongée pour atteindre le chiffre : ce serait régler la recherche sur le jeu
d'évaluation. Décision du mainteneur (9 décembre 2026) : le critère se compte sur les hypothèses attendues dans le
corpus, 12 sur 64 ; il est atteint. La règle de la moitié sera réglée sur le split `dev` quand il existera (suivi
d'ADR-0013), jamais sur le jeu d'évaluation entier.

Les tests de qualité avec les vrais modèles (`tests/integration/test_search_quality.py`, marqueur `ml`, lancés en
local) passent tous sous `hybrid-rrf@2` : Qwen3 et BGE-M3, avec et sans reranker.

## Conséquences

- Positives :
  - Le plein texte contribue à nouveau sur des hypothèses écrites comme celles des utilisateurs.
  - Aucune dépendance, aucun appel payant, une liste lisible et versionnée.
- Négatives / dettes :
  - Un mot de la liste qui porte le sujet n'est plus cherché en plein texte (« contre », « refus » n'y est pas mais
    « refuse » oui) ; les vecteurs gardent le sens entier de l'hypothèse.
  - Un prénom commun dans un nom (« Marine », « Pierre ») n'est plus cherché pour cette personne, même s'il désigne
    autre chose (« la Marine nationale » dans une hypothèse sur Marine Le Pen).
  - La liste est en français, comme la configuration `paroles_fr` du plein texte.
  - `scripts/explain_search.py` appelle `lexical_query` directement, sans ce retrait : ses temps restent ceux de
    requêtes plus longues.
- Suivi (conditions pour réviser cette décision) :
  - S08b : comparer le plein texte seul avant et après sur le split `dev` (rappel@20), jamais sur `test`.
  - Ajouter un mot à la liste seulement sur des hypothèses du split `dev` ou de nouvelles hypothèses, et monter
    `RETRIEVAL_VERSION`.
