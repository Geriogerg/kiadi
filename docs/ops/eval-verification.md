# Mesurer la vérification des citations (S21)

Procédure pour mesurer la vérification automatique d'une contribution : les mots proposés sont-ils, tels quels, ceux
de la personne sur la page donnée en source ? Décisions : ADR-0034 (points 2 et 20). Le jeu :
`evals/datasets/verification_text_v1/` et sa fiche `DATASHEET.md`. Les commandes `paroles` se lancent depuis
`backend/`. La mesure n'appelle ni le réseau, ni la base, ni aucun service payant : elle dure moins d'une seconde.

## 1. Le jeu

- 33 pages inventées (articles, abonnés, brèves, murs de cookies, applications JavaScript, pages anti-robot,
  entretiens, tribunes, directs, textes officiels, comptes rendus, tweets), écrites **avant** le code de vérification,
  par des auteurs qui ne le voyaient pas.
- 288 cas écrits, chacun avec sa catégorie, qui fixe le résultat attendu (`pass`, `review`, `fail`, `error`) et son
  rôle dans les chiffres ; 288 cas générés (un mot changé, une négation, un nombre, un mot retiré : générateur
  `mutations/1`).
- Deux moitiés, page par page : `dev.jsonl` (16 pages) pour régler, `test.jsonl` (17 pages, **verrouillée** par
  `LOCK.json`) pour la mesure finale.

Le découpage est déjà fait et ne se refait pas :

```sh
uv run paroles eval verification-split --dataset ../evals/datasets/verification_text_v1
```

Changer une page, un cas ou le générateur, c'est une nouvelle version du jeu (`verification_text_v2`), jamais une
modification de `test.jsonl`.

## 2. Mesurer sur dev

```sh
uv run paroles eval verification --config ../evals/configs/verification/verbatim.yaml \
  --dataset ../evals/datasets/verification_text_v1 --split dev
```

Le rapport donne, avec leur intervalle de Wilson à 95 % :

| Chiffre | Sur quels cas | Ce qu'il dit |
|---|---|---|
| `false_positive_rate` | ce qui n'est pas les mots de la personne tels quels | part de ces cas qui passent : **le chiffre de sécurité** |
| `false_positive_rate_written` | les mêmes, écrits à la main | les cas générés (un mot changé, une négation…) ne sont jamais une suite de mots de leur page et ne peuvent pas passer : ce chiffre-ci, avec sa borne haute, dit ce que le jeu prouve vraiment |
| `in_scope_recall` | les vraies citations sous une forme acceptée | part qui passe |
| `recall` | toutes les vraies citations | part qui passe (les autres vont en relecture) |
| `review_share` | tous les cas | part envoyée en relecture |
| `agreement` | tous les cas | part dont le résultat est celui attendu |

Puis les résultats de chaque catégorie, et le nombre de cas **montrés à tort** : les faux positifs plus les limites
connues qui passent (les mots d'un autre orateur sur la page, une traduction entre guillemets), chacun nommé.

Le run est écrit dans `evals/results/<date>_<révision>_verification_text_v1-dev_verbatim.json`, avec chaque cas dont le
résultat n'est pas celui attendu et le code qui dit pourquoi (`misses`) ; `LEADERBOARD.md` est régénéré (tableau
« Vérification »). Les bornes de `evals/thresholds.yaml` sont vérifiées et leur respect affiché :

- `false_positive_rate` au plus 0,01 ;
- `in_scope_recall` au moins 0,90.

Un test de la CI (`backend/tests/unit/test_verification_gate.py`) les tient sur dev à chaque changement, et refuse en
plus tout faux positif.

## 3. Régler, sur dev seulement

- Lire les `misses` du run : la catégorie, le résultat attendu, le résultat obtenu, le code.
- Corriger la règle, jamais le cas : une phrase précise ajoutée pour une seule page de dev est un réglage sur mesure.
  Écrire d'abord un test unitaire avec une formulation à soi (`tests/unit/domain/test_quote_match.py`,
  `tests/unit/test_text_extraction.py`), puis la règle générale.
- Un changement qui peut changer un résultat relève la version de la méthode (`METHOD_VERSION` de
  `domain/quote_match.py`, gardée avec chaque contrôle).
- **Ne jamais ouvrir** `test.jsonl`, ni les pages de la moitié test (`LOCK.json`, `test_pages`).

Ce que les premiers runs ont corrigé (17 décembre 2026) :

- une application JavaScript dont l'avis disait « Vous devez activer JavaScript » allait en relecture au lieu d'une
  erreur ; la règle accepte maintenant toute forme de la demande ;
- la relecture du run (agent `ml-evaluator`) a trouvé ce que le jeu ne contient pas : un signe ou un symbole changé
  passait (-5 % pour 5 %, 2 % pour 2 €), et le texte gardé perdait un % final ou un signe initial. Les nombres, leurs
  signes et les symboles sont maintenant des mots (méthode `verbatim/2`) ; une question rendue en affirmation va en
  relecture (`final_mark`), comme des mots trouvés seulement sans leurs accents (`accents`). Ces cas sont dans les
  tests unitaires ; le jeu ne les a pas (une prochaine version du jeu devrait en générer).

## 4. Mesurer sur test, une seule fois

À la fin de S21, après le dernier réglage, une seule fois :

```sh
uv run paroles eval verification --config ../evals/configs/verification/verbatim.yaml \
  --dataset ../evals/datasets/verification_text_v1 --split test
```

La commande refuse si `test.jsonl` ne correspond plus à `LOCK.json`. Le résultat est commité tel quel, qu'il tienne
les bornes ou non ; un écart avec dev s'écrit dans l'ADR-0034 et dans la méthodologie. Un réglage fait après cette
mesure demande une nouvelle version du jeu.

## 5. Limites

- Pages synthétiques : la mesure sur de vraies pages vient avec S08b.
- Une vérification mot pour mot ne sait pas qui parle : les mots d'un autre orateur cité entre guillemets sur la
  même page, ou une traduction, passent. Ils sont comptés à part (« montrés à tort »), jamais dans les bornes.
- Avec environ 180 cas « pas ses mots » par moitié, aucun faux positif donne une borne haute de l'intervalle autour
  de 0,02 ; parmi eux, 44 seulement sont écrits à la main (borne haute autour de 0,08). La borne de 0,01 porte sur la
  valeur, pas sur l'intervalle : un faux positif la tient, deux la dépassent. Un test refuse en plus tout faux
  positif sur dev.
- Un tweet qui cite quelqu'un d'autre entre guillemets ne passe plus : des mots pris dans ses guillemets, de toute
  forme, vont en relecture (`quoted_in_tweet`, méthode `verbatim/3` puis `verbatim/4`, trouvé par les relectures des
  parties e et f de S21). Des mots recopiés sans guillemets (après un tiret de dialogue, après « X : ») passent
  toujours. Aucun tweet de dev n'a de guillemets : dev ne mesure pas cette règle (le jeu suivant devrait en avoir).
