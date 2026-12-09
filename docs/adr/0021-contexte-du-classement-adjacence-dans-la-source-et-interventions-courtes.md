# 0021. Contexte du classement : adjacence dans la source, interventions courtes écartées

- Statut : accepted
- Date : 2026-12-09
- Décideur(s) : mainteneur (étape R11 de la feuille de route)

## Contexte

Le classifieur de position (S10, ADR-0017) et l'annotateur du jeu d'évaluation (S08) lisent, autour du passage à
juger, un passage avant et un passage après (`application/passage_context.py`). Dans une même intervention, ce sont
ses passages voisins. Au bord d'une intervention, `context_of` prenait le passage enregistré **le plus proche** dans la
séance, à n'importe quelle distance, parmi les seules personnes du registre (constat M-05 de
[la relecture du backend](../reviews/2026-12-backend.md)). Les ministres, les autres députés et la présidence ne sont
pas enregistrés : le « voisin » pouvait être à plusieurs tours de parole, présenté au modèle comme ce qui précède.

La même relecture compte les interventions très courtes. Mesuré ici sur l'archive de la 17ᵉ législature avec
l'adaptateur `an-syceron` v6 (R09), toute personne nommée comptée comme enregistrée :

| Mesure (script de travail, non versionné) | Valeur |
|---|---|
| Interventions | 83 959 |
| dont moins de 10 mots | 9 279 (11,1 %) |
| « Défavorable. » / « Même avis. » / « Avis défavorable. » | 2 554 / 2 223 / 1 224 |
| Interventions sans repère temporel (`locator`) | 671 |
| Changements d'orateur dont les deux paragraphes ont le même `stime` | 27 sur 170 812 |
| Interventions qui touchent l'intervention précédente (fin de l'une = début de l'autre) | 257 sur 83 288 |
| dont vraiment consécutives dans le XML (aucun paragraphe entre elles) | 251 ; 6 faux positifs (même `stime`) |

Une intervention de moins de 10 mots (« Défavorable. ») tient son sens d'un amendement que ni le passage ni son
contexte ne donnent : la classer revient à deviner.

## Options envisagées

**Règle d'adjacence**

1. **Adjacence par le repère temporel** : l'intervention B suit A sans rien entre elles quand `A.end_ms = B.start_ms`
   dans la même source. L'adaptateur fixe la fin d'une intervention au `stime` du paragraphe qui la termine : si ce
   paragraphe ouvre B, les deux valeurs sont égales ; si c'est la présidence ou un orateur non enregistré, le début de
   B vient plus tard. Pas de migration, pas de changement du format d'entrée. Les interruptions et didascalies, que
   l'adaptateur saute à l'intérieur d'une intervention, ne séparent pas. Faux positifs : un paragraphe intercalé qui a
   le même `stime` que B (6 cas mesurés sur 257). Une intervention sans repère n'a pas de contexte au bord.
2. **Adjacence enregistrée explicitement** : l'entrée porterait l'identifiant du paragraphe qui précède
   (`provenance.previous_record_id`), stocké dans une nouvelle colonne. Exact, mais change `paroles.statement/1`
   (docs/11), demande une migration et une reconstruction pour 6 cas sur 83 959.
3. **Garder le plus proche, sous une distance maximale en temps** : simple, mais ne dit pas ce qui est entre les deux ;
   une réponse de ministre de 20 secondes passerait inaperçue.

**Interventions courtes**

1. **Écarter de la recherche par affirmation les interventions de moins de N mots**, N réglable
   (`PAROLES_CLAIM_MIN_STATEMENT_WORDS`, 10 par défaut), enregistré dans la méthode (`MethodVersion`). Les pages
   d'intervention et la recherche de passages hors affirmation ne changent pas.
2. **Les classer quand même avec un drapeau « hors contexte »** : coûte un appel payant par passage pour une étiquette
   qui serait presque toujours `insufficient` ou fausse.
3. **Les écarter dès l'import** : perte de données sources ; une intervention courte reste une parole vérifiable,
   affichée sur sa page.

## Décision

- **Adjacence par le repère temporel (option 1).** Au bord d'une intervention, le contexte est le dernier passage de
  l'intervention dont la fin est exactement le début de celle-ci (et, après, le premier passage de celle qui commence
  à sa fin), dans la même source, **seulement** s'il est cherchable et d'une personne active. Sinon, aucun contexte :
  on ne va jamais chercher plus loin, ni derrière une intervention masquée. Deux interventions candidates à la même
  place : aucun contexte. À l'intérieur d'une intervention, rien ne change (passages voisins).
  `PassageRepository.adjacent_to` porte la règle ; `context_of` (le plus proche) reste pour la page d'intervention, qui
  montre des interventions proches et ne les présente pas au modèle.
- **La règle a une version** : `CONTEXT_RULE = "adjacent-in-source@1"` (`domain/stance.py`) entre dans la recette du
  prompt de position : `prompt_version` change, aucun jugement mis en cache sous l'ancienne règle n'est réutilisé.
  Le modèle NLI ne lit pas de contexte : sa version ne change pas.
- **Interventions de moins de 10 mots écartées de la recherche par affirmation (option 1).** Un mot est une suite de
  caractères sans espace, espaces insécables comprises, comme le segmenteur les compte (`str.split`). Le compte se
  lit **sur la ligne du passage**, sans jointure : une intervention de moins de `MIN_WORDS` (60) mots n'est jamais
  coupée, donc son passage unique porte tous ses mots, et un passage qui a un voisin vient d'une intervention plus
  longue. Le filtre commun des deux recherches (`adapters/db/search.py`) garde un passage qui a un voisin, ou dont le
  texte a au moins N mots (`regexp_count`). C'est exact pour N ≤ 60 : le seuil est borné à 60 (réglage et
  `SearchFilters`). Une première version comptait les mots de l'intervention par une jointure : PostgreSQL comptait
  alors les mots de toutes les interventions à chaque recherche (recherche par vecteurs de 0,7 à 138 ms en médiane
  sur la base de développement de 1 948 interventions ; 3,7 ms avec le compte sur le passage). Le seuil est
  `SearchFilters.min_statement_words` pour la requête et `MethodVersion.min_statement_words` pour la méthode ; les
  filtres enregistrés avec une recherche restent ceux de l'utilisateur. Une méthode enregistrée avant R11 se relit
  avec 0.
- **Le pool d'annotation lit le contexte par le même code** (`passage_context`) : l'annotateur et le classifieur voient
  la même chose, absence de contexte comprise. Le pool garde ses filtres : il n'écarte pas les interventions courtes
  (voir suivi).

## Conséquences

- Positives :
  - Le modèle ne reçoit plus comme « ce qui précède » une parole tenue plusieurs tours plus tôt.
  - « Défavorable. », « Même avis. » ne sortent plus d'une recherche par affirmation ; le budget n'est plus dépensé
    à les classer.
  - Aucune migration, aucun changement du format d'entrée.
- Négatives / dettes :
  - **Au bord d'une intervention, le contexte disparaît presque toujours** : la présidence donne la parole entre deux
    orateurs, et seules 251 interventions sur 83 288 touchent la précédente. Le contexte vient désormais surtout des
    passages voisins dans une longue intervention. Une réponse à un ministre se lit sans la question du ministre.
  - 6 faux positifs mesurés (un paragraphe intercalé au même `stime`) : leur contexte est l'intervention d'avant alors
    qu'un paragraphe les sépare.
  - Les 671 interventions sans repère temporel n'ont aucun contexte de bord.
  - Le seuil ne peut pas dépasser 60 mots sans changer la façon de le lire (il faudrait alors le nombre de mots de
    l'intervention recopié sur chaque passage, par une migration).
  - `\s` de PostgreSQL ne compte pas les espaces insécables comme des séparateurs : la classe de caractères les
    ajoute (U+00A0, U+202F, U+2007, U+2009). Les autres espaces Unicode rares restent un écart possible d'un mot avec
    `str.split()`.
- Suivi (conditions pour réviser cette décision) :
  - **`context_turn`, à faire dans une étape ultérieure** : garder, pour chaque intervention, le texte du tour de parole
    qui la précède dans la source, quel qu'en soit l'orateur (présidence, ministre, député non enregistré), avec son
    nom tel que le compte rendu l'écrit. Il faudrait : un champ facultatif de l'entrée (`context.previous_turn` :
    orateur, texte, identifiant de paragraphe) produit par l'adaptateur ; une colonne ou une table liée à
    `statement`, montrée comme contexte et jamais comme citation (principe 1 : ce ne sont pas les mots de la
    personne) ; une nouvelle valeur de `CONTEXT_RULE` ; une reconstruction de la base. La question de droit est
    simple pour l'Assemblée (Etalab 2.0), à revoir pour d'autres sources.
  - Si l'évaluation du classement (S08b) montre que les passages sans contexte sont nettement moins bien classés,
    avancer `context_turn`.
  - Le pool d'annotation devrait écarter les interventions courtes comme la recherche, pour ne pas faire annoter ce
    qui ne sera jamais classé : à décider à la prochaine construction du pool (aucun pool n'est encore construit pour
    `v1`).
  - Le seuil de 10 mots est un jugement (les formules d'avis vont jusqu'à 9 mots, par exemple « Demande de retrait ;
    à défaut, avis défavorable. ») ; à revoir sur les erreurs du jeu d'évaluation, jamais sur le split de test.
