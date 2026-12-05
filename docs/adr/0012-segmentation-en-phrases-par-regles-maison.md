# 0012. Segmentation en phrases par règles maison plutôt que spaCy ou pysbd (S06)

- Statut : proposed
- Date : 2026-12-05
- Décideur(s) : mainteneur

## Contexte
L'étape S06 découpe chaque déclaration en **passages**, l'unité de recherche : des groupes de phrases de 60 à 180 mots, jamais plus de 250 (`docs/05-roadmap.md`, S06). Un passage coupe entre deux phrases : il faut donc d'abord trouver les fins de phrase. Contraintes :

- **Paroles exactes** (principe 1) : un passage est une tranche exacte du texte de la déclaration (`char_start`, `char_end`). Le découpeur doit rendre des positions de caractères et ne rien réécrire (ni espaces, ni guillemets).
- **Typographie des comptes rendus de l'Assemblée** : espaces insécables avant `?`, `!`, `:` et `»` ; incises entre tirets avec leur propre ponctuation (« Notre pays – dois-je le rappeler ? – reste… ») ; civilités suivies d'une espace insécable (`M.`, `MM.`, `Mme`) ; abréviations (`art.`, `janv.`, `cf. p. 12`) ; citations entre guillemets ; points de suspension.
- **Architecture** : la segmentation est une règle métier pure, dans `domain` (ADR-0001), qui n'importe rien d'interne ni de lourd. Elle doit être déterministe et versionnée : `SEGMENTER_VERSION` est stocké sur chaque passage pour savoir quels passages refaire quand les règles changent.
- **Outillage** : Python 3.13, `filterwarnings = error` dans pytest, pas de dépendance sans justification (CLAUDE.md, règle 3), exploitation par une seule personne.

Preuves :
- `backend/tests/fixtures/sentences/sentences_fr.txt` : 50 cas difficiles, phrases synthétiques et personnes fictives.
- `scripts/compare_sentence_splitters.py` : comparaison reproductible. spaCy et pysbd n'y sont installés que le temps de l'exécution (`uv run --with`) ; la commande est en tête du fichier. Mesures du 2026-12-05 sur la machine du mainteneur (les vitesses varient d'une exécution à l'autre ; seul l'ordre de grandeur compte) :

| Découpeur | Cas exacts | Précision | Rappel | Mots/s |
|---|---|---|---|---|
| Règles maison (`paroles.domain.sentences`) | 50/50 | 1,000 | 1,000 | ≈ 4 400 000 |
| spaCy `fr_core_news_sm` 3.8.0 (analyseur syntaxique) | 35/50 | 0,725 | 0,962 | ≈ 19 000 |
| spaCy `sentencizer` (règles) | 37/50 | 0,828 | 0,923 | ≈ 125 000 |
| pysbd 0.3.4 (`fr`) | 37/50 | 0,855 | 0,904 | ≈ 70 000 |

- **Biais du jeu de 50 cas** : les règles maison ont été écrites après lecture de ces cas. Leur score de 50/50 n'est donc pas une mesure sur des données inédites. Pour le corriger, le même script compare les règles maison et pysbd sur les données réelles : les 1 948 déclarations du jeu de départ (17ᵉ législature, adaptateur v4, dont la v5 ne change pas le texte ; mêmes chiffres avec les v2 et v3), soit 18 910 fins de phrase trouvées par les règles maison.
  - **241 fins trouvées seulement par les règles maison.** Sur un échantillon systématique de 25 (une sur dix), les 25 sont de vraies fins de phrase : après des points de suspension, après un guillemet fermant, ou à l'intérieur d'une citation.
  - **79 fins trouvées seulement par pysbd**, toutes lues une à une. 76 sont des erreurs de pysbd :
    - 50 coupures dans une incise entre tirets ;
    - 9 après `MM.` ;
    - 14 au milieu d'une suite de ponctuation (`..`, `!.`, `,.…`) ;
    - 2 dans l'écriture inclusive (« Étudiant.e.s ») ;
    - 1 entre `?` et `:`.

    Les 3 autres sont du côté des règles maison :
    - 1 vrai oubli : `!` collé au mot suivant, sans espace, dans la source ;
    - 2 phrases qui commencent par une minuscule. Elles restent liées à la précédente, par choix.
  - Cette comparaison a aussi révélé trois vrais oublis des règles maison, corrigés avant cette décision (commit `0800f7f`, test B5) : « il en a. Il », « Moody’s. D’abord » et « le groupe DR. C’était ».

## Options envisagées
1. **spaCy `fr_core_news_sm` (analyseur syntaxique)**
   - Avantages : modèle entraîné, connu, multilingue (un modèle par langue).
   - Inconvénients :
     - le moins bon sur les cas (35/50, précision 0,725) : il coupe dans les incises et après les civilités ;
     - environ 230 fois plus lent que les règles maison ;
     - dépendance lourde : environ 46 paquets et 96 Mo d'environnement, mesurés le 2026-12-05 avec `uv run --with spacy` ;
     - le modèle se télécharge depuis GitHub et non PyPI, ce qui complique le verrouillage dans `uv.lock` ;
     - le résultat dépend de la version du modèle ;
     - rien de cela n'a sa place dans `domain`.
2. **spaCy `sentencizer`**
   - Avantages : rapide, sans modèle.
   - Inconvénients :
     - simple découpe sur la ponctuation : il ne connaît ni les abréviations ni les civilités (37/50) ;
     - il apporte toute la dépendance spaCy pour une règle qui tient en quelques lignes.
3. **pysbd 0.3.4**
   - Avantages : bibliothèque de règles dédiée, prend en charge le français, légère.
   - Inconvénients :
     - 37/50 sur les cas ;
     - sur les données réelles, 76 coupures fausses pour 79 fins qu'il trouve seul (incises, `MM.`, suites de ponctuation) ;
     - il émet des `SyntaxWarning` à l'import sous Python 3.13, que `filterwarnings = error` change en erreurs (constaté : le script doit les faire taire) ;
     - projet peu actif. ⚠️ Dernière version publiée en 2021 d'après PyPI ; non revérifié le 2026-12-05.
4. **Règles maison, bibliothèque standard seulement** (`backend/src/paroles/domain/sentences.py`)
   - Avantages :
     - 50/50 sur les cas, et sur les données réelles moins d'erreurs que pysbd (voir Contexte) ;
     - aucune dépendance ;
     - déterministe ;
     - rend des positions de caractères ;
     - très rapide : le jeu de départ entier se découpe en environ une seconde ;
     - testé par les 50 cas, la typographie de l'Assemblée et une propriété hypothesis (les phrases couvrent le texte, dans l'ordre, sans perdre autre chose que des espaces).
   - Inconvénients :
     - règles à maintenir à la main ;
     - français seulement ;
     - le score sur les 50 cas est biaisé (voir Contexte).

## Décision
Option 4 : des **règles maison** dans `paroles.domain.sentences`. Une fin de ligne termine toujours la phrase. Sinon, une phrase se termine après `.`, `!`, `?`, `…` ou `...`, suivis éventuellement d'un guillemet ou d'une parenthèse fermants, si le mot suivant commence par une majuscule ou un chiffre (éventuellement après un guillemet ouvrant).

Un point seul ne termine pas la phrase :
- après une abréviation connue (`M.`, `MM.`, `Mme`, `p.`, `janv.`…) ;
- après `art.`, `arts.` ou `vol.`, qui sont aussi des mots courants (« l'art », « le vol »), seulement devant un nombre : des chiffres, une référence de code (« art. L. 218-2 », « art. LO 135 ») ou un chiffre romain (« art. IV », « art. Ier », « vol. II ») ;
- après une majuscule isolée (une initiale : « J. Martinel », « L. 218-2 »).

Une abréviation écrite en capitales est un sigle (« le groupe DR. »), sauf `MM.`. Une phrase entre parenthèses reste avec la précédente.

Le regroupement en passages (`paroles.domain.segmentation`) suit la feuille de route : 60 à 180 mots, jamais plus de 250. Une phrase s'ajoute au passage tant qu'il reste sous 180 mots ; un passage de moins de 60 mots prend quand même la phrase suivante, dans la limite de 250. Le dernier passage, s'il a moins de 60 mots, rejoint le précédent quand les deux restent sous 250 mots. Une phrase de plus de 180 mots est d'abord coupée près d'un partage égal : à une marque de proposition (d'abord `;` ou `:`, sinon `,` ou un tiret) dans les 40 mots qui précèdent, sinon entre deux mots.

Toute modification des règles qui change des coupures fait monter `SEGMENTER_VERSION` (aujourd'hui `"1"`) ; `paroles segment` redécoupe alors les passages des versions antérieures. La version 1 désigne les règles à la fin de S06, corrections des deux revues comprises ; elles ne coupent aucun passage du jeu de départ autrement que les règles avec lesquelles la base de développement a été découpée.

Sur le jeu de départ (adaptateurs v4 et v5, même texte), le résultat est de 4 479 passages : 146 mots en moyenne, médiane 162, maximum 236. Les 256 passages de moins de 60 mots sont les 256 déclarations de moins de 60 mots. C'est une propriété de ces données, pas une garantie : un dernier passage court reste seul quand le joindre au précédent dépasserait 250 mots.

## Conséquences
- Positives :
  - aucune dépendance nouvelle ;
  - la segmentation reste dans `domain`, pure et déterministe ;
  - les passages sont des tranches exactes du texte ;
  - un changement de règles se rattrape par `SEGMENTER_VERSION` et `paroles segment` ;
  - la comparaison est reproductible par un script versionné.
- Négatives / dettes :
  - **Limites connues** :
    - une majuscule isolée devant un point passe pour une initiale. « livret A. C’est… » et « plan B. Notre… » ne sont pas coupés (5 cas dans le jeu de départ ; pysbd ne les coupe pas non plus), alors que « Franklin D. Roosevelt » et « article R. 226-2 » ont besoin de cette règle ;
    - « sept » et « me » ne sont pas traités comme des abréviations, car ce sont aussi des mots courants ;
    - après `art.` ou `vol.`, un chiffre romain écrit avec `M` ou `D`, ou suivi d'un point (« vol. II. »), ne compte pas comme un nombre : « œuvre d'art. M. Exemple… » et « vol. D'abord… » doivent rester coupés ;
    - un `!` collé au mot suivant ne coupe pas ;
    - une phrase qui commence par une minuscule reste liée à la précédente.
  - Une fin de phrase manquée coûte peu : le passage coupe à la fin de phrase voisine.
  - **Français seulement** : une déclaration dans une autre langue (principe 5) demandera ses propres règles ou une bibliothèque, par une nouvelle décision.
  - Le jeu de 50 cas a servi à écrire les règles : ce n'est pas un jeu de test indépendant.
- Suivi (conditions pour réviser cette décision) :
  - l'arrivée d'une langue autre que le français ;
  - un échantillon annoté indépendant (fins de phrase tirées au hasard dans des comptes rendus jamais lus) qui donnerait une précision ou un rappel inférieur à 0,98 (⚠️ seuil proposé, pas encore mesuré) ;
  - des erreurs de passage visibles dans les évaluations de recherche (S08, S09) ;
  - chaque nouvelle règle commence par un cas dans `sentences_fr.txt` ou dans `test_sentences.py`, et fait monter `SEGMENTER_VERSION` si des coupures changent.
