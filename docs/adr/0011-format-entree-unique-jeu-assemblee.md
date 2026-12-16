# 0011. Format d'entrée unique des données, jeu de départ Assemblée nationale, import réservé au mainteneur

- Statut : accepted (en partie remplacé par ADR-0030 : tweets saisis par leur adresse et autres législatures de l'Assemblée nationale avant la mise en ligne ; et par ADR-0031 : jeux de données de la communauté par un adaptateur ou par un fichier, S37)
- Date : 2026-12-02
- Décideur(s) : mainteneur

## Contexte
La phase 1 de la feuille de route prévoyait d'abord plusieurs importeurs : vie-publique.fr (S03), les comptes rendus de l'Assemblée nationale (S04), puis un pipeline audio (S05). Trois constats changent la priorité :

1. **vie-publique.fr ne fournit pas les textes en données ouvertes.** Le fichier `vp_discours.json` de la DILA est décrit par sa propre spécification (V1 du 10/11/2025, `Specifications-datagouv-referentiel-discours_V1`) comme un fichier de **métadonnées** : titre, date, intervenants, thèmes et un lien `url` vers le « discours complet » sur le site. Le site répond aux clients automatisés par une page anti-robots. S03, tel qu'écrit, n'est pas réalisable sans un accès accordé par la DILA. ⚠️ Constaté le 2026-12-02 sur les fichiers téléchargés localement (`data/raw/`, non versionné) ; à revérifier avant toute reprise de S03.
2. **La couverture des 30 personnes est inégale quelle que soit la source.** Mesure du 2026-12-02 par correspondance des noms (⚠️ approximative, interruptions comprises) : vie-publique couvre 11 personnes depuis 2017 ; les comptes rendus de l'Assemblée en couvrent 15 (16ᵉ législature) et 18 (17ᵉ législature) ; 7 personnes n'ont aucune source parmi les deux. Le mainteneur accepte cette inégalité pour l'instant.
3. **Le mainteneur veut d'abord un produit qui fonctionne**, testé de bout en bout, et pouvoir ajouter des données plus tard sans réécrire le cœur : une contribution légère d'un utilisateur (une personne, une prise de parole, une source), un jeu de données déjà au bon format, ou une grande base externe convertie par un adaptateur.

L'architecture s'y prête déjà : toute écriture passe par une `Contribution` (`docs/03-architecture.md` §3.6), les imports en masse sont des contributions de robots (ADR-0009) et `contribution.payload` porte un `payload_schema_version`. Il manque un contrat explicite, publié et versionné, pour ce que contient une entrée.

Contraintes : principe n°1 de `CLAUDE.md` (uniquement des propos exacts, sourcés), traçabilité complète, dépôt public (pas de corpus brut versionné), un mainteneur seul.

## Options envisagées
1. **Un importeur par source, sans format commun** (la feuille de route d'origine) — chaque source est bien exploitée ; mais chaque nouvelle source touche le cœur, les tests se multiplient, et la contribution d'un utilisateur suit un chemin à part.
2. **Un format d'entrée unique ; les sources deviennent des adaptateurs qui produisent ce format** — un seul chemin d'écriture à sécuriser et à tester ; ajouter une source ne touche pas le cœur ; une contribution d'utilisateur est une entrée comme une autre. En contrepartie, le format doit couvrir dès la v1 les cas difficiles (plusieurs intervenants, horodatage, date partielle, autre langue, provenance), sinon une v2 arrive vite.
3. **Développer le produit sur des données synthétiques**, sources plus tard — rapide ; mais de fausses citations attribuées à des personnes réelles sont exactement ce que le produit ne doit jamais afficher, et la qualité de la recherche et du classement ne se mesure pas sur des textes inventés.

## Décision
**Option 2**, avec un jeu de départ réel.

- **Format d'entrée v1** (`paroles.statement/1`) : un fichier JSON Lines, une ligne par prise de parole, avec sa source, la référence de la personne et sa provenance. Spécification : `docs/11-format-entree.md`. Il est le **seul** chemin d'entrée des prises de parole : `paroles import` le valide, puis chaque ligne passe par le pipeline `Contribution → Vérification → Publication`. Une contribution d'utilisateur (V2) produit une entrée de ce format.
- **Règles du format** : la personne est désignée par son QID Wikidata, jamais par un nom (la résolution des noms appartient à l'adaptateur) ; `url` et `license` sont obligatoires ; le fichier ne fixe jamais `verification_level`, `layer` ni `visibility` (c'est le pipeline qui décide) ; une réimportation est idempotente ; une date partielle porte sa précision ; le format est versionné et une version publiée reste lisible.
- **Jeu de départ** : les comptes rendus de la **17ᵉ législature de l'Assemblée nationale**, convertis par un adaptateur de référence (texte exact, Licence Ouverte, orateurs identifiés par leur identifiant officiel). Le jeu produit reste hors du dépôt ; seul un petit extrait sert de fixture.
- **Reportés après le MVP** (phase « Sources ») : l'importeur vie-publique (sous réserve d'un accès accordé par la DILA), le pipeline audio, les autres législatures et les autres sources.
- **Import en masse réservé au mainteneur** (ligne de commande) jusqu'à la V2. Le public n'aura que la contribution unitaire, ouverte en V2 avec les comptes et la modération.
- **Pas de site public avant la checklist juridique** (`docs/08-legal-checklist.md`) : seulement une préproduction protégée par mot de passe.
- **Sécurité du chemin d'entrée** : texte seul, échappé à l'affichage ; normalisation Unicode et refus des caractères de contrôle et de direction ; limites de taille et lecture en flux ; XML lu sans entités externes ; récupération d'URL protégée contre les adresses internes ; citations transmises aux modèles comme données, jamais comme instructions. Chaque règle a son test.
- **Schéma** : `statement` reçoit la précision de sa date (`spoken_at_precision`), comme les affiliations ; une migration avant le premier import.

## Conséquences
- Positives :
  - un seul chemin d'écriture à sécuriser, tester et documenter ; ajouter une source ne touche pas le cœur ;
  - un produit testable de bout en bout plus tôt (environ 25 à 30 h de travail sur les sources reportées) ;
  - des données réelles pour l'évaluation (S08 à S10), sans fausse citation de personnes réelles ;
  - l'export au même format offre la portabilité des données et un test d'aller-retour.
- Négatives / dettes :
  - le jeu de départ ne contient que des débats parlementaires : style formel, procédure, interruptions ; il diffère des entretiens, qui sont le cas d'usage principal. Les mesures de qualité obtenues dessus devront être revues sur d'autres sources ;
  - Emmanuel Macron et Édouard Philippe n'ont aucune donnée tant que vie-publique n'est pas accessible ; 7 personnes n'ont aucune source prévue ;
  - le format v1 est fixé avant d'avoir vu toutes les sources : une v2 reste possible ; elle devra garder la v1 lisible.
- Suivi :
  - écrire à la DILA pour demander un accès aux textes de vie-publique (décision sur S03 à la réponse) ;
  - réviser le format quand une nouvelle source ne rentre pas dans la v1 (nouvelle version, jamais une modification de la v1) ;
  - rouvrir l'import en masse au public seulement avec la V2 (comptes, modération, vérification automatique).
