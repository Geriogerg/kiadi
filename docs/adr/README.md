# Index des ADR

| N° | Titre | Statut | Date |
|---|---|---|---|
| 0001 | [Monolithe modulaire hexagonal (Python) + frontend Next.js](0001-monolithe-modulaire-hexagonal.md) | accepted | 2026-11-25 |
| 0002 | [PostgreSQL 18 comme unique datastore (données, vecteurs, plein texte, file de tâches)](0002-postgresql-source-unique.md) | accepted | 2026-11-25 |
| 0003 | [ASR et diarisation via Voxtral Mini Transcribe V2 (API), WhisperX en adaptateur de secours](0003-asr-voxtral-api.md) | accepted | 2026-11-25 |
| 0004 | [Choix de l'embedder et du reranker (à compléter avec les résultats S09)](0004-embedder-reranker.md) | accepted | 2026-11-25 |
| 0005 | [Classification de position par LLM (Mistral Small, sortie structurée) avec baselines NLI](0005-stance-llm-mistral.md) | accepted | 2026-11-25 |
| 0006 | [File de tâches Procrastinate (PostgreSQL)](0006-procrastinate-file-taches.md) | accepted | 2026-11-25 |
| 0007 | [Frontend Next.js 16 auto-hébergé, client API généré](0007-frontend-nextjs.md) | accepted | 2026-11-25 |
| 0008 | [Licences : AGPL-3.0 (code), ODbL 1.0 + DbCL (base), CC BY-SA 4.0 (docs, annotations)](0008-licences.md) | accepted | 2026-11-25 |
| 0009 | [Deux couches de données (collectées et communautaires) et politique de publication](0009-deux-couches-de-donnees.md) | accepted | 2026-11-26 |
| 0010 | [Résultat avec synthèse et conclusion chiffrée ; neutralité reportée ; TDD](0010-resultat-avec-synthese-et-conclusion.md) | accepted | 2026-12-02 |
| 0011 | [Format d'entrée unique des données, jeu de départ Assemblée nationale, import réservé au mainteneur](0011-format-entree-unique-jeu-assemblee.md) | accepted | 2026-12-02 |
| 0012 | [Segmentation en phrases par règles maison plutôt que spaCy ou pysbd (S06)](0012-segmentation-en-phrases-par-regles-maison.md) | accepted | 2026-12-05 |
| 0013 | [Embeddings : un index, un modèle ; modèles locaux épinglés (extra `ml`) ; échange par fichiers JSONL ; recherche plein texte « la moitié des mots »](0013-index-vectoriel-un-modele-recherche-hybride.md) | accepted | 2026-12-07 |
| 0014 | [Jeu d'évaluation v1 : Label Studio pour l'annotation, format JSONL et split verrouillé](0014-jeu-evaluation-label-studio-jsonl-split-verrouille.md) | accepted | 2026-12-07 |
| 0015 | [Construire le produit d'abord, annoter le jeu d'évaluation avant la mise en ligne publique](0015-produit-d-abord-annotation-avant-la-mise-en-ligne.md) | accepted | 2026-12-07 |
| 0016 | [Harnais d'évaluation de la recherche et reranker (qrels du split, pertinence au grade 1, reranker sur le top 50)](0016-harnais-evaluation-recherche-et-reranker.md) | proposed | 2026-12-07 |
| 0017 | [Classement de la position : classifieurs, cassettes, budget et seuils (S10)](0017-classement-de-la-position-classifieurs-cassettes-budget-et-seuils.md) | proposed | 2026-12-07 |
| 0018 | [Recherche par affirmation : API en flux, méthode enregistrée, limitation de débit, conclusion et synthèse (S11)](0018-recherche-par-affirmation-api-en-flux-methode-limitation-conclusion-synthese.md) | proposed | 2026-12-08 |
| 0019 | [Contrôle de la synthèse : guillemets de toutes sortes, aucun chiffre hors citation, pas de citation coupée après une négation](0019-controle-de-la-synthese-guillemets-chiffres-negations.md) | accepted | 2026-12-08 |
| 0020 | [Contrat d'API : document OpenAPI versionné, erreurs `Problem` et événements du flux typés](0020-contrat-openapi-versionne-et-evenements-du-flux-types.md) | accepted | 2026-12-08 |
| 0021 | [Contexte du classement : adjacence dans la source, interventions courtes écartées](0021-contexte-du-classement-adjacence-dans-la-source-et-interventions-courtes.md) | accepted | 2026-12-09 |
| 0022 | [Plein texte : ni le nom de la personne ni les verbes de position dans la requête](0022-plein-texte-sans-le-nom-de-la-personne-ni-les-verbes-de-position.md) | accepted | 2026-12-09 |
| 0023 | [Page de recherche : retours sur un classement, flux lu par `fetch`, composants maison, tests de bout en bout (S12)](0023-page-de-recherche-retours-flux-composants-et-tests-de-bout-en-bout.md) | proposed | 2026-12-09 |
| 0024 | [Pages de traçabilité : historique public d'une prise de parole, méthodologie rendue depuis `docs/methodology.md` (S13)](0024-pages-de-tracabilite-historique-public-et-methodologie.md) | proposed | 2026-12-09 |
| 0025 | [Thèmes des passages : similarité aux centroïdes d'une taxonomie contrôlée, arbitrage LLM facultatif (S14)](0025-themes-des-passages-similarite-aux-centroides-arbitrage-llm-facultatif.md) | proposed | 2026-12-09 |
| 0026 | [Page de profil : rendue en entier par le serveur, filtres et pagination dans l'adresse (S14)](0026-page-de-profil-rendue-par-le-serveur-filtres-dans-l-adresse.md) | proposed | 2026-12-09 |
| 0027 | [Signalements, modération et droit de réponse : file en ligne de commande, identité chiffrée, retrait légal par la visibilité (S15)](0027-signalements-moderation-et-droit-de-reponse.md) | proposed | 2026-12-10 |
| 0028 | [Observabilité, coûts et sécurité : erreurs vers GlitchTip sans collecte, traces Langfuse sans texte, en-têtes posés par les applications (S16)](0028-observabilite-couts-et-securite.md) | proposed | 2026-12-10 |
| 0029 | [Déploiement, sauvegardes et démo : une release étiquetée déploie la préproduction, des sauvegardes chiffrées hors du serveur, une démo sans clé (S17)](0029-deploiement-sauvegardes-chiffrees-et-demo-sans-cle.md) | proposed | 2026-12-15 |
| 0030 | [Un produit sans LLM d'abord : position par NLI locale, synthèse reportée, tout tester en local, tweets par adresse collée](0030-produit-sans-llm-d-abord-nli-locale-tests-en-local-et-x-par-adresse.md) | proposed | 2026-12-15 |
| 0031 | [La communauté d'abord, testée en local ; jeux de données apportés par un adaptateur ou par un fichier](0031-communaute-d-abord-en-local-et-jeux-de-donnees-par-adaptateur-ou-par-fichier.md) | proposed | 2026-12-16 |
| 0032 | [Comptes : connexion par un lien envoyé par courriel, session par cookie, code maison sans bibliothèque (S19)](0032-comptes-lien-de-connexion-par-courriel-session-par-cookie-sans-bibliotheque.md) | proposed | 2026-12-16 |
| 0033 | [Contributions : une proposition est une entrée du format qui attend ses vérifications, une règle de verrouillage par compte (S20)](0033-contributions-une-proposition-est-une-entree-du-format-en-attente-regle-de-verrouillage-par-compte.md) | proposed | 2026-12-17 |
| 0034 | [Vérification des contributions : lire la source nous-mêmes, retrouver les mots tels quels, une file dans Postgres, les tweets par oEmbed (S21)](0034-verification-des-contributions-lire-la-source-mots-tels-quels-file-dans-postgres-tweets-par-oembed.md) | proposed | 2026-12-17 |
| 0035 | [Interface de contribution : proposer une personne, profil public, CGU acceptées de nouveau, motifs de refus en mots fixes (S24)](0035-interface-de-contribution-personne-proposee-profil-public-cgu-acceptees-de-nouveau-motifs-de-refus.md) | proposed | 2026-12-18 |
| 0036 | [Modération des contributions retenues : comptes de modération à part, approbation sur la copie gardée, décisions motivées envoyées par courriel (S25)](0036-moderation-des-contributions-retenues-comptes-de-moderation-approbation-sur-la-copie-decisions-motivees.md) | proposed | 2026-12-19 |
| 0037 | [Jeux de données de la communauté : un fichier déposé sur le site, un lot décidé en entier sur un échantillon vérifié (S37)](0037-jeux-de-donnees-de-la-communaute-un-fichier-depose-decide-en-entier-sur-un-echantillon.md) | proposed | 2026-12-23 |
| 0038 | [Voie A : un adaptateur proposé par pull request, relu sur une liste de contrôle, lancé sous le compte robot de sa source, commits signés (DCO) (S37b)](0038-voie-a-adaptateur-par-pull-request-liste-de-controle-compte-robot-commits-signes.md) | proposed | 2026-12-23 |
| 0039 | [S22 sans transcription : un enregistrement écouté par un modérateur au moment donné, jamais lu par le serveur, et montré avec son moment](0039-s22-sans-transcription-un-enregistrement-ecoute-au-moment-donne-jamais-lu-par-le-serveur-montre-avec-son-moment.md) | proposed | 2026-12-24 |
| 0040 | [Trois législatures de l'Assemblée nationale : une séance datée hors de sa législature ne donne rien, et une parenthèse en romain n'est retirée que dans des formes fixes (S35)](0040-trois-legislatures-de-l-assemblee-une-seance-hors-des-dates-de-sa-legislature-ne-donne-rien.md) | proposed | 2026-12-25 |
| 0041 | [Éléments retenus d'un import : décidés un par un sur le site, une seule fois, et un refus tient aux imports suivants (S35b)](0041-elements-retenus-d-un-import-decides-un-par-un-sur-le-site-un-refus-tient.md) | proposed | 2026-12-25 |
| 0042 | [Refonte éditoriale : la recherche pour accueil, un annuaire des personnes couvertes, une police servie par le site (S36)](0042-refonte-editoriale-la-recherche-pour-accueil-un-annuaire-et-une-police-servie-par-le-site.md) | proposed | 2026-12-25 |
