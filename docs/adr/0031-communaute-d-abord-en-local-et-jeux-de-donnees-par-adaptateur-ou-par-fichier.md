# 0031. La communauté d'abord, testée en local ; jeux de données apportés par un adaptateur ou par un fichier

- Statut : proposed
- Date : 2026-12-16
- Décideur(s) : mainteneur
- Complète : ADR-0030 (ordre des étapes). Remplace en partie : ADR-0009 (« téléversement de fichier refusé » : précisé
  ci-dessous), ADR-0011 (import en masse réservé au mainteneur jusqu'à la V2).

## Contexte
ADR-0030 a fixé un produit sans LLM, testé en local, puis la mise en ligne, puis la V2 (la couche communautaire, S19 à
S25). Le mainteneur veut maintenant ouvrir la communauté **le plus tôt possible**, pour la tester en local en jouant
lui-même un contributeur. Le but du projet est une plateforme communautaire : n'importe qui ajoute des données dans
l'application (tweets, citations extraites d'articles, extraits de vidéos YouTube avec leur transcription et leur
horodatage, etc.), toujours avec une source vérifiable. N'importe qui doit aussi pouvoir apporter un **grand jeu de
données** (par exemple les données ouvertes du Sénat ou du Parlement européen), après l'avoir converti lui-même au format
`paroles.statement/1`.

Ce qui existe :
- la V2 est décrite (S19 à S25, `docs/05-roadmap.md`) : comptes, API de contribution, vérification automatique des
  textes et des médias, assistant d'extraction, interface, file de modération ; la politique de publication est fixée
  (ADR-0009 : la vérification étiquette, seule une contradiction empêche la publication) ;
- les tables des contributions, des vérifications et des utilisateurs existent depuis S01 ; l'import du mainteneur passe
  déjà par une contribution d'un robot (ADR-0011) ;
- rien ne décrit comment la communauté apporte un jeu de données entier.

Contraintes : aucun service payant pendant les tests (ADR-0030) ; la mise en ligne publique attend toujours la checklist
juridique, y compris ses points [V2] (statut d'hébergeur, licences des contributions, identification des contributeurs).

## Options envisagées
**Quand ouvrir la communauté**
1. Après la mise en ligne du MVP (plan précédent) : un produit public d'abord, mais la communauté, cœur du projet, est
   testée en dernier.
2. **Juste après S32, en local** : le parcours de contribution est éprouvé avant la mise en ligne, sur la machine du
   mainteneur.

**Jeux de données de la communauté**
1. **Un adaptateur proposé par une _pull request_** : le code de conversion est relu, testé sur des extraits, et
   l'import se rejoue depuis les fichiers d'origine. Exige de savoir programmer.
2. **Un fichier converti, déposé dans l'application** : accessible sans écrire de code ; mais un fichier ne dit pas
   comment il a été produit, et une erreur systématique peut toucher des milliers de lignes.
3. Les deux.

## Décision
- **La V2 passe juste après S32**, testée en local, le mainteneur jouant un contributeur. L'ouverture **publique** attend
  toujours la checklist juridique (points [MVP] et [V2]) et l'ADR d'authentification de S19.
- **Les deux voies pour les jeux de données (option 3)**, dans une nouvelle étape S37 :
  - **Voie A, adaptateur** : un adaptateur dans `adapters/sources/`, proposé par une _pull request_, avec sa fixture
    (court extrait, licence de la source dans le README de la fixture) et ses tests ; il produit des entrées
    `paroles.statement/1` et n'écrit jamais en base ; le mainteneur le lance (`paroles import … --as bot:<source>`).
  - **Voie B, fichier déposé** : un fichier JSON Lines au format `paroles.statement/1`, déposé par un compte qui a le
    rôle `importer` (donné par un administrateur, tant que la réputation de la V3 n'existe pas). Le fichier est validé en
    entier (même code que `paroles import`) et le rapport s'affiche ; un échantillon tiré au hasard passe la vérification
    automatique de S21 ; un modérateur accepte ou refuse le **lot entier** ; rien n'est public avant ; un lot accepté garde
    son contributeur et la licence déclarée, et se retire en entier. Limites plus basses que celles du mainteneur.
- **Téléversement** : la règle « aucun fichier téléversé » vise les médias et les pièces (audio, vidéo, captures, PDF) :
  elle reste. Seul un fichier au format d'entrée, par la voie B, est accepté.
- **Ce que les étapes deviennent** :
  - S33 (saisie à la main) est absorbée par l'interface de contribution (S24) : le mainteneur ajoute comme un
    contributeur ;
  - S34 (tweets) devient une partie de S21 : un tweet est vérifié par le point oEmbed de X (texte, compte, date) et son
    compte doit être un compte enregistré de la personne ; les comptes X des personnes restent ;
  - S22 (audio et vidéo) : la transcription automatique est payante (Voxtral) ; d'ici là, une contribution audio ou vidéo
    (texte transcrit par le contributeur, horodatage, lien) passe en `needs_review`, vérifiée par un modérateur à
    l'horodatage ; le serveur ne télécharge jamais depuis YouTube ;
  - S23 (assistant d'extraction dans un article) utilise un LLM : il vient avec la couche LLM ; d'ici là, le contributeur
    recopie la citation, et S21 vérifie qu'elle figure dans l'article ;
  - l'archivage Wayback de S21 est éteint par défaut en local (appel à un service extérieur).
- **Ordre** : S32 → S19 → S20 → S21 (avec les tweets) → S24 → S25 → S37 → S22 → S35 → S36 (refonte) → S08b → S17b,
  checklist juridique, S18 → couche LLM (S23 compris) → V3.

## Conséquences
- Positives :
  - le parcours qui fait le projet (contribuer, vérifier, modérer) est éprouvé avant toute mise en ligne ;
  - les jeux de données de la communauté passent par le même format, le même pipeline et la même modération que le
    reste ;
  - les adaptateurs proposés par la communauté restent reproductibles et relus.
- Négatives / dettes :
  - environ 60 h de V2 passent avant S08b et la mise en ligne : la démonstration publique recule d'autant ;
  - la voie B rend possible une erreur à grande échelle : seul l'échantillon est vérifié automatiquement, la relecture du
    lot repose sur un modérateur ;
  - ⚠️ compatibilité des licences des jeux de données apportés avec la licence de la base (ODbL) : point 16 de la
    checklist juridique ;
  - les contributions audio et vidéo dépendent d'une relecture humaine tant que la transcription n'est pas branchée.
- Suivi :
  - avant l'ouverture publique : ADR d'authentification, points [V2] de la checklist juridique ;
  - réviser la voie B (taille de l'échantillon, rôle `importer`) avec la réputation de la V3 ;
  - brancher la transcription automatique de S22 quand un coût sera accepté (Voxtral) ou un modèle local choisi ;
    la relecture humaine de S22 est faite le 2026-12-24 (ADR-0039).
