# 1. Questions et hypothèses

> Nom de code utilisé dans tout le dossier : **`paroles`** (paquet Python `paroles`, dépôt `paroles`). À remplacer quand le nom définitif sera choisi : un rechercher/remplacer suffit.

## 1.1 Contraintes confirmées

| Contrainte | Valeur retenue | Conséquence directe sur la stack |
|---|---|---|
| Temps | ~15 h/semaine | MVP en ~12 à 16 semaines (voir `05-roadmap.md`) ; une étape = 1 à 3 sessions Claude Code |
| Budget | ~50 €/mois pendant le MVP | Un seul VPS CPU + Postgres sur la même machine. LLM et ASR via API à l'usage, avec plafond de dépense. Pas de GPU permanent. |
| GPU | Aucun en local | ASR et diarisation via API (Voxtral) ou GPU loué à l'heure ; embeddings de masse calculés en batch (GPU loué quelques heures), embeddings de requête sur CPU |
| Hébergement | UE obligatoire | VPS Hetzner / Scaleway / Netcup ; LLM et ASR chez Mistral (France) ; observabilité LLM Langfuse Cloud région UE ou auto-hébergée |
| Langue | Code, identifiants, commentaires, messages de commit en **anglais** ; documentation utilisateur, méthodologie et interface en **français** ; docs techniques (`docs/`) en français | Convention inscrite dans `CLAUDE.md` |

## 1.2 Hypothèses de travail (à invalider si fausses)

1. **Personnalités du MVP** : 29 personnalités politiques françaises (30 au départ ; François Bayrou retiré le 4 décembre 2026, faute d'identifiant Assemblée nationale unique). La liste vit dans `data/registry/persons.yaml`, versionnée, avec leur QID Wikidata ; `paroles registry validate` vérifie le fichier. L'équilibre de la liste n'est pas un objectif pour l'instant (ADR-0010).
2. **Fenêtre temporelle** : 2017 à aujourd'hui, pour limiter le volume et parce que la plupart de ces personnalités sont actives sur cette période. Le jeu de départ du MVP est plus étroit : les comptes rendus de la 17ᵉ législature de l'Assemblée nationale (depuis juillet 2024), seule source du MVP (ADR-0011). Les 16ᵉ et 15ᵉ législatures pourront s'y ajouter.
3. **Audio et vidéo** (**reporté après le MVP**, ADR-0011 ; hypothèse gardée pour la reprise de S05) : 2 à 3 émissions, ~40 à 60 épisodes chacune (et non leurs archives complètes). Ça représente ~150 épisodes × ~60 min, soit ~9 000 min, environ 27 $ de transcription au tarif Voxtral actuel. **Je recommande de privilégier des émissions disponibles en podcast (flux RSS, MP3)** plutôt que YouTube seul (voir `02-tech-study.md` §2.1.4 et `09-risks.md`).
4. **Utilisateurs du MVP** : lecture seule, sans compte. Seul l'administrateur (toi) se connecte, pour annoter et modérer (et, quand l'audio reviendra, valider les attributions de locuteur). L'import en masse se fait en ligne de commande, par toi seul (ADR-0011).
5. **Volume de requêtes de la démo** : moins de 2 000 recherches par affirmation par mois. Au-delà, le cache et le plafond de dépense LLM prennent le relais.
6. **Personne morale** : au lancement public, l'éditeur est une association loi 1901 ou une micro-entreprise. Ça compte pour le DSA (exemptions des micro et petites entreprises) et pour la désignation d'un directeur de la publication (LCEN). **À trancher avant la mise en ligne publique** ; voir `08-legal-checklist.md`.
7. **Pas de stockage de vidéos ni d'audio** au-delà du traitement : l'audio est téléchargé temporairement, transcrit, puis supprimé. On ne conserve que la transcription horodatée et le lien vers la source.
8. **L'outil de développement est Claude Code dans VS Code**, sur un Mac sans GPU (depuis le 4 décembre 2026 ; Windows n'est plus pris en charge), avec Docker disponible.

## 1.3 Ce que je remets en question dans ton cahier des charges

Tu m'as demandé de signaler les mauvaises idées. En voici sept, chacune avec la parade retenue dans le reste du dossier.

> **Mise à jour du 2 décembre 2026 (ADR-0010)** : les points 1 et 2 ci-dessous sont abandonnés. Le résultat d'une recherche affiche une synthèse des passages et une conclusion chiffrée (« 75 % pour, 9 passages sur 12 »), calculée par le code. La neutralité (grille d'équilibre, métriques d'équité) est reportée. Le point 3 (`noindex`, liens opaques) est gardé.

1. **« L'évolution de ses positions dans le temps » sur le profil.** Calculer une « position » agrégée revient exactement à conclure, ce qu'interdisait l'ancien principe n°2 (« la plateforme ne conclut jamais », remplacé par l'ADR-0010). *Parade* : le profil montre une **frise de passages par thème**, sans score de position. Pour une hypothèse donnée, on peut montrer la répartition chronologique des passages « dans ce sens / contre / nuancé », mais jamais une courbe « X est de plus en plus favorable à… ».
2. **Les compteurs « 12 pour / 3 contre ».** Même affichés côte à côte, des totaux se lisent comme un verdict, et ils dépendent surtout de la couverture des sources. *Parade* : ne pas afficher de ratio, ou seulement le nombre de passages par colonne, avec un avertissement permanent sur la couverture.
3. **Les pages de résultats indexables.** Une URL du type `/x/soutient-les-violences` indexée par Google, ou une capture d'écran de la page, devient une affirmation diffamatoire attribuée à la plateforme. *Parade* : pages de recherche en `noindex`, affirmation présentée comme « Votre hypothèse », pas de titre de page qui reprend l'affirmation, partage par lien opaque (`/q/8f3a…`) dont l'aperçu social ne reprend pas l'hypothèse.
4. **X et Instagram dès la conception de la contribution.** Ces plateformes bloquent la récupération automatique (connexion obligatoire), les posts sont supprimables et ce sont les premiers vecteurs de deepfakes. *Parade* : les posts de réseaux sociaux restent au niveau « en attente » tant qu'une archive tierce et une validation humaine n'existent pas. Ils sont hors du MVP.
5. **archive.today comme brique d'archivage.** Pas d'API officielle, des captchas : ce n'est pas automatisable de manière fiable. *Parade* : Wayback Machine (API SPN2 authentifiée), plus un instantané interne privé (hash et texte extrait) qui sert de preuve.
6. **L'algorithme « de pont » dès le lancement de la V3.** Il ne fonctionne qu'avec un volume de notes croisées suffisant (le code de X ne calcule même pas certains scores sous un nombre minimal de votes). *Parade* : un démarrage à froid avec des relecteurs de confiance volontairement recrutés dans des sensibilités différentes ; l'algorithme ne s'active qu'au-delà d'un seuil de votes.
7. **YouTube comme source principale de l'audio au MVP.** En 2026, YouTube bloque les adresses IP de datacenter et exige des jetons « Proof of Origin ». Un pipeline serveur qui télécharge depuis YouTube cassera régulièrement. *Parade* : privilégier les podcasts (flux RSS) ; quand YouTube est indispensable, lancer la récupération **depuis ton poste** (IP résidentielle) via une commande CLI, puis n'envoyer au serveur que la transcription.

## 1.4 Décisions structurantes (le reste en découle)

- **Un seul monolithe modulaire en Python** (architecture hexagonale : ports et adaptateurs), plus un frontend Next.js. Pas de microservices.
- **PostgreSQL est la seule base de données** : données, vecteurs (pgvector), plein texte (FTS français), file de tâches (Procrastinate) et historique des versions. Une seule chose à sauvegarder, à migrer et à surveiller.
- **L'ingestion en masse est une « contribution par un robot »** : les importeurs passent par le même modèle `Contribution → Vérification → Publication` que les humains en V2. C'est ce qui garantit l'accueil de la plateforme collaborative sans réécriture (voir `03-architecture.md` §3.6).
- **Un seul format d'entrée** (ADR-0011, `11-format-entree.md`) : toute prise de parole entre par une ligne au format `paroles.statement/1`, importée par `paroles import`. Une source est un adaptateur qui produit ce format et n'écrit jamais en base.
- **Les modèles d'IA sont des adaptateurs interchangeables**, derrière des interfaces (`Transcriber`, `Embedder`, `Reranker`, `StanceClassifier`, `TopicAssigner`). Chaque sortie stocke `engine`, `engine_version` et `prompt_version`.
- **Tout ce qui est affiché repose sur des sources** (ADR-0010). Le LLM produit des étiquettes (position, pertinence, thème), des positions de caractères dans le texte (*spans*) et une synthèse rédigée à partir des seuls passages affichés, dont chaque phrase renvoie à ses passages. La conclusion chiffrée est calculée par le code.

## 1.5 Évolution du périmètre (26/11/2026)

> **Recentrage du 15/12/2026 (ADR-0030)** : d'abord un produit sans LLM, testé en local. La position vient d'un modèle NLI
> local, la synthèse attend la couche LLM, aucun service payant ni serveur avant un produit qui marche sur le Mac. Les
> données s'enrichissent des 16ᵉ et 15ᵉ législatures, de saisies à la main et de tweets ajoutés par leur adresse (X
> seulement, sans moissonnage). Voir `05-roadmap.md`, « Recentrage ».
> **Complément du 16/12/2026 (ADR-0031)** : la couche communautaire (V2) passe juste après S32 et se teste en local ;
> la communauté apporte aussi des jeux de données entiers, par un adaptateur ou par un fichier au format d'entrée.

- **Cible finale internationale** : toutes les personnalités publiques, tous pays. Le MVP reste français (sources collectées FR), mais le schéma, la recherche et le pipeline sont **multilingues et indépendants du pays** dès S01 (`person.country_codes`, `statement.language`, FTS par langue, embeddings multilingues).
- **Deux couches de données** (ADR-0009, `03-architecture.md` §3.7) :
  1. **données collectées** par la plateforme (au MVP : l'Assemblée nationale seule, ADR-0011 ; ensuite vie-publique, l'audio, puis d'autres pays via des adaptateurs) ;
  2. **données ajoutées par les utilisateurs** (personnalités ayant une entrée Wikidata, et prises de parole avec une URL source).
- **Politique retenue pour la couche communautaire** : la vérification automatique tourne toujours, mais elle **étiquette** au lieu de bloquer. Seule une contradiction (citation absente d'une source lisible) empêche la publication. Les contenus non vérifiables sont visibles uniquement si l'utilisateur active l'option. Chaque contribution affiche son auteur, et le profil public liste tout ce qu'il a partagé.
- Pourquoi pas « une source suffit » : une URL ne prouve pas que la citation y figure, ni que la vidéo est authentique, et un profil public ne dissuade pas un compte jetable. La vérification automatique coûte quelques centimes et évite de publier des citations démontrablement fausses.
