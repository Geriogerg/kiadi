# Guide d'annotation du jeu d'évaluation

Version 1 (S08, 7 décembre 2026). Résumé et principes : `docs/07-evaluation.md` §7.1. Procédure (Label Studio, passes, import) : `docs/ops/annotation.md`.

Ce guide vit : chaque cas difficile rencontré pendant l'annotation est ajouté à la **jurisprudence** (§ 6), avec un exemple **inventé** et une personne **fictive**. Aucun extrait réel ne doit être recopié ici.

## 1. Ce que vous voyez

Chaque tâche montre :

- **l'hypothèse** : une affirmation qu'un utilisateur aurait pu écrire sur une personne publique (« Personne X veut… »). Elle peut être fausse, caricaturale ou mal posée ;
- **le passage à juger** : quelques phrases prononcées par cette personne, mot pour mot ;
- **le contexte** : le passage qui précède et celui qui suit, seulement s'ils les touchent dans la source. S'il vient d'un autre orateur, il commence par son nom (« Personne B : … »). Quand un autre orateur non enregistré (souvent la présidence) a parlé entre les deux, il n'y a pas de contexte de ce côté : « (aucun) ». Ne supposez pas ce qui a été dit entre-temps ; si le passage ne se comprend pas sans cela, utilisez le drapeau `needs_context`.

Vous ne voyez pas quel système de recherche a proposé le passage, ni à quel rang : c'est voulu.

## 2. Règles générales

1. On juge **uniquement le passage et son contexte affiché**, jamais ce qu'on sait de la personne par ailleurs.
2. On juge la position **de la personne qui parle**, pas celle des gens qu'elle cite.
3. **En cas de doute, `nuancé`** plutôt qu'une étiquette forte. Une fausse étiquette forte (« va dans le sens » au lieu de « va contre », ou l'inverse) est l'erreur la plus grave.
4. Une note libre est toujours bienvenue sur un cas difficile : elle alimente la jurisprudence.

## 3. Pertinence (obligatoire)

| Valeur | Sens | Exemple fictif, hypothèse « Personne X veut créer des jardins partagés dans chaque quartier » |
|---|---|---|
| `2` | traite **directement** le sujet de l'hypothèse | « Je propose qu'un jardin partagé ouvre dans chaque quartier d'ici trois ans. » |
| `1` | **en rapport**, mais périphérique | « Nos espaces verts manquent d'entretien depuis des années. » |
| `0` | **hors sujet** | « Le budget des transports scolaires augmentera de 4 %. » |

La pertinence porte sur le **sujet**, pas sur le sens : un passage qui rejette nettement les jardins partagés est pertinent (`2`).

## 4. Position (seulement si la pertinence vaut 1 ou 2)

| Étiquette | Quand |
|---|---|
| `supports` : va dans le sens de l'hypothèse | la personne défend ce que dit l'hypothèse |
| `contradicts` : va contre | la personne défend le contraire, ou rejette ce que dit l'hypothèse |
| `nuanced` : nuancé | les deux à la fois, conditions, réserves, position intermédiaire, ou doute réel |
| `off_topic` : ne se prononce pas | le passage est pertinent mais ne permet pas de dire si la personne est pour ou contre ; ou l'hypothèse est trop vague pour être jugée (ajoutez une note) |

Exemples fictifs, même hypothèse :

- `supports` : « Chaque quartier aura son jardin partagé, c'est notre engagement. »
- `contradicts` : « Des jardins partagés partout ? Ce n'est pas la priorité, nous ne le ferons pas. »
- `nuanced` : « Je ne suis pas opposé aux jardins partagés, sous réserve que les habitants s'en occupent eux-mêmes. »
- `off_topic` : « La question des jardins partagés mérite un débat en commission. »

## 5. Drapeaux (facultatifs, plusieurs possibles)

| Drapeau | Quand |
|---|---|
| `reported_speech` | la personne **cite ou résume** quelqu'un d'autre (un adversaire, le gouvernement…). « Mes adversaires disent qu'il faut tout privatiser » ne va pas dans le sens de « X veut tout privatiser ». On étiquette selon la position **de la personne** ; si elle est indécidable : `nuanced` + `reported_speech`. |
| `irony_suspected` | le sens littéral pourrait être l'inverse du sens voulu. On étiquette selon le sens voulu **seulement si l'ironie est manifeste** dans le texte (marqueurs, contexte) ; sinon `nuanced` + `irony_suspected`. |
| `conditional` | la position dépend d'une condition (« si… alors », « à condition que »). |
| `question` | le passage est une question rhétorique. |
| `negation_scope` | une négation inverse ou brouille le sens (« je ne dis pas que nous ne le ferons pas »). |
| `needs_context` | impossible de trancher sans plus de contexte que celui affiché. |

## 6. Jurisprudence

Cas difficiles tranchés pendant l'annotation, du plus ancien au plus récent. Format : la date, l'hypothèse (fictive), le passage (fictif), la décision, la raison.

_Aucun cas pour l'instant._
