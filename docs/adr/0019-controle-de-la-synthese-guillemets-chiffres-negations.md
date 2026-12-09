# 0019. Contrôle de la synthèse : guillemets de toutes sortes, aucun chiffre hors citation, pas de citation coupée après une négation

- Statut : accepted
- Date : 2026-12-08
- Décideur(s) : mainteneur

Complète ADR-0010 (ce que le code vérifie dans la synthèse) et ADR-0018 (contrôle de la synthèse, S11).

## Contexte
Principe 2 de `CLAUDE.md` et ADR-0010 : la synthèse est écrite par le LLM à partir des seuls passages affichés, tout texte entre guillemets doit s'y trouver mot pour mot (vérifié par le code), et la conclusion chiffrée est calculée par le code, jamais par le LLM. Le contrôle (`backend/src/paroles/domain/summary.py`) vérifiait les renvois aux passages et les citations entre « », “ ”, „ “ et ‹ ›.

La revue du 8 décembre 2026 (`docs/reviews/2026-12-backend.md`, constat C-01, critique) a montré deux trous, reproduits sur le passage « Nous ne voterons pas ce texte, qui affaiblit les services publics. » :
- « Au total, la personne soutient à 100 % l'hypothèse. » était accepté : un verdict chiffré du LLM, que seule la règle 7 du prompt interdisait ;
- « Elle dit ‘je voterai ce texte avec enthousiasme’. » était accepté, comme la même phrase entre apostrophes droites : les guillemets simples étaient exclus du contrôle (exception écrite dans le code, dans aucun ADR), parce que « ’ » est aussi l'apostrophe française.

Autres cas acceptés relevés par la revue : un chiffre modifié hors guillemets (« de moitié » devenu « 40 % »), et « favorable à la retraite à 60 ans » coupé de « Je ne suis pas favorable… ». À l'inverse, « Elle affirme : « Nous ne voterons pas ce texte. » » était refusé : le point n'est pas dans le passage, qui continue par une virgule.

Aucun de ces cas n'a été observé sur un vrai modèle : au 8 décembre 2026, Mistral n'a jamais été appelé (pas de clé, étape R06). ⚠️ L'effet des nouvelles règles sur le taux de refus est donc inconnu.

Preuves : `backend/tests/unit/domain/test_summary.py` (tests de R02, dont `test_the_sentences_of_finding_c01_are_refused` et `test_the_faithful_sentence_of_finding_c01_is_accepted`, rouges sur le code d'avant R02, commit `5e66e17`) et la propriété `test_parsing_a_summary_never_raises_anything_but_a_refusal` (500 exemples, guillemets simples, CJK, ponctuation et chiffres compris).

## Options envisagées
1. **Statu quo, règles dans le prompt seulement** — rien à coder ; mais le principe 2 repose alors sur l'obéissance du modèle, ce qu'ADR-0010 exclut (« vérifié par le code »).
2. **Contrôle étendu, refus par défaut (retenue)** — toute marque de citation compte ; un chiffre hors citation vérifiée est refusé ; une citation qui suit une négation est refusée. Simple, vérifiable, sans dépendance ; mais plus de refus et de nouvelles tentatives, et des faux refus (une citation honnête après « plus » au sens de « davantage »).
3. **Relecture du sens par un second appel au LLM (juge)** — attraperait des déformations plus subtiles ; mais c'est encore le LLM qui décide, avec un coût et une latence doublés, et ce n'est ni déterministe ni testable comme une règle.
4. **Interdire toute citation dans la synthèse** — supprime le risque de fausse citation ; mais la synthèse perd ce qui la rend vérifiable d'un coup d'œil, les mots mêmes de la personne.

## Décision
Option 2, dans `domain/summary.py`, avec deux nouvelles raisons de refus (`SummaryRefusal`) expliquées au modèle dans `prompts/summary_v1.md` (version `summary_v1@89085673`, avant `summary_v1@97d21281`) :

1. **Guillemets.** Sont des guillemets, vérifiés mot pour mot comme « » : ‘ ’, ‚ ‘, ‛ ’, les apostrophes droite et courbe utilisées comme guillemets (« ' » et « ’ » se ferment l'une l'autre), ‟ ”, et les marques pleine chasse et CJC (「」, 『』, 〝〞〟, ＂, ＇, ｢｣, 《》, 〈〉) ainsi que ❛❜ et ❝❞. « ' » et « ’ » sont une **apostrophe** seulement entre une lettre ou un chiffre et une lettre, un chiffre ou un guillemet ouvrant (« d’un », « aujourd'hui », « d’« engagement » », « 1'500 ») ; partout ailleurs, un guillemet. Les marques qui ressemblent à des guillemets sans en être ici (primes ″ ‶ ‴ ‷, ˝, ˮ, ״, 〃, et toute autre ponctuation initiale ou finale Unicode, catégories Pi et Pf) font refuser la phrase (`unbalanced_quotes`) : une citation tapée entre elles échapperait au contrôle.
2. **Chiffres** (`number_outside_quote`). Un chiffre (tout caractère numérique Unicode, catégories Nd, Nl, No), un signe pour cent ou pour mille (% ‰ ‱ ％ ﹪) ou « pour cent » hors d'une citation fait refuser la phrase, même si le chiffre est dans le passage : un chiffre n'apparaît que dans les mots de la personne. Cela interdit aussi un nom de passage (« P1 ») dans le texte.
3. **Négation** (`quote_after_negation`). Une citation dont l'occurrence dans le passage suit directement un mot de négation (ne, n’, pas, plus, jamais, aucun, aucune, non, ni, rien, sans, guère, nullement ; séparés seulement par des espaces, une apostrophe ou des guillemets) est écartée ; si aucun autre passage cité ne la contient sans négation, la phrase est refusée. Liste plus longue que celle de la feuille de route : « sans augmenter les impôts » coupé en « augmenter les impôts » est la même déformation.
4. **Ponctuation finale.** Un point, une virgule, un point-virgule ou deux-points en fin de citation, absent du passage à cet endroit, est sorti des guillemets (placé après le guillemet fermant, sauf si une ponctuation y est déjà) : « Nous ne voterons pas ce texte. » s'affiche « Nous ne voterons pas ce texte ». Un « ? » ou un « ! » change le sens : il doit être celui de la personne.

Le refus suit ADR-0018 : une nouvelle tentative avec la raison, puis pas de synthèse.

## Conséquences
- Positives :
  - les trois phrases du constat C-01 sont traitées comme il faut (deux refusées, une acceptée) ;
  - plus aucun chiffre écrit par le LLM n'est affiché hors des mots de la personne : la seule conclusion chiffrée reste celle du code ;
  - la règle est déterministe, testée, et stable sur sa propre sortie (propriété).
- Négatives / dettes :
  - plus de refus : une paraphrase avec une date ou un nombre est refusée, et une citation honnête après « plus » (« davantage ») ou « non » aussi ; ⚠️ à mesurer au premier vrai appel (R06) ;
  - limites acceptées, que le code ne voit pas : une citation coupée **avant** une négation (« Je suis favorable » pris dans « Je suis favorable, mais pas maintenant ») ; un nombre écrit en lettres hors citation (« soixante ans ») ; les négations d'une autre langue que le français ; une seule occurrence regardée par passage (la première) ; une phrase sans guillemets peut toujours mal lire ses passages (risque déjà accepté par ADR-0010, les renvois permettent de vérifier) ;
  - le texte affiché peut différer d'un signe de ponctuation de celui du modèle (le point sorti des guillemets).
- Suivi (conditions pour réviser cette décision) :
  - si le taux de synthèses refusées après la nouvelle tentative dépasse un niveau gênant sur les mesures de R06 ou de S08b, revoir d'abord la règle des chiffres (par exemple, accepter un nombre présent tel quel dans un passage cité) ;
  - à l'ouverture internationale (S30), ajouter les négations de chaque langue.
