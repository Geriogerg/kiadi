# Dossier de cadrage — plateforme de recherche de prises de parole publiques sourcées

> Version 1.1 — 26/11/2026 (ajout : deux couches de données, ouverture internationale, ADR-0009). Nom de code : `paroles`. Contraintes : ~15 h/semaine, ~50 €/mois, sans GPU local, hébergement UE.
> Ce document est l'assemblage des fichiers `docs/*.md`, `CLAUDE.md` et `.claude/` du kit : découpe-le en suivant les titres, ou utilise directement les fichiers fournis.

## Table des matières

1. [Questions et hypothèses](#1-questions-et-hypothèses)
2. [Étude des technologies](#2-étude-des-technologies)
3. [Architecture](#3-architecture)
4. [Qualité et maintenabilité](#4-qualité-et-maintenabilité)
5. [Feuille de route](#5-feuille-de-route)
6. [CLAUDE.md et configuration Claude Code](#6-claudemd-et-configuration-claude-code)
7. [Plan d'évaluation ML](#7-plan-dévaluation-ml)
8. [Checklist juridique et éthique](#8-checklist-juridique-et-éthique)
9. [Risques principaux et parades](#9-risques-principaux-et-parades)
10. [Licences recommandées](#10-licences-recommandées)
11. [Annexe A — CLAUDE.md](#annexe-a--claudemd)
12. [Annexe B — Configuration .claude/](#annexe-b--configuration-claude)
13. [Annexe C — ADR](#annexe-c--adr)

---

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

1. **Personnalités du MVP** : 30 personnalités politiques françaises, choisies selon une **grille d'équilibre publiée** (au moins 4 par grande famille : LFI/gauche radicale, PS/écologistes, centre/Renaissance/MoDem, LR/droite, RN/extrême droite, plus quelques profils non partisans ou gouvernementaux). La liste vit dans `data/registry/persons.yaml`, versionnée, avec leur QID Wikidata.
2. **Fenêtre temporelle** : 2017 à aujourd'hui, pour limiter le volume et parce que la plupart des 30 personnalités sont actives sur cette période.
3. **Audio et vidéo au MVP** : 2 à 3 émissions, ~40 à 60 épisodes chacune (et non leurs archives complètes). Ça représente ~150 épisodes × ~60 min, soit ~9 000 min, environ 27 $ de transcription au tarif Voxtral actuel. **Je recommande de privilégier des émissions disponibles en podcast (flux RSS, MP3)** plutôt que YouTube seul (voir `02-tech-study.md` §2.1.4 et `09-risks.md`).
4. **Utilisateurs du MVP** : lecture seule, sans compte. Seul l'administrateur (toi) se connecte, pour valider les attributions de locuteur et annoter.
5. **Volume de requêtes de la démo** : moins de 2 000 recherches par affirmation par mois. Au-delà, le cache et le plafond de dépense LLM prennent le relais.
6. **Personne morale** : au lancement public, l'éditeur est une association loi 1901 ou une micro-entreprise. Ça compte pour le DSA (exemptions des micro et petites entreprises) et pour la désignation d'un directeur de la publication (LCEN). **À trancher avant la mise en ligne publique** ; voir `08-legal-checklist.md`.
7. **Pas de stockage de vidéos ni d'audio** au-delà du traitement : l'audio est téléchargé temporairement, transcrit, puis supprimé. On ne conserve que la transcription horodatée et le lien vers la source.
8. **L'outil de développement est Claude Code dans VS Code**, sur un poste sans GPU, avec Docker Desktop (ou équivalent) disponible.

## 1.3 Ce que je remets en question dans ton cahier des charges

Tu m'as demandé de signaler les mauvaises idées. En voici sept, chacune avec la parade retenue dans le reste du dossier.

1. **« L'évolution de ses positions dans le temps » sur le profil.** Calculer une « position » agrégée revient exactement à conclure, ce que le principe n°2 interdit. *Parade* : le profil montre une **frise de passages par thème**, sans score de position. Pour une hypothèse donnée, on peut montrer la répartition chronologique des passages « dans ce sens / contre / nuancé », mais jamais une courbe « X est de plus en plus favorable à… ».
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
- **Les modèles d'IA sont des adaptateurs interchangeables**, derrière des interfaces (`Transcriber`, `Embedder`, `Reranker`, `StanceClassifier`, `TopicAssigner`). Chaque sortie stocke `engine`, `engine_version` et `prompt_version`.
- **Aucun texte généré par un LLM au sujet d'une personne n'est affiché.** Le LLM produit des étiquettes (position, pertinence, thème) et des positions de caractères dans le texte (*spans*), jamais de prose publiée.

## 1.5 Évolution du périmètre (26/11/2026)

- **Cible finale internationale** : toutes les personnalités publiques, tous pays. Le MVP reste français (sources collectées FR), mais le schéma, la recherche et le pipeline sont **multilingues et indépendants du pays** dès S01 (`person.country_codes`, `statement.language`, FTS par langue, embeddings multilingues).
- **Deux couches de données** (ADR-0009, `03-architecture.md` §3.7) :
  1. **données collectées** par la plateforme (vie-publique, Assemblée nationale, puis d'autres pays via des adaptateurs) ;
  2. **données ajoutées par les utilisateurs** (personnalités ayant une entrée Wikidata, et prises de parole avec une URL source).
- **Politique retenue pour la couche communautaire** : la vérification automatique tourne toujours, mais elle **étiquette** au lieu de bloquer. Seule une contradiction (citation absente d'une source lisible) empêche la publication. Les contenus non vérifiables sont visibles uniquement si l'utilisateur active l'option. Chaque contribution affiche son auteur, et le profil public liste tout ce qu'il a partagé.
- Pourquoi pas « une source suffit » : une URL ne prouve pas que la citation y figure, ni que la vidéo est authentique, et un profil public ne dissuade pas un compte jetable. La vérification automatique coûte quelques centimes et évite de publier des citations démontrablement fausses.


---

# 2. Étude des technologies

> Vérifié sur le web le 25/11/2026. Les numéros de version bougent vite : **le `uv.lock` et le `pnpm-lock.yaml` font foi**. La marque ⚠️ signale une information à revérifier au moment de l'implémentation (prix, disponibilité, licence de modèle).
> Critères notés de 1 à 5 : **FR** = qualité en français, **€** = coût (5 = le moins cher), **Mat** = maturité et maintenance, **Lic** = licence (5 = permissive), **Ops** = facilité d'exploitation par une personne seule.

---

## 2.1 Transcription (ASR), diarisation et identification du locuteur

### 2.1.1 ASR

| Option | Licence | FR | € | Mat | Lic | Ops | Commentaire |
|---|---|---|---|---|---|---|---|
| **Voxtral Mini Transcribe V2** (API Mistral) | Propriétaire (API) | 5 | 5 | 4 | 2 | 5 | 0,003 $/min, diarisation intégrée, horodatage au mot, jusqu'à 3 h par requête, éditeur français |
| WhisperX 3.8.6 (faster-whisper + alignement wav2vec2 + pyannote) | BSD-2 | 4 | 3 | 5 | 5 | 2 | Référence open source, mais il faut un GPU (inexploitable sur CPU pour ~9 000 min) |
| `bofenghuang/whisper-large-v3-french` (fine-tune FR, format CTranslate2) | Apache 2.0 (selon les conversions ⚠️) | 5 | 3 | 3 | 5 | 2 | Meilleur WER français parmi les Whisper ouverts ; même contrainte GPU |
| NVIDIA Parakeet TDT 0.6B v3 | CC BY 4.0 | 4 | 4 | 4 | 4 | 3 | 25 langues européennes, ponctuation, horodatage au mot ; rapide, donc envisageable sur CPU pour de courts segments |

**Recommandation : Voxtral Mini Transcribe V2 via un adaptateur `Transcriber`, avec WhisperX en adaptateur de secours** (activable sur un GPU loué à l'heure, ou pour la reproductibilité « tout open source » de la méthodologie publique).
- Pourquoi : sans GPU, l'API coûte environ 27 $ pour tout le corpus audio du MVP, contre des heures de GPU loué plus la maintenance de CUDA. Mistral annonce Voxtral Mini Transcribe V2 à 0,003 $ par minute, avec un taux d'erreur d'environ 4 % sur FLEURS ; la diarisation et l'horodatage au mot sont inclus, ce qui supprime une brique.
- Compromis : dépendance à un fournisseur (atténuée par l'adaptateur) et un modèle d'API sans poids ouverts. Seul Voxtral Realtime est publié en poids ouverts, sous licence Apache 2.0.
- Pour la V2 (vérifier un passage audio contribué), on transcrit une fenêtre de ±20 s : quelques centimes par vérification.

### 2.1.2 Diarisation

| Option | Licence | Commentaire |
|---|---|---|
| **Diarisation intégrée de Voxtral** | API | Sortie avec étiquettes de locuteur et horodatages de début et de fin ; en cas de chevauchement de parole, le modèle ne transcrit généralement qu'un seul locuteur |
| pyannote.audio 4.0 + `speaker-diarization-community-1` | MIT (code) + CC BY 4.0 (modèle, accès conditionné sur HF) | Community-1 améliore nettement le DER de la 3.1 sur les benchmarks publiés ; mode « exclusif » pratique pour aligner avec l'ASR ; tourne sur CPU (lent) |
| pyannoteAI precision-2 | API payante | Meilleur DER, mais coût et dépendance supplémentaires |

**Recommandation : diarisation Voxtral au MVP, et pyannote community-1 comme second avis** sur les épisodes où l'attribution est ambiguë. Les débats télévisés comportent beaucoup de chevauchements : c'est précisément la faiblesse de toute diarisation, d'où la validation humaine décrite ci-dessous.

### 2.1.3 Identification du locuteur (relier `SPEAKER_01` à une personne de Wikidata)

Aucune brique ne le fait clé en main. Je recommande une **cascade de trois signaux, avec validation humaine obligatoire au MVP** :
1. **Indices textuels** (LLM, sortie structurée) : présentations par l'animateur (« Bonsoir Marine Le Pen »), adresses directes (« Monsieur Bayrou, vous… »). On produit des hypothèses `(speaker_label → person_qid, evidence_span)`.
2. **Empreinte vocale** : embeddings de locuteur (modèle WeSpeaker ResNet34 utilisé par pyannote, sur CPU) comparés à des extraits de référence par personnalité (`data/registry/voiceprints/`, 2 ou 3 extraits de 20 s issus de sources officielles).
3. **Métadonnées de l'épisode** : invités annoncés dans le flux RSS ou la description.

Ensuite, **validation dans l'interface d'administration** : une décision par épisode et par locuteur (~150 épisodes × 2 ou 3 locuteurs, ça reste faisable à la main). Une prise de parole dont l'attribution n'est pas validée reste au niveau « en attente » et masquée. C'est le prix du principe n°1.

### 2.1.4 Récupération des médias

- **Podcasts (RSS)** : téléchargement direct du MP3 ; robuste et peu ambigu juridiquement. **À privilégier au MVP.**
- **YouTube** : `yt-dlp`. YouTube exige désormais un jeton Proof of Origin pour certains clients ; sans lui, les requêtes peuvent renvoyer une erreur 403 ou mener au blocage du compte ou de l'adresse IP, et les adresses IP de datacenter (AWS, GCP, Azure) sont bloquées ou fortement limitées. Conséquence : la commande `paroles media fetch` est conçue pour tourner **sur ton poste**. Elle pousse l'audio vers le transcripteur, puis la transcription vers l'API. Le serveur ne contacte jamais YouTube.

---

## 2.2 Extraction et attribution des citations dans les textes (articles de presse)

> ⚠️ Ce n'est **pas** nécessaire au MVP : toutes les sources du MVP sont des sources primaires à la première personne (discours, comptes rendus, transcriptions). La brique arrive en V2, pour assister les contributeurs.

| Option | Licence | Commentaire |
|---|---|---|
| Règles (guillemets « », verbes introducteurs, deux-points) + NER spaCy `fr_core_news_lg` | MIT | Haute précision sur les citations directes, faible rappel ; aucun coût |
| Quobert (EPFL) | Code ouvert ; corpus Quotebank en anglais | Quobert est agnostique de la langue et du corpus, et attribue correctement 86,9 % des citations dans les expériences des auteurs. Mais il est entraîné et évalué sur l'anglais (Quotebank : 196 M d'articles anglophones). À réentraîner, donc trop lourd ici |
| CamemBERT fine-tuné sur **FRACAS** | Corpus en accès restreint (sur demande) ⚠️ | FRACAS : 1 676 dépêches en français annotées, 10 965 relations d'attribution, en distinguant citations directes, indirectes et mixtes. C'est le seul corpus d'attribution en français, mais il date de 1995-1996 (dépêches Reuters) |
| **LLM en sortie structurée + vérification par correspondance exacte** | dépend du LLM | Bon rappel, gère la coréférence (« la ministre a déclaré ») ; hallucinations neutralisées en exigeant que le texte de la citation existe **mot pour mot** dans l'article |

**Recommandation (V2) : hybride.** Les règles proposent des candidats, un LLM attribue le locuteur et classe la citation (directe, indirecte ou mixte), un contrôle déterministe impose la présence exacte dans le texte, et **seules les citations directes sont acceptées** (principe n°1 : une paraphrase de journaliste n'est jamais une citation). FRACAS sert de **jeu d'évaluation** (demander l'accès aux auteurs), pas d'entraînement.

---

## 2.3 Embeddings, recherche hybride et reranking

### 2.3.1 Embeddings

| Option | Licence | Dim. | FR | Ops (CPU) | Commentaire |
|---|---|---|---|---|---|
| **Qwen3-Embedding-0.6B** | Apache 2.0 | 1024 (MRL : réductible) | 4 | 4 | Série publiée sous licence Apache 2.0, qui excelle sur le benchmark multilingue MTEB ; tailles 0,6B, 4B et 8B ; embeddings guidés par une instruction |
| BGE-M3 | MIT | 1024 | 4 | 4 | Dense, *sparse* et multi-vecteurs dans un seul modèle ; très répandu |
| multilingual-e5-large-instruct | MIT | 1024 | 4 | 4 | Solide, un peu en retrait selon le rapport Qwen3 |
| API (Mistral Embed, etc.) | Propriétaire | — | 4 | 5 | Pas de calcul local, mais on perd le côté « reproductible et ouvert » |

**Recommandation : Qwen3-Embedding-0.6B par défaut, BGE-M3 en concurrent sur notre propre jeu d'évaluation.** Le choix final se fait sur nos chiffres (ADR-0004), pas sur MTEB. Pour la portfolio, c'est même un livrable : « comparaison de 3 embedders sur un corpus politique français ».
- **Indexation en masse** : quelques heures de GPU loué dans l'UE (Scaleway L4 / OVH ⚠️ tarif horaire à vérifier, compter moins de 10 € au total), ou une nuit de CPU sur ton poste. **Embedding des requêtes** : sur CPU, sur le VPS (une phrase à la fois, ~100 à 300 ms).
- Stocker la colonne en `halfvec(1024)` (pgvector) pour diviser la RAM et le disque par deux.

### 2.3.2 Recherche lexicale

| Option | Licence | Commentaire |
|---|---|---|
| **PostgreSQL FTS natif** (`tsvector`, configuration `french` + `unaccent`) | PostgreSQL | Zéro dépendance ; classement `ts_rank_cd`, ce n'est pas un vrai BM25 |
| pg_textsearch 1.0 (Tiger Data) | PostgreSQL | Extension open source sous licence Postgres, qui fait du BM25 avec indexation rapide ; GA annoncée le 03/04/2026. Jeune |
| ParadeDB `pg_search` (0.26.x, Tantivy) | AGPL-3.0 | BM25 mature et recherche hybride ; AGPL, compatible si notre code est lui-même AGPL ; image Docker dédiée |
| Elasticsearch / OpenSearch / Meilisearch | divers | Un second système à synchroniser : rejeté pour une personne seule |

**Recommandation : FTS natif au MVP**, avec fusion **RRF** (Reciprocal Rank Fusion) en SQL. On mesure. Si le rappel lexical est insuffisant (noms propres, sigles), on évalue pg_textsearch puis ParadeDB dans un ADR. L'interface `LexicalIndex` rend ce changement local.

### 2.3.3 Reranking

| Option | Licence | Commentaire |
|---|---|---|
| **bge-reranker-v2-m3** (0,6B, cross-encoder) | Apache 2.0 | Très robuste en multilingue ; selon des évaluations indépendantes de 2026, il dépasse Qwen3-Reranker-0.6B sur plusieurs langues |
| Qwen3-Reranker-0.6B | Apache 2.0 | Meilleur que BGE-reranker-v2-m3 sur MMTEB-R selon le blog Qwen, mais les résultats tiers divergent |
| jina-reranker-v3 | ⚠️ licence non commerciale à vérifier | Performant, licence probablement incompatible |
| Pas de reranker, LLM directement | — | Plus cher, et le LLM fait déjà la classification |

**Recommandation : bge-reranker-v2-m3 sur le top 50 hybride**, avec Qwen3-Reranker-0.6B en concurrent dans l'évaluation. Sur CPU, 50 paires prennent quelques secondes : acceptable, car on met en cache par `(person, hypothesis_normalized)` et on diffuse les résultats en streaming (SSE).

---

## 2.4 Base de données et moteur de recherche ou de vecteurs

| Option | Commentaire |
|---|---|
| **PostgreSQL 18 + pgvector 0.8.x** | La version 0.8.0 de pgvector a ajouté les parcours d'index itératifs, qui empêchent le « surfiltrage » : indispensable quand on filtre par `person_id` puis qu'on cherche les plus proches voisins. La 0.8.1 a ajouté la prise en charge de Postgres 18. Transactions, historique des versions, file de tâches et recherche au même endroit |
| Qdrant / Weaviate | Excellents, mais un second système à synchroniser et à sauvegarder |
| SQLite + sqlite-vec | Trop limité pour le collaboratif (concurrence d'écriture) |

**Recommandation : PostgreSQL 18 + pgvector**, image `pgvector/pgvector:pg18` (⚠️ vérifier le tag). Index HNSW sur `halfvec`, `SET hnsw.iterative_scan = relaxed_order` pour les requêtes filtrées par personne. Volume estimé : 30 personnalités, environ 300 000 passages, soit ~1 Go de vecteurs en `halfvec` : ça tient sur le VPS.

---

## 2.5 Classification de la position (stance)

| Option | FR | € | Commentaire |
|---|---|---|---|
| NLI zéro-shot (mDeBERTa-v3 XNLI ⚠️ licence du checkpoint à vérifier) | 3 | 5 | Baseline utile ; faible sur l'ironie, le discours rapporté et le conditionnel |
| Fine-tune sur **X-Stance** | 3 | 4 | 67 000 commentaires de candidats suisses sur plus de 150 questions politiques, en allemand, français et italien. Mais le jeu de données est sous CC BY-NC 4.0 (© smartvote.ch) : réservé à la **recherche et l'évaluation**, pas à un modèle déployé |
| **LLM API UE (Mistral Small) en sortie structurée** | 5 | 4 | Gère la nuance et le contexte ; ~0,002 $ par recherche (20 passages × ~800 tokens). Mistral Small 4 est affiché à 0,10 $ par million de tokens en entrée et 0,30 $ en sortie (⚠️ les grilles relevées varient entre 0,10 et 0,15 $ selon les sources) |
| LLM ouvert auto-hébergé (Mistral Small 3.2, Apache 2.0) | 5 | 2 | 24B paramètres : impossible sur le VPS. C'est l'option « souveraineté » pour plus tard |

**Recommandation : LLM via l'API Mistral (Mistral Small) pour la production**, avec une **baseline NLI** et une **baseline LLM ouvert** dans l'évaluation. Ce qui compte pour la portfolio, c'est le harnais d'évaluation et les erreurs analysées, pas le modèle.

Règles de conception (non négociables, reprises dans `CLAUDE.md`) :
- Le prompt traite l'affirmation comme **« l'hypothèse de l'utilisateur »** et classe la relation entre **ce passage** et cette hypothèse, jamais « ce que pense X ».
- Étiquettes : `supports` | `contradicts` | `nuanced` | `off_topic`, plus des drapeaux : `reported_speech` (la personne cite un adversaire), `irony_suspected`, `conditional`, `question`, `negation_scope`.
- Sortie : étiquette, confiance et **span justificatif** (positions de caractères dans le passage). **Aucune justification en prose n'est affichée.**
- Température 0, `prompt_version` stockée, cache sur `(passage_id, hypothesis_hash, model, prompt_version)`.
- Plafond de dépense mensuel côté application (`LLM_MONTHLY_BUDGET_EUR`), avec repli « résultats non classés » en cas de dépassement.

---

## 2.6 Modélisation des thèmes pour les profils

| Option | Commentaire |
|---|---|
| **Taxonomie contrôlée (~25 thèmes) + classification zéro-shot** (embedding de similarité, puis LLM pour les cas ambigus) | Stable dans le temps, explicable, publiable dans la méthodologie ; facile à garder neutre (thèmes rédigés et relus en amont) |
| BERTopic 0.17.x (MIT) | Excellent pour **explorer** et découvrir des thèmes, mais instable d'un ré-entraînement à l'autre, et ses libellés automatiques peuvent être orientés |
| LDA | Dépassé pour des textes courts |

**Recommandation : taxonomie contrôlée en production, BERTopic en notebook d'exploration** pour proposer de nouveaux thèmes à la taxonomie (via un ADR). La taxonomie peut s'appuyer sur les descripteurs thématiques déjà fournis par vie-publique.fr et sur les thèmes de l'Assemblée nationale (⚠️ vérifier les champs disponibles dans le JSON).

---

## 2.7 Orchestration des pipelines et files de tâches

| Option | Licence | Infra supplémentaire | Commentaire |
|---|---|---|---|
| **Procrastinate 3.5.x** | MIT | Aucune (Postgres) | File de tâches basée sur PostgreSQL, sans Redis, intégrée à FastAPI, avec tentatives, planification et verrous. ⚠️ Le projet cherche des mainteneurs supplémentaires |
| Celery + Redis | BSD | Redis | Standard, mais lourd et pénible à typer |
| Dramatiq / arq | LGPL / MIT | Redis | Plus simples que Celery |
| Prefect 3 / Dagster | Apache 2.0 | Serveur d'orchestration | Puissants pour des DAG de données, mais surdimensionnés ici |

**Recommandation : Procrastinate derrière un port `TaskQueue`**, avec des **étapes de pipeline idempotentes** dont l'état est suivi en base (`ingestion_run`, `pipeline_step`). Si Procrastinate n'est plus maintenu, on bascule vers Dramatiq + Redis en ne touchant qu'un adaptateur. Les imports en masse restent aussi exécutables en CLI synchrone (`paroles ingest vie-publique --since 2017-01-01`).

---

## 2.8 Backend, API, frontend et authentification

**Backend** : **FastAPI + Pydantic v2 + SQLAlchemy 2 (async) + Alembic + psycopg 3**. C'est ta stack, typable strictement, et le schéma OpenAPI est généré automatiquement. Pas d'alternative sérieuse à considérer ici (Django serait le seul concurrent crédible, mais il est moins naturel pour un service ML asynchrone).

**Frontend** :

| Option | Commentaire |
|---|---|
| **Next.js 16 (App Router, React 19)** | Next.js 16.4.5 et React Router 8.5.1 étaient les dernières versions publiées sur npm au 4 novembre 2026. Le rendu serveur compte pour les pages profil (partage, SEO) ; écosystème React, que tu connais déjà ; mode `output: standalone` dans Docker, sans Vercel |
| React Router 8 (mode framework) | Plus simple et plus proche du web standard ; bonne alternative |
| SvelteKit 3 | Excellent, mais une nouvelle techno à apprendre |
| SPA Vite + React | Pas de SSR, donc de mauvais aperçus de partage |

**Recommandation : Next.js 16 + TypeScript strict + Tailwind + shadcn/ui**, avec un client typé généré depuis l'OpenAPI (`openapi-typescript` + `openapi-fetch`). Le frontend ne parle **qu'à l'API**, jamais directement à la base.

**Authentification** :
- MVP : uniquement l'administrateur. Une session par cookie, avec mot de passe haché en Argon2 (identifiants définis par variable d'environnement), pour un seul compte.
- V2 (contributeurs) : FastAPI Users est en mode maintenance : il reçoit encore les correctifs de sécurité et de dépendances, mais plus aucune nouvelle fonctionnalité. C'est acceptable pour un périmètre stable (e-mail avec lien magique + OAuth GitHub), derrière un port `AuthService`. Keycloak, Zitadel ou Authentik seraient trop lourds à exploiter seul. **ADR à rouvrir au début de la V2.**

---

## 2.9 Archivage des sources et vérification automatique des contributions

| Brique | Choix | Commentaire |
|---|---|---|
| Récupération et extraction du texte | **trafilatura 2.3.x** (Apache 2.0) | Dernière version 2.3.1, publiée le 06/10/2026 ; extraction du texte principal et des métadonnées (date, auteur) |
| Correspondance approximative | **RapidFuzz** (MIT) | `partial_ratio` / `token_set_ratio` après normalisation (guillemets, apostrophes typographiques, espaces insécables, casse, ligatures) |
| Comparaison de transcriptions | **jiwer** (WER/CER) | Pour l'audio : WER entre le texte soumis et la retranscription de la fenêtre [t − 20 s ; t + fin + 20 s] |
| Archive publique | **Wayback Machine, API SPN2 authentifiée** | Le Wayback Machine a subi en 2026 des vagues de trafic automatisé à fort volume et renvoie des erreurs 429 : file d'attente avec ralentissement progressif (*backoff*), et pas d'archive bloquante pour la publication |
| Archive interne (preuve) | Instantané HTML + SHA-256 + texte extrait, en stockage objet **privé** | Jamais servi publiquement (droit d'auteur et droit voisin) ; sert de preuve en cas de contestation |
| archive.today | ❌ | Pas d'API, captchas |

Seuils initiaux (à calibrer sur le jeu d'évaluation V2) : `text_match ≥ 95` → vérifié automatiquement ; `85–95` → revue humaine ; `< 85` → rejet automatique, avec un motif expliqué au contributeur.

**Deepfakes** : aucun détecteur automatique n'est assez fiable pour être opposable. La parade est **organisationnelle** : une source audio ou vidéo n'atteint le niveau « vérifié » que si elle provient d'une **liste blanche d'éditeurs identifiés** (chaînes officielles, médias avec un numéro de CPPAP ou d'ARCOM ⚠️) **et** que la retranscription automatique correspond.

---

## 2.10 Réputation et validation communautaire

- **Algorithme open source des Community Notes** (dépôt `twitter/communitynotes`, Apache 2.0). La technique principale pour déterminer quelles notes sont utiles est une factorisation matricielle sur la matrice notes × évaluateurs, une matrice creuse. Le modèle de base : `r̂_un = μ + i_u + i_n + f_u·f_n`. Une note est validée si son ordonnée à l'origine `i_n` est élevée, c'est-à-dire si elle est jugée utile **indépendamment** du facteur de polarisation `f`.
- **Recommandation** : **ne pas embarquer le code de X tel quel** (lourd, pensé pour des millions d'évaluations, beaucoup de surcouches). On réimplémente le **noyau** (factorisation à une dimension, régularisée, en PyTorch, ~200 lignes testées) dans `paroles.community.bridging`, avec un **test de conformité** : sur un jeu synthétique, nos scores doivent rester proches de ceux du scorer de X (*golden test*). Citation et lien de l'original dans la méthodologie.
- Réputation : *helpfulness* des évaluateurs (accord avec les décisions finales), score des contributeurs (contributions acceptées et rejetées, pondérées), privilèges débloqués par seuil (même principe que CaptainFact et Stack Overflow).
- Démarrage à froid : relecteurs de confiance « fondateurs » volontairement répartis dans des sensibilités différentes. Leurs votes comptent, mais l'algorithme ne décide seul qu'au-delà de N votes par contribution (N = 5 au départ).

---

## 2.11 Observabilité, hébergement et déploiement

| Besoin | Choix | Alternative |
|---|---|---|
| Logs | **structlog** en JSON vers stdout, collecté par Docker | Loki + Grafana (plus tard) |
| Erreurs | **GlitchTip** auto-hébergé (compatible avec le SDK Sentry, léger) ou Sentry SaaS (région UE ⚠️) | — |
| Traces LLM, coûts, versions de prompts | **Langfuse** : le cloud Langfuse a une région UE en Irlande (AWS eu-west-1), et le même code sous licence MIT peut être auto-hébergé | L'auto-hébergement exige ClickHouse : trop lourd pour un VPS de 8 Go, donc **cloud UE, offre gratuite** au MVP |
| Disponibilité | **Uptime Kuma** (ou un service gratuit externe) | — |
| Métriques | Endpoint `/metrics` (prometheus-client), branché plus tard | — |

**Hébergement** : un VPS de **4 vCPU / 8 Go dans l'UE**. Point d'attention 2026 : Hetzner a relevé ses prix cloud le 1er avril puis le 15 juin 2026 ; selon les gammes, la hausse va de +31 à +38 % (CX) jusqu'à +144 à +175 % (CPX), et depuis le 26 juin 2026, la page de statut de Hetzner signale une disponibilité limitée des instances cloud pour les nouveaux clients. Côté Scaleway, la PLAY2-MICRO (4 vCPU, 8 Go) est à environ 40,20 € par mois, plus l'IPv4 et le stockage : trop cher pour notre budget. ⚠️ **Compare au moment de commander** : Hetzner CX/CAX (si disponible), Netcup VPS, OVH VPS. Cible : **≤ 20 € HT/mois** pour le serveur.

**Déploiement** : **Docker Compose + Caddy** (TLS automatique). Les images sont construites par GitHub Actions et poussées sur GHCR, puis le déploiement se fait par SSH (`docker compose pull && up -d`, migrations Alembic au démarrage via un service `migrate` dédié). Kamal 2 ou Coolify sont des alternatives valables ; pas de Kubernetes.

**Budget mensuel cible (MVP en ligne)** :

| Poste | Estimation |
|---|---|
| VPS 4 vCPU / 8 Go (UE) | 10 à 20 € ⚠️ |
| Stockage objet (sauvegardes Postgres, instantanés) | 1 à 5 € |
| LLM (classification de la position, avec cache) | 3 à 10 € (plafonné) |
| ASR | 0 € en régime courant (~25 € une seule fois à l'import initial) |
| GPU loué (indexation initiale) | ~5 à 10 € une seule fois |
| Domaine | ~1 €/mois |
| **Total en régime courant** | **~20 à 35 €/mois** |

---

## 2.12 Projets existants réutilisables

| Projet | Réutilisable | Licence | Usage recommandé |
|---|---|---|---|
| **Collection des discours publics (vie-publique.fr / DILA)** | Données | Licence Ouverte Etalab 2.0 | Source principale du MVP. Plus de 100 000 textes émanant des principaux acteurs de la vie politique (Président de la République, Gouvernement, responsables politiques et syndicaux) selon la page data.gouv. La DILA publie un fichier JSON unique (`vp_discours.json`) et des spécifications datées de novembre 2025 ⚠️. **Attention : les entretiens contiennent les questions des journalistes**, qu'il faut segmenter (voir `05-roadmap.md` S03) |
| **Comptes rendus de l'Assemblée nationale** | Données | Licence Ouverte | L'Assemblée nationale indique que son site d'open data, data.assemblee-nationale.fr, est la source principale, et que les données sur data.gouv.fr en sont un miroir rarement mis à jour. Le XML de la DILA (comptes rendus intégraux) est documenté par un schéma XSD. Les orateurs ont des identifiants `PAxxxx` |
| **NosDéputés.fr / Regards Citoyens** | Code (PHP) et méthode | AGPL-3.0 | Ne pas réutiliser le code (stack différente) ; s'inspirer de leurs parseurs et de la correspondance des orateurs. Les API de suivi parlementaire récentes (NosParlementaires, CLAIR, Licence Ouverte) peuvent fournir des tables de correspondance ⚠️ |
| **ParlaMint-FR (CLARIN)** | Données | CC BY 4.0 ⚠️ (version 4.1) | Débats de l'AN encodés en TEI, avec des métadonnées riches (parti, coalition ou opposition, rôle de l'orateur), des interruptions et des applaudissements balisés ; s'arrête en 2022. Utile pour **évaluer** notre parseur AN et pour l'historique |
| **Quotebank / Quobert** | Méthode, code | ⚠️ voir le dépôt `epfl-dlab/Quotebank` | Inspiration pour l'extraction (V2) ; **le corpus est en anglais**, donc peu utile pour les données ; leur jointure Wikidata des locuteurs est un bon modèle |
| **FRACAS** | Données d'évaluation | Accès restreint | Évaluer l'extraction des citations françaises (V2) |
| **X-Stance** | Données d'évaluation | CC BY-NC 4.0 | Baseline de position multilingue, **pour la recherche uniquement** |
| **CaptainFact** | Code (Elixir) et modèle produit | AGPL-3.0 | Modèle de réputation et de privilèges, interface d'annotation vidéo horodatée. Dernier push en octobre 2024 : projet en sommeil |
| **Community Notes (X)** | Code (Python) | Apache 2.0 | Référence pour l'algorithme de pont (voir §2.10) |
| **Wikidata** | Données | CC0 | Identifiants des personnes, partis (avec dates), fonctions, liens vers les identifiants AN et Sénat |

---

## 2.13 Outillage de développement

| Outil | Version observée | Rôle |
|---|---|---|
| Python | 3.13 | Langage (3.14 est sortie, mais attendre le support complet de PyTorch et des dépendances ML ⚠️) |
| **uv** | 0.12.x | Paquets, environnements virtuels, verrou, espaces de travail |
| **Ruff** | 0.16.x | Linter et formateur |
| **mypy --strict** (+ plugin pydantic) | 1.x | Typage, appliqué par la CI |
| ty (Astral) | 0.0.9x, **bêta** | ty utilise un versionnement en 0.0.x, n'a pas encore d'API stable, et peut changer de comportement entre deux versions. À essayer dans l'éditeur ; pas encore bloquant en CI |
| pytest + pytest-asyncio + hypothesis + testcontainers | — | Tests |
| import-linter | — | Faire respecter les frontières de l'architecture hexagonale |
| pre-commit | — | Hooks Git |
| pnpm + TypeScript strict + ESLint + Prettier + Vitest + Playwright | — | Frontend |

> Note de gouvernance : Astral (uv, Ruff, ty) a annoncé son rachat par OpenAI en 2026. Les outils restent sous licence MIT/Apache 2.0, donc le risque est faible. À surveiller.

---

## Sources

Voir les citations dans le texte ; principaux liens consultés :
- Voxtral Transcribe 2 : https://mistral.ai/news/voxtral-transcribe-2 — Tarifs Mistral : https://mistral.ai/pricing
- pyannote community-1 : https://huggingface.co/pyannote/speaker-diarization-community-1 — WhisperX : https://github.com/m-bain/whisperX
- Parakeet TDT 0.6B v3 : https://build.nvidia.com/nvidia/parakeet-tdt-0_6b/modelcard
- Guide PO Token de yt-dlp : https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide
- Qwen3 Embedding : https://qwenlm.github.io/blog/qwen3-embedding — pgvector : https://github.com/pgvector/pgvector
- pg_textsearch : https://www.postgresql.org/about/news/pg_textsearch-v10-3264 — ParadeDB : https://pgxn.org/dist/pg_search/
- Procrastinate : https://procrastinate.readthedocs.io — FastAPI Users : https://pypi.org/project/fastapi-users/
- Community Notes : https://github.com/twitter/communitynotes — documentation de classement : https://communitynotes.x.com/guide/en/under-the-hood/ranking-notes
- vie-publique (spécifications DILA) : https://echanges.dila.gouv.fr/OPENDATA/DISCOURS_PUBLICS/ — Comptes rendus de l'AN : https://www.data.gouv.fr/datasets/comptes-rendus-des-debats-de-l-assemblee-nationale
- ParlaMint : https://github.com/clarin-eric/ParlaMint — Quotebank : https://zenodo.org/records/4277311 — FRACAS : https://aclanthology.org/2024.lrec-main.654 — X-Stance : https://github.com/ZurichNLP/xstance
- CaptainFact : https://github.com/CaptainFact/captain-fact-api — NosDéputés : https://github.com/regardscitoyens/nosdeputes.fr
- trafilatura : https://github.com/adbar/trafilatura — API SPN2 : https://docs.google.com/document/d/1Nsv52MvSjbLb2PCpHlat0gkzw0EvtSgpKHu4mk0MnrA
- Langfuse et résidence des données dans l'UE : https://langfuse.com/resources/engineering/langfuse-eu-data-residency-gdpr
- Prix Hetzner 2026 : https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/ — Scaleway : https://www.scaleway.com/en/pricing/virtual-instances/
- ty : https://docs.astral.sh/ty/ — Next.js : https://nextjs.org/blog


---

# 3. Architecture

## 3.1 Vue d'ensemble

```mermaid
flowchart LR
    subgraph Sources["Sources externes"]
        VP["vie-publique.fr<br/>JSON DILA"]
        AN["Assemblée nationale<br/>XML comptes rendus"]
        POD["Podcasts RSS / YouTube"]
        WD["Wikidata"]
        CONTRIB["Contributeurs (V2)"]
    end

    subgraph Local["Poste du mainteneur"]
        FETCH["paroles media fetch<br/>(yt-dlp, IP résidentielle)"]
    end

    subgraph VPS["VPS UE - Docker Compose"]
        CADDY["Caddy<br/>TLS + reverse proxy"]
        WEB["web<br/>Next.js 16 SSR"]
        API["api<br/>FastAPI"]
        WORKER["worker<br/>Procrastinate"]
        PG[("PostgreSQL 18<br/>pgvector + FTS<br/>+ file de tâches")]
    end

    subgraph External["Services externes (UE)"]
        MISTRAL["Mistral API<br/>Voxtral ASR + LLM"]
        WAYBACK["Wayback Machine<br/>SPN2"]
        S3[("Stockage objet<br/>sauvegardes + instantanés privés")]
        LANGFUSE["Langfuse Cloud UE"]
    end

    VP --> WORKER
    AN --> WORKER
    WD --> WORKER
    POD --> FETCH
    FETCH -->|audio| MISTRAL
    FETCH -->|transcription| API
    CONTRIB --> WEB

    CADDY --> WEB
    CADDY --> API
    WEB -->|HTTP JSON / SSE| API
    API --> PG
    WORKER --> PG
    API -->|enfile| PG
    WORKER -->|ASR, position| MISTRAL
    API -->|position à la volée| MISTRAL
    WORKER --> WAYBACK
    WORKER --> S3
    API -. traces .-> LANGFUSE
    WORKER -. traces .-> LANGFUSE
```

Trois processus applicatifs (`web`, `api`, `worker`) et une seule base. `api` et `worker` partagent **le même paquet Python** (`paroles`) : seul le point d'entrée change.

## 3.2 Composants et responsabilités (architecture hexagonale)

```
paroles/
├── domain/        # Entités, objets valeur, règles métier pures, énumérations. AUCUN import d'infra.
├── ports/         # Protocoles (typing.Protocol) : Transcriber, Embedder, Reranker, StanceClassifier,
│                  # TopicAssigner, LexicalIndex, VectorIndex, Archiver, Fetcher, TaskQueue, Clock, Repositories…
├── application/   # Cas d'usage (services) : SearchClaim, IngestSource, SubmitContribution, VerifyContribution…
│                  # Orchestration du domaine via les ports. Pas de SQL, pas de HTTP.
├── adapters/      # Implémentations concrètes des ports
│   ├── db/        #   SQLAlchemy (modèles ORM, dépôts), requêtes de recherche hybride
│   ├── ml/        #   voxtral.py, whisperx.py, qwen3_embedder.py, bge_reranker.py, mistral_stance.py, nli_stance.py
│   ├── sources/   #   vie_publique.py, assemblee_nationale.py, rss_podcast.py, wikidata.py
│   ├── archive/   #   wayback.py, internal_snapshot.py
│   └── queue/     #   procrastinate_queue.py
├── pipelines/     # Étapes idempotentes : fetch → parse → segment → attribute → embed → index → classify_topics
├── api/           # FastAPI : routeurs, schémas Pydantic (DTO), dépendances, gestion d'erreurs
├── worker/        # Point d'entrée Procrastinate, déclaration des tâches (fines enveloppes autour d'application/)
├── community/     # (V3) bridging.py, reputation.py
├── cli/           # Typer : `paroles ingest …`, `paroles media fetch …`, `paroles eval …`, `paroles admin …`
└── settings.py    # pydantic-settings, toute la configuration par variables d'environnement
```

**Règles de dépendance** (vérifiées par `import-linter` en CI) :
- `domain` n'importe rien du projet.
- `ports` → `domain` seulement.
- `application` → `domain`, `ports`.
- `adapters`, `pipelines` → `domain`, `ports`, `application`.
- `api`, `worker`, `cli` → tout le reste, mais `api` n'importe **jamais** un adaptateur ML directement : il passe par l'injection de dépendances (`api/deps.py`).

Conséquence : changer de transcripteur, d'embedder ou de LLM se fait par une ligne de configuration (`STANCE_ENGINE=mistral|nli|openweights`) et un adaptateur, sans toucher au métier.

| Composant | Responsabilité | Ne fait pas |
|---|---|---|
| `web` (Next.js) | Rendu, accessibilité, SEO des profils, interface de recherche et de contribution | Aucun accès à la base, aucune logique métier |
| `api` (FastAPI) | Lecture, recherche hybride, orchestration de la classification de position à la volée (avec cache), réception des signalements, contributions et droits de réponse | Pas d'ingestion lourde ni d'ASR |
| `worker` | Ingestion, segmentation, embeddings, thèmes, archivage, vérifications automatiques, scoring communautaire (nocturne) | Pas de rendu |
| PostgreSQL | Source de vérité unique : données, versions, index plein texte et vectoriel, file de tâches | — |
| CLI | Opérations du mainteneur : imports, récupération locale des médias, évaluation, administration | — |

## 3.3 Flux de données

### 3.3.1 Ingestion (texte : vie-publique, AN)

```mermaid
sequenceDiagram
    participant CLI as CLI / Cron
    participant Q as File (Procrastinate)
    participant W as Worker
    participant DB as PostgreSQL
    CLI->>Q: defer ingest_batch(source=vie_publique, since=…)
    Q->>W: ingest_batch
    W->>W: fetch (HTTP, ETag/If-Modified-Since) + checksum
    W->>DB: INSERT ingestion_run, raw_document (hash, url, license)
    W->>W: parse → turns (locuteur, texte) / filtre persons.yaml
    W->>DB: Contribution(bot) → auto-checks → Source + Statement (niveau "official")
    W->>Q: defer segment(statement_ids)
    Q->>W: segment → Passages (+ ordinal, prev/next)
    W->>Q: defer embed(passage_ids) / defer assign_topics(passage_ids)
```

Points clés :
- **Idempotence** : clé naturelle `(source_kind, external_id)` ; on relance sans doublon ; `content_hash` détecte les modifications à la source (et crée une nouvelle `revision`).
- **Tours de parole** : un « discours » vie-publique de type *entretien* contient les questions du journaliste. Le parseur produit des **tours** (`Turn(speaker_raw, text)`), et seuls les tours de la personne deviennent des `Statement`. Les questions sont conservées comme **contexte** (`context_role = "interviewer"`).

### 3.3.2 Transcription (audio)

```mermaid
sequenceDiagram
    participant L as Poste local (CLI)
    participant ASR as Voxtral API
    participant A as API
    participant W as Worker
    participant Adm as Admin (interface)
    L->>L: fetch audio (RSS ou yt-dlp) → fichier temporaire
    L->>ASR: transcribe(diarize=true, timestamps=word)
    ASR-->>L: segments (speaker_label, start_ms, end_ms, words)
    L->>A: POST /admin/transcripts (source_url, published_at, segments, engine_version)
    L->>L: supprime l'audio
    A->>W: defer attribute_speakers(transcript_id)
    W->>W: indices textuels (LLM) + empreintes vocales (option) + invités annoncés
    W->>A: SpeakerAttribution(label→person, confidence, evidence) statut=proposed
    Adm->>A: valide / corrige (1 décision par locuteur et par épisode)
    A->>W: defer materialize_statements(transcript_id) → Statements + segmentation
```

### 3.3.3 Segmentation

- Unité de recherche = **`Passage`** : 2 à 5 phrases (~60 à 180 mots), découpé sur des frontières de phrases (segmenteur spaCy FR ou `pysbd` ⚠️), **sans chevauchement de texte** : on reconstitue le contexte via `prev_passage_id` / `next_passage_id`, et non par duplication.
- Le **contexte affiché** = N passages avant et après dans la même prise de parole, plus, pour un entretien ou un débat, le dernier tour de l'interlocuteur (la question posée).
- Chaque passage garde ses **positions de caractères** dans la prise de parole (texte) ou ses **millisecondes** (audio) : l'horodatage du lien source se calcule de là (`?t=1234`).

### 3.3.4 Indexation

- `passage.tsv` : `to_tsvector('paroles_fr', unaccent(text))` (configuration FTS française personnalisée), avec un index GIN.
- `passage.embedding` : `halfvec(1024)`, index HNSW (`m=16`, `ef_construction=64`), cosinus.
- `passage.embedding_model` : nom du modèle et révision. Une ré-indexation = une nouvelle colonne ou une nouvelle table selon l'ADR, **jamais** un mélange de modèles dans un même index.

### 3.3.5 Recherche par affirmation

```mermaid
sequenceDiagram
    participant U as Navigateur
    participant A as API
    participant DB as PostgreSQL
    participant LLM as Mistral
    U->>A: POST /v1/claims/search {person_id, hypothesis, filters}
    A->>A: normalise l'hypothèse, hash / vérifie le cache (claim_query)
    A->>DB: lexical top 100 (FTS, filtré person_id) ∥ vecteur top 100 (HNSW, iterative_scan)
    A->>A: fusion RRF → top 50 → reranker (CPU) → top 20
    A-->>U: 202 {query_id} + flux SSE
    loop par lot de 5 passages
        A->>DB: stance_judgment en cache ?
        A->>LLM: classify(hypothesis, passage, context) [sinon]
        A->>DB: INSERT stance_judgment
        A-->>U: SSE event: passage + label + span + confiance
    end
    A-->>U: SSE done {method_version, coverage_stats}
```

- Les passages `off_topic` sont écartés de l'affichage, mais comptés dans les statistiques de transparence (« 20 passages examinés, 7 jugés hors sujet »).
- `method_version` = `{retrieval: "hybrid-rrf@1", embedder: "qwen3-0.6b@<rev>", reranker: "bge-v2-m3@<rev>", stance: "mistral-small@<date>/prompt@3"}`, affiché en pied de page et lié à la méthodologie.

### 3.3.6 Classification des thèmes

Tâche nocturne et incrémentale : similarité entre l'embedding du passage et les centroïdes des thèmes (définitions rédigées, plus 10 à 30 exemples annotés par thème). Les cas proches du seuil sont arbitrés par le LLM (étiquette uniquement). Résultat : `passage_topic(passage_id, topic_id, score, method_version)`.

## 3.4 Modèle de données

> Notation : PK = clé primaire, FK = clé étrangère. Identifiants en `uuid` v7 (triables dans le temps). Tous les horodatages en `timestamptz` UTC. Les tables marquées 🕓 sont **versionnées** (voir §3.4.9).

### 3.4.1 Personnes et éditeurs

```sql
person 🕓 (
  id uuid PK,
  wikidata_qid text UNIQUE NOT NULL,      -- ex. Q12345 ; source d'autorité
  display_name text NOT NULL,
  aliases text[] NOT NULL DEFAULT '{}',   -- graphies, noms d'usage
  an_actor_ref text UNIQUE,               -- identifiant AN « PAxxxx »
  senat_ref text UNIQUE,
  kind person_kind NOT NULL,              -- politician | scientist | intellectual | other
  is_in_mvp_scope boolean NOT NULL DEFAULT false,
  created_at, updated_at
)
person_affiliation (                     -- partis, groupes, fonctions, bornés dans le temps (depuis Wikidata)
  id uuid PK, person_id FK, org_wikidata_qid text, org_label text,
  role text,                              -- member | president | minister_of_x …
  start_date date, end_date date, source text DEFAULT 'wikidata'
)
publisher 🕓 (                           -- éditeur ou diffuseur d'une source
  id uuid PK, name text, domain text UNIQUE, wikidata_qid text,
  kind publisher_kind,                    -- official | parliament | media | podcast | social_platform | other
  trust_tier trust_tier NOT NULL,         -- official | identified_media | unverified
  allowlisted_for_av boolean DEFAULT false
)
```

### 3.4.2 Sources, archives et transcriptions

```sql
source 🕓 (
  id uuid PK,
  kind source_kind NOT NULL,              -- speech_text | parliament_record | audio | video | press_article | social_post
  canonical_url text NOT NULL,
  external_id text,                       -- id vie-publique, id de séance AN, guid RSS…
  publisher_id FK publisher,
  title text, published_at timestamptz, language text DEFAULT 'fr',
  license text,                           -- 'etalab-2.0', 'unknown', 'all-rights-reserved'…
  content_hash text,                      -- sha256 du contenu normalisé récupéré
  retrieved_at timestamptz,
  origin origin_kind NOT NULL,            -- bulk_import | contribution
  UNIQUE (kind, external_id)
)
source_archive (
  id uuid PK, source_id FK,
  provider archive_provider,              -- wayback | internal_snapshot
  archive_url text,                       -- public pour wayback, NULL pour l'interne
  storage_key text,                       -- clé du stockage objet privé (interne)
  sha256 text, captured_at timestamptz, status archive_status   -- pending | ok | failed
)
transcript (
  id uuid PK, source_id FK, engine text, engine_version text,
  diarization_engine text, created_at, raw jsonb -- réponse brute (traçabilité)
)
transcript_segment (
  id uuid PK, transcript_id FK, ordinal int, speaker_label text,
  start_ms int, end_ms int, text text
)
speaker_attribution 🕓 (
  id uuid PK, transcript_id FK, speaker_label text, person_id FK NULL,
  role speaker_role,                      -- subject | interviewer | other_guest | unknown
  method text,                            -- text_cues | voiceprint | metadata | manual
  confidence real, evidence jsonb,
  status attribution_status,              -- proposed | validated | rejected
  validated_by FK app_user NULL, validated_at
)
```

### 3.4.3 Prises de parole, passages et contexte

```sql
statement 🕓 (                           -- « prise de parole » : intervention continue d'UNE personne dans UNE source
  id uuid PK, source_id FK, person_id FK,
  text text NOT NULL,                     -- verbatim (citation directe uniquement)
  char_start int, char_end int,           -- position dans le texte source (texte)
  start_ms int, end_ms int,               -- position dans le média (audio/vidéo)
  spoken_at timestamptz,                  -- date de la prise de parole (≠ date de publication)
  is_direct_quote boolean NOT NULL DEFAULT true,  -- CHECK (is_direct_quote) au MVP
  attribution_confidence real,
  verification_level verification_level NOT NULL, -- official | auto_verified | human_verified | pending | rejected
  visibility visibility NOT NULL,         -- public | hidden_pending | hidden_moderated | removed_legal
  contribution_id FK contribution,        -- d'où elle vient (y compris l'import par robot)
  current_revision int NOT NULL DEFAULT 1
)
context_turn (                            -- tours d'autres locuteurs (questions, interruptions) qui donnent le contexte
  id uuid PK, source_id FK, ordinal int, speaker_raw text, person_id FK NULL,
  role speaker_role, text text, char_start int, char_end int, start_ms int, end_ms int
)
passage (
  id uuid PK, statement_id FK, ordinal int,
  text text NOT NULL, char_start int, char_end int, start_ms int, end_ms int,
  prev_passage_id uuid, next_passage_id uuid,
  tsv tsvector,                           -- GIN
  embedding halfvec(1024),                -- HNSW
  embedding_model text,
  person_id uuid NOT NULL, spoken_at timestamptz,  -- dénormalisés pour filtrer la recherche
  is_searchable boolean NOT NULL          -- = statement.visibility = 'public'
)
topic (id uuid PK, slug text UNIQUE, label_fr text, definition_fr text, parent_id uuid NULL, taxonomy_version text)
passage_topic (passage_id FK, topic_id FK, score real, method_version text, PRIMARY KEY (passage_id, topic_id))
```

### 3.4.4 Recherche et classification (cache, traçabilité)

```sql
claim_query (
  id uuid PK, person_id FK, hypothesis_raw text, hypothesis_norm text,
  hypothesis_hash text, method_version jsonb, created_at,
  client_fingerprint_hash text            -- anti-abus (haché, salé, conservé 30 jours)
)
stance_judgment (
  id uuid PK, passage_id FK, hypothesis_hash text,
  label stance_label,                     -- supports | contradicts | nuanced | off_topic
  flags text[],                           -- reported_speech, irony_suspected, conditional, question, negation_scope
  confidence real, evidence_char_start int, evidence_char_end int,
  engine text, engine_version text, prompt_version text, created_at,
  UNIQUE (passage_id, hypothesis_hash, engine, engine_version, prompt_version)
)
stance_feedback (                         -- « Ce classement me semble faux »
  id uuid PK, stance_judgment_id FK, suggested_label stance_label, comment text, created_at, user_id NULL
)
```

### 3.4.5 Contributions et vérifications (créées dès le MVP, utilisées par le robot d'import)

```sql
contribution (
  id uuid PK, contributor_id FK app_user,  -- le robot d'import est un app_user de kind=bot
  kind contribution_kind,                 -- add_source | add_statement | correct_statement | fix_attribution | add_context
  payload jsonb NOT NULL,                 -- validé par un schéma Pydantic versionné (payload_schema_version)
  payload_schema_version int,
  status contribution_status,             -- voir la machine à états §3.6
  target_type text, target_id uuid,       -- pour les corrections
  created_at, decided_at, decision_reason text
)
verification_check (
  id uuid PK, contribution_id FK,
  kind check_kind,                        -- url_reachable | text_match | asr_match | archive_created
                                          -- | duplicate | publisher_allowlist | speaker_identity | schema_valid
  result check_result,                    -- pass | fail | needs_review | error
  score real, details jsonb, engine text, engine_version text, created_at
)
```

### 3.4.6 Utilisateurs, votes et réputation (V2/V3 ; tables créées au MVP)

```sql
app_user (
  id uuid PK, kind user_kind,             -- human | bot | admin
  handle text UNIQUE, email_hash text, email_encrypted bytea,  -- e-mail chiffré (pgcrypto ou clé applicative)
  created_at, deleted_at, roles text[]
)
review_vote (
  id uuid PK, contribution_id FK, voter_id FK app_user,
  helpful boolean, reasons text[], created_at,
  UNIQUE (contribution_id, voter_id)
)
rater_factor (user_id FK, model_run_id FK, intercept real, factor real)     -- sorties de la factorisation (V3)
contribution_score (contribution_id FK, model_run_id FK, intercept real, factor real, status_proposed text)
scoring_run (id uuid PK, algo_version text, params jsonb, started_at, finished_at, stats jsonb)
reputation (user_id PK FK, contributor_score real, rater_helpfulness real, privileges text[], updated_at)
```

### 3.4.7 Signalements, modération et droit de réponse

```sql
report (                                  -- notification de contenu (DSA art. 16) ou signalement simple
  id uuid PK, target_type text, target_id uuid,
  category report_category,               -- defamation | wrong_attribution | out_of_context | not_a_quote
                                          -- | privacy | copyright | other_illegal | other
  explanation text NOT NULL,
  reporter_name text, reporter_email_encrypted bytea,   -- requis pour certaines catégories (DSA art. 16.2)
  good_faith_declared boolean,
  status report_status,                   -- received | acknowledged | in_review | actioned | rejected
  created_at, acknowledged_at, decided_at
)
moderation_action (                        -- exposé des motifs (DSA art. 17)
  id uuid PK, report_id FK NULL, target_type, target_id,
  action moderation_action_kind,          -- hide | restore | remove_legal | relabel | correct_attribution
  facts_and_circumstances text, legal_or_policy_ground text,
  automated boolean, decided_by FK app_user, created_at,
  notified_at timestamptz                 -- notification au contributeur concerné
)
right_of_reply (
  id uuid PK, person_id FK, target_type text, target_id uuid NULL,
  requester_name text, requester_capacity text,  -- la personne ou son représentant mandaté
  identity_check jsonb,                   -- moyen de vérification (e-mail officiel, courrier signé…)
  text text NOT NULL, status reply_status,   -- received | verified | published | refused
  received_at, published_at, refusal_reason text
)
```

### 3.4.8 Ingestion et exploitation

```sql
ingestion_run (id uuid PK, source_kind text, params jsonb, code_version text, started_at, finished_at, stats jsonb, status)
raw_document (id uuid PK, ingestion_run_id FK, url text, external_id text, content_hash text, fetched_at, storage_key text)
pipeline_step (id uuid PK, entity_type text, entity_id uuid, step text, status text, attempts int, last_error text, updated_at)
```

### 3.4.9 Historique des versions et audit

- **`revision`** (en ajout seul) : `(entity_type, entity_id, revision, data jsonb, author_id, contribution_id NULL, reason text, created_at)`, avec `PRIMARY KEY (entity_type, entity_id, revision)`. Chaque écriture sur une table 🕓 passe par le dépôt applicatif, qui écrit l'instantané **dans la même transaction**. Pourquoi pas des déclencheurs SQL : on garde l'auteur et le motif, et on teste plus facilement en Python.
- **`audit_event`** (en ajout seul) : actions sensibles (connexions d'administrateur, modération, changements de configuration ML, exports).
- Droits SQL : le rôle applicatif n'a **pas** `UPDATE` ni `DELETE` sur `revision` et `audit_event`.
- Suppression pour raison légale (`removed_legal`) : on retire le texte des instantanés publics, mais on garde une trace minimale (identifiant, motif, date) pour justifier la décision.

## 3.5 API principales (`/v1`, JSON, OpenAPI généré)

| Méthode et chemin | Rôle | Phase |
|---|---|---|
| `GET /v1/persons?q=&kind=&party=` | Recherche de personnes (nom, alias) | MVP |
| `GET /v1/persons/{id}` | Fiche : identité Wikidata, affiliations datées, statistiques de couverture | MVP |
| `GET /v1/persons/{id}/topics` | Thèmes et nombre de passages par thème | MVP |
| `GET /v1/persons/{id}/timeline?topic=&from=&to=&cursor=` | Frise des prises de parole | MVP |
| `POST /v1/claims/search` | `{person_id, hypothesis, filters{from,to,source_kinds,topics}}` → `202 {query_id}` | MVP |
| `GET /v1/claims/{query_id}/stream` | SSE : `passage_classified`, `progress`, `done` | MVP |
| `GET /v1/claims/{query_id}` | Résultat complet mis en cache (pour un partage par lien opaque) | MVP |
| `GET /v1/statements/{id}` | Prise de parole + contexte + source + archives + niveau de vérification | MVP |
| `GET /v1/statements/{id}/revisions` | Historique des versions | MVP |
| `GET /v1/sources/{id}` | Métadonnées de la source, archives, prises de parole liées | MVP |
| `POST /v1/stance-feedback` | Signaler un classement erroné | MVP |
| `POST /v1/reports` | Notification DSA (formulaire structuré) | MVP |
| `POST /v1/replies` | Demande de droit de réponse | MVP (traitement manuel) |
| `GET /v1/methodology` | Versions des modèles et prompts, métriques publiées, couverture par famille politique | MVP |
| `POST /v1/contributions` | Soumettre une contribution (source, prise de parole, correction) | V2 |
| `GET /v1/contributions/{id}` | État, vérifications, historique | V2 |
| `GET /v1/review/queue` | File de relecture (filtrée par privilèges) | V3 |
| `POST /v1/contributions/{id}/votes` | Vote utile / pas utile, avec motifs | V3 |
| `/admin/*` | Transcriptions, validation des attributions, modération, annotation | MVP (admin) |

Conventions : pagination par curseur, erreurs au format `application/problem+json` (RFC 9457), limitation de débit par IP sur `POST /v1/claims/search`, en-tête `X-Method-Version` sur toutes les réponses de recherche.

## 3.6 Comment le MVP accueille la plateforme collaborative sans réécriture

1. **Même chemin d'entrée pour tout le monde.** Chaque prise de parole naît d'une `Contribution`. Au MVP, le contributeur est un `app_user(kind=bot)` (`bot:vie-publique`, `bot:an`, `bot:podcast`). Ses contributions passent par la **même machine à états** et les **mêmes vérifications** (schéma valide, doublon, éditeur de confiance). Les règles de publication diffèrent selon le `trust_tier` (« officiel » → publication automatique).
2. **Machine à états unique** (dans `domain/contribution.py`, testée de façon exhaustive) :

```mermaid
stateDiagram-v2
    [*] --> submitted
    submitted --> auto_checking
    auto_checking --> auto_rejected: échec bloquant (pas de source, texte absent…)
    auto_checking --> published: trust_tier=official ET toutes les vérifications passent
    auto_checking --> awaiting_review: sinon
    awaiting_review --> published: décision humaine (V2) / algorithme de pont (V3)
    awaiting_review --> rejected
    published --> under_dispute: signalement recevable
    under_dispute --> published
    under_dispute --> hidden_moderated
    submitted --> withdrawn
    auto_rejected --> [*]
    rejected --> [*]
```

3. **Les vérifications sont des plugins** (`ports.VerificationCheck`) : la V2 ajoute `text_match` et `asr_match` sans modifier le flux.
4. **Les tables `app_user`, `review_vote`, `reputation`, `report`, `right_of_reply` et `revision` existent dès le MVP** (migrations initiales). La V2/V3 ajoute des routes et de l'interface, pas un nouveau schéma.
5. **Le niveau de confiance et la visibilité sont des champs de premier ordre** de `statement`, déjà filtrés par toutes les requêtes de lecture du MVP (`is_searchable`). Ajouter des contributions « en attente » ne change aucune requête.
6. **L'API est versionnée (`/v1`)** et le front n'en connaît que le contrat OpenAPI : l'interface de contribution est un nouvel écran sur des routes existantes.

## 3.7 Deux couches de données : collectées et communautaires (ADR-0009)

### 3.7.1 Principe

```mermaid
flowchart TB
    subgraph CUR["Couche collectée (layer = curated)"]
        A1["Importeurs par pays<br/>FR : vie-publique, AN<br/>plus tard : ParlaMint, Parlement européen, Hansard…"]
    end
    subgraph COM["Couche communautaire (layer = community)"]
        B1["Utilisateurs<br/>personnalités + prises de parole + URL source"]
    end
    A1 --> P["Même pipeline : Contribution → vérifications automatiques → décision de publication"]
    B1 --> P
    P --> D{"Résultat"}
    D -->|"official / trouvée"| PUB["Publié<br/>étiquette selon la vérification"]
    D -->|"non vérifiable"| HID["Publié, masqué par défaut<br/>« Non vérifiée, ajoutée par @pseudo »"]
    D -->|"contradiction"| REV["Non publié<br/>file de revue"]
    D -->|"pas de source / personne privée"| REJ["Refusé"]
```

Les deux couches partagent **le même schéma, le même pipeline et la même recherche**. Ce qui change : la politique de publication, l'étiquette affichée et le filtre par défaut. Rien n'est à réécrire par rapport au §3.6 : la couche communautaire est la V2 telle qu'elle était prévue, avec une décision de publication moins stricte.

### 3.7.2 Changements dans le modèle de données (à intégrer dès S01)

```sql
-- sur person, source, statement
layer data_layer NOT NULL                -- curated | community

-- person : ouverture internationale et ajout par les utilisateurs
person.country_codes text[]              -- ISO 3166-1 (depuis Wikidata P27), ex. {FR}
person.languages text[]                  -- langues de prise de parole attendues
person.created_by uuid FK app_user       -- bot ou utilisateur
person.status person_status              -- active | proposed | rejected (proposed = sans QID, en revue)
person.public_figure_basis text          -- motif de notoriété : 'wikidata', 'elected_office', 'moderator_decision'

-- statement / passage : multilingue
statement.language text NOT NULL         -- BCP-47 (détection automatique + correction)
passage.language text NOT NULL           -- détermine la configuration FTS utilisée

-- niveau de vérification étendu
verification_level : official | auto_verified | quote_found_unrated_source
                   | unverifiable | human_verified | pending | rejected

-- responsabilité du contributeur
app_user.public_profile boolean DEFAULT true
user_stats (user_id PK, contributions_total, published, contested, removed, updated_at)   -- vue matérialisée
```

Recherche multilingue :
- Les embeddings retenus (Qwen3-Embedding, BGE-M3) sont **multilingues** : une hypothèse en français retrouve un passage en anglais. On garde un seul index vectoriel.
- Plein texte : la configuration FTS est choisie par langue (`french`, `english`, `german`…, et `simple` en repli). La colonne `tsv` est calculée avec la configuration de `passage.language`.
- Classification de position : le prompt reste rédigé dans une seule langue, et **la langue du passage et celle de l'hypothèse sont passées explicitement**. Le jeu d'évaluation devra ajouter un sous-ensemble multilingue avant l'ouverture internationale.
- Affichage : citation **toujours dans sa langue d'origine**. Une traduction automatique peut être proposée, mais elle est clairement marquée « traduction automatique, non contractuelle » et n'est jamais utilisée comme citation.

### 3.7.3 Sources collectées par pays (adaptateurs `adapters/sources/<pays>/`)

| Pays ou zone | Source candidate | Remarques |
|---|---|---|
| France (MVP) | vie-publique (DILA), Assemblée nationale, (Sénat) | Licence Ouverte |
| 29 parlements européens | **ParlaMint** (CLARIN, TEI, métadonnées des orateurs) | ⚠️ couverture et dates à vérifier par pays ; utile pour l'historique |
| Union européenne | Comptes rendus in extenso du Parlement européen | ⚠️ conditions de réutilisation à vérifier |
| Royaume-Uni | Hansard (API officielle) | ⚠️ licence (Open Parliament Licence) à vérifier |
| États-Unis | Congressional Record (govinfo) | Domaine public fédéral ⚠️ |
| Autres | Sites officiels des gouvernements | Adaptateur par source, ajouté via un ADR |

Chaque nouveau pays = un adaptateur, des fixtures et un test de parseur, plus une entrée dans `publishers.yaml` avec son `trust_tier` et sa licence. **Le cœur (pipeline, recherche, interface) ne change pas.**

### 3.7.4 Responsabilité et profils publics

- `GET /v1/users/{handle}` : pseudonyme, date d'inscription, statistiques (publiées, contestées, retirées), liste paginée de toutes les contributions avec leur statut.
- Chaque carte de prise de parole communautaire affiche « Ajoutée par @pseudo », le niveau de vérification et la date.
- **Limites assumées** : un profil public responsabilise un contributeur de bonne foi, pas un compte jetable. D'où les garde-fous suivants :
  - quotas croissants avec l'ancienneté et le taux de contributions non contestées ;
  - les contributions non vérifiables d'un compte de moins de N jours ou sans historique restent en `pending` ;
  - retrait en masse possible de toutes les contributions d'un compte identifié comme malveillant (journalisé, motivé).
- Le profil public ne montre jamais l'e-mail ni l'adresse IP. Le pseudonymat est permis, mais l'identité reste connue de l'éditeur pour répondre à une réquisition (⚠️ à valider : obligations de conservation des données d'identification des hébergeurs en France).


---

# 4. Qualité et maintenabilité

## 4.1 Structure du dépôt : un monorepo, et pourquoi

**Choix : un seul dépôt** contenant le backend Python, le frontend et les données de référence.
- Une personne seule : un seul endroit pour les issues, la CI et les ADR.
- Le contrat API (OpenAPI) est généré par le backend et consommé par le frontend **dans le même commit**. La CI échoue si le client TypeScript n'est pas régénéré.
- Claude Code voit tout le contexte (modèle de données, API, front) dans une seule session.
- Pas d'espace de travail uv multi-paquets : **un seul paquet Python**, dont les frontières internes sont imposées par `import-linter`. Plus simple qu'un espace de travail, et tout aussi strict.

```
paroles/
├── CLAUDE.md
├── README.md                      # Présentation (FR) + démarrage rapide
├── LICENSE                        # AGPL-3.0 (code)
├── DATA_LICENSE.md                # ODbL 1.0 (base) + DbCL (contenus) + exceptions
├── Makefile                       # make up / test / lint / eval / …
├── docker-compose.yml             # dev : db, api, worker, web
├── docker-compose.prod.yml        # surcharges prod : caddy, images GHCR, pas de montage de code
├── .env.example                   # TOUTES les variables documentées, aucune valeur secrète
├── .pre-commit-config.yaml
├── .github/workflows/{ci.yml,eval.yml,deploy.yml}
├── .claude/                       # settings.json, hooks/, agents/, skills/
├── backend/
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── alembic.ini
│   ├── migrations/                # Alembic
│   ├── src/paroles/               # cf. architecture.md §3.2
│   └── tests/
│       ├── unit/                  # domaine, application (faux ports), parseurs
│       ├── integration/           # Postgres réel (testcontainers), API (httpx), dépôts
│       ├── contract/              # tests de contrat des ports (chaque adaptateur passe la même suite)
│       ├── fixtures/              # extraits réels anonymisés : JSON vie-publique, XML AN, segments ASR
│       └── cassettes/             # réponses LLM/ASR enregistrées (vcrpy / pytest-recording)
├── frontend/
│   ├── package.json, pnpm-lock.yaml, tsconfig.json, next.config.ts
│   ├── src/app/                   # routes App Router
│   ├── src/components/
│   ├── src/lib/api/               # client généré (openapi-typescript) — NE PAS ÉDITER
│   └── tests/{unit,e2e}/
├── data/
│   ├── registry/
│   │   ├── persons.yaml           # 30 personnalités, QID, grille d'équilibre
│   │   ├── publishers.yaml        # éditeurs + trust_tier + liste blanche AV
│   │   └── topics.yaml            # taxonomie contrôlée versionnée
│   └── demo/                      # petit jeu de démo (3 personnes) pour `make up`
├── evals/
│   ├── datasets/
│   │   ├── stance_v1/{dev.jsonl,test.jsonl,DATASHEET.md}
│   │   └── retrieval_v1/{queries.jsonl,qrels.jsonl}
│   ├── annotation/GUIDE.md
│   ├── configs/*.yaml             # une config par système évalué
│   └── results/                   # JSON horodatés + LEADERBOARD.md généré
├── notebooks/                     # exploration uniquement (BERTopic…), jamais importés par le code
└── docs/
    ├── 01-hypotheses.md … 10-licensing.md   # ce dossier de cadrage
    ├── methodology.md             # publique (FR), servie par le site
    └── adr/0000-template.md …
```

## 4.2 Conventions de code et typage strict

**Python**
- Python 3.13, `from __future__ import annotations` inutile (3.13) ; **mypy `--strict`** avec le plugin Pydantic ; zéro `Any` implicite ; `# type: ignore[code]` toujours avec un code et une justification.
- Domaine : `@dataclass(frozen=True, slots=True)` ou modèles Pydantic `frozen=True` ; identifiants typés (`PersonId = NewType("PersonId", UUID)`).
- Ports : `typing.Protocol`, avec `@runtime_checkable` seulement si nécessaire.
- Erreurs : une hiérarchie `paroles.domain.errors.DomainError` ; aucune exception d'adaptateur ne remonte non traduite jusqu'à l'API.
- Asynchrone de bout en bout dans l'API ; CPU lourd (reranker, embeddings) via `anyio.to_thread.run_sync` avec un pool limité.
- Docstrings au format Google sur l'API publique des modules ; commentaires en anglais.
- Nommage : `snake_case`, modules courts, pas de `utils.py` fourre-tout.
- Configuration : uniquement via `paroles.settings.Settings` (pydantic-settings) ; **aucune** lecture d'`os.environ` ailleurs.

**TypeScript**
- `strict: true`, `noUncheckedIndexedAccess: true`, `exactOptionalPropertyTypes: true`.
- Les types d'API viennent **uniquement** du client généré.
- Composants serveur par défaut ; `"use client"` seulement si nécessaire.
- Tous les textes d'interface passent par un module de chaînes FR (`src/i18n/fr.ts`), relu par le sous-agent `neutrality-reviewer`.

## 4.3 Linting et formatage

`backend/pyproject.toml` (extrait) :

```toml
[project]
name = "paroles"
requires-python = ">=3.13,<3.14"
dependencies = [
  "fastapi", "uvicorn[standard]", "pydantic>=2", "pydantic-settings",
  "sqlalchemy[asyncio]>=2", "alembic", "psycopg[binary,pool]>=3", "pgvector",
  "procrastinate", "httpx", "structlog", "typer", "tenacity",
  "trafilatura", "rapidfuzz", "jiwer", "orjson",
]

[project.optional-dependencies]
ml = ["torch", "sentence-transformers", "transformers"]   # installé dans l'image worker et en local
mistral = ["mistralai"]

[project.scripts]
paroles = "paroles.cli.main:app"

[dependency-groups]
dev = [
  "pytest", "pytest-asyncio", "pytest-cov", "pytest-recording", "hypothesis",
  "testcontainers[postgres]", "mypy", "import-linter", "ruff", "pre-commit",
  "types-pyyaml",
]

[tool.ruff]
line-length = 100
target-version = "py313"
src = ["src", "tests"]

[tool.ruff.lint]
select = ["E","W","F","I","B","UP","N","S","C4","SIM","RUF","PL","PT","ASYNC","DTZ","T20","ERA","TRY","ANN","FBT"]
ignore = ["PLR0913", "TRY003", "ANN401"]
[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101", "ANN", "PLR2004"]
"migrations/**" = ["ANN", "ERA"]

[tool.ruff.format]
quote-style = "double"
docstring-code-format = true

[tool.mypy]
strict = true
python_version = "3.13"
plugins = ["pydantic.mypy"]
warn_unreachable = true
[[tool.mypy.overrides]]
module = ["procrastinate.*", "trafilatura.*", "jiwer.*", "pgvector.*"]
ignore_missing_imports = true

[tool.pytest.ini_options]
asyncio_mode = "auto"
addopts = "-ra --strict-markers --strict-config"
markers = [
  "slow: tests > 2 s",
  "integration: nécessite Docker (Postgres)",
  "ml: charge un vrai modèle",
  "live: appelle une API externe réelle (jamais en CI par défaut)",
]
filterwarnings = ["error"]

[tool.coverage.report]
fail_under = 80
exclude_also = ["if TYPE_CHECKING:", "raise NotImplementedError"]

[tool.importlinter]
root_package = "paroles"
[[tool.importlinter.contracts]]
name = "Hexagonal layers"
type = "layers"
layers = ["paroles.api | paroles.worker | paroles.cli", "paroles.pipelines | paroles.adapters", "paroles.application", "paroles.ports", "paroles.domain"]
[[tool.importlinter.contracts]]
name = "API never imports ML adapters directly"
type = "forbidden"
source_modules = ["paroles.api"]
forbidden_modules = ["paroles.adapters.ml"]
```

> ⚠️ Les versions ne sont pas épinglées dans ce document : `uv add` choisit les dernières, et `uv.lock` les fige. Mise à jour mensuelle avec `uv lock --upgrade` et Renovate.

## 4.4 Tests

| Niveau | Outil | Ce qui est testé | Quand |
|---|---|---|---|
| Unitaires | pytest + hypothesis | Domaine (machine à états des contributions, normalisation des hypothèses, RRF, segmentation, correspondance approximative), parseurs sur des fixtures réelles | Chaque commit (Stop hook + pre-commit `pytest -m "not slow and not integration"`) |
| Contrat | pytest paramétré | Chaque adaptateur d'un port passe la même suite (`tests/contract/test_embedder_contract.py` : dimension, normalisation, déterminisme) | CI |
| Intégration | testcontainers (pgvector/pg18), httpx `AsyncClient` | Migrations aller-retour, dépôts, recherche hybride sur un mini-corpus, API de bout en bout avec un LLM factice | CI |
| Régression ML | `paroles eval` sur `evals/datasets/*/dev` + **cassettes** | Les métriques ne descendent pas sous les seuils de `evals/thresholds.yaml` (ex. `stance.macro_f1 ≥ 0.70`, `retrieval.recall@20 ≥ 0.85`, `critical_flip_rate ≤ 0.03`) | CI (sous-ensemble *smoke* avec cassettes, déterministe) ; complet en déclenchement manuel ou hebdomadaire |
| Frontend | Vitest + Testing Library ; Playwright | Composants (affichage côte à côte, absence de verdict) ; parcours E2E recherche → prise de parole → source | CI |
| Neutralité | test statique | Liste de formulations interdites dans les chaînes FR (« soutient », « est favorable à », « pense que » suivis d'un nom…) | CI |

**Règle d'or** : les tests unitaires et la CI n'appellent **jamais** une API externe réelle (marqueur `live`). Les LLM et l'ASR sont remplacés par des faux en mémoire ou des cassettes.

## 4.5 CI/CD (GitHub Actions) et pre-commit

`.pre-commit-config.yaml` :

```yaml
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.16.1            # ⚠️ mettre la dernière ; `pre-commit autoupdate`
    hooks:
      - id: ruff-check
        args: [--fix]
      - id: ruff-format
  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: v5.0.0
    hooks:
      - id: check-yaml
      - id: check-toml
      - id: end-of-file-fixer
      - id: trailing-whitespace
      - id: check-added-large-files
        args: [--maxkb=1024]
      - id: detect-private-key
  - repo: https://github.com/gitleaks/gitleaks
    rev: v8.24.0            # ⚠️ vérifier
    hooks:
      - id: gitleaks
  - repo: local
    hooks:
      - id: mypy
        name: mypy (strict)
        entry: bash -c 'cd backend && uv run mypy src'
        language: system
        pass_filenames: false
        files: ^backend/src/.*\.py$
      - id: lint-imports
        name: import-linter
        entry: bash -c 'cd backend && uv run lint-imports'
        language: system
        pass_filenames: false
        files: ^backend/src/.*\.py$
      - id: frontend-lint
        name: eslint + tsc
        entry: bash -c 'cd frontend && pnpm lint && pnpm typecheck'
        language: system
        pass_filenames: false
        files: ^frontend/.*\.(ts|tsx)$
```

`.github/workflows/ci.yml` (squelette) :

```yaml
name: ci
on: [push, pull_request]
concurrency: { group: ci-${{ github.ref }}, cancel-in-progress: true }
jobs:
  backend:
    runs-on: ubuntu-latest
    defaults: { run: { working-directory: backend } }
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6        # ⚠️ dernière version majeure
        with: { enable-cache: true }
      - run: uv sync --locked --all-groups
      - run: uv run ruff check . && uv run ruff format --check .
      - run: uv run mypy src
      - run: uv run lint-imports
      - run: uv run pytest -m "not live and not ml" --cov=paroles --cov-report=xml
      - run: uv run paroles eval smoke --cassettes   # régression ML déterministe
      - run: uv run python -m paroles.api.export_openapi > ../frontend/openapi.json
      - run: git diff --exit-code ../frontend/openapi.json   # le contrat a-t-il été régénéré ?
  frontend:
    runs-on: ubuntu-latest
    defaults: { run: { working-directory: frontend } }
    steps:
      - uses: actions/checkout@v4
      - uses: pnpm/action-setup@v4
      - uses: actions/setup-node@v4
        with: { node-version: 22, cache: pnpm, cache-dependency-path: frontend/pnpm-lock.yaml }
      - run: pnpm install --frozen-lockfile
      - run: pnpm gen:api && git diff --exit-code src/lib/api
      - run: pnpm lint && pnpm typecheck && pnpm test
  e2e:
    needs: [backend, frontend]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker compose -f docker-compose.yml -f docker-compose.ci.yml up -d --wait
      - run: cd frontend && pnpm install --frozen-lockfile && pnpm exec playwright install --with-deps && pnpm e2e
```

`deploy.yml` : déclenché sur un tag `v*` → construit les images `api`, `worker` et `web` (multi-étapes, utilisateur non root), les pousse sur GHCR, puis se connecte en SSH au VPS : `docker compose pull && docker compose run --rm migrate && docker compose up -d`, et vérifie que `/healthz` répond.

## 4.6 Gestion des secrets et des dépendances

- **Secrets** : `.env` local (ignoré par git), `.env.example` exhaustif. En production, fichier `.env` sur le VPS en `chmod 600`, déposé par Ansible ou à la main, **ou** chiffré dans le dépôt avec **SOPS + age** (recommandé : il est versionné et auditable). Secrets GitHub Actions uniquement pour SSH et GHCR.
- Les secrets sont lus **uniquement** par `Settings` (`SecretStr`) et jamais journalisés (filtre structlog qui masque `*_KEY`, `*_TOKEN` et `password`).
- `gitleaks` en pre-commit et en CI ; hook Claude Code `PreToolUse` qui bloque l'écriture dans `.env*` (voir `.claude/`).
- **Dépendances** : `uv.lock` et `pnpm-lock.yaml` versionnés ; **Renovate** avec regroupement hebdomadaire ; `pip-audit` et `pnpm audit` en CI (non bloquants au début, bloquants avant la mise en ligne publique). Toute nouvelle dépendance doit être justifiée dans la PR ou le commit, avec un ADR si elle est structurante.

## 4.7 Versionnement des données et des modèles

| Objet | Mécanisme |
|---|---|
| Corpus bruts (vie-publique, AN) | **Pas versionnés dans git** : on les retélécharge. `raw_document` stocke l'URL, le hash, la date et la version du code (`ingestion_run`) |
| Jeux d'évaluation (petits, ~1 Mo) | **git** (JSONL) + `DATASHEET.md` + étiquette git `evalset-stance-v1.0`. Le split `test` est **verrouillé** (hook qui bloque toute modification, changement uniquement via une nouvelle version) |
| Registres (`persons.yaml`, `publishers.yaml`, `topics.yaml`) | git, avec revue |
| Modèles tiers (HF) | Révision **épinglée** (hash de commit HF) dans `settings` ; stockée en base avec chaque sortie (`engine_version`) |
| Prompts | Fichiers versionnés `src/paroles/adapters/ml/prompts/stance_v3.md` ; `prompt_version` = nom du fichier + hash court |
| Résultats d'évaluation | `evals/results/<date>_<git-sha>_<system>.json` versionnés, avec `LEADERBOARD.md` régénéré |
| Instantanés de démo | Dump `pg_dump` du jeu de démo publié en release GitHub (pour `make up` sans GPU) |

DVC ou MLflow ne sont pas nécessaires au MVP. À réévaluer dans un ADR si on entraîne des modèles maison (par exemple un classifieur de position distillé).

## 4.8 ADR (Architecture Decision Records)

- Format MADR allégé dans `docs/adr/NNNN-titre-court.md` ; statut `proposed | accepted | superseded by NNNN`.
- **Quand en écrire un** : choix d'un modèle ou d'un fournisseur, nouvelle dépendance structurante, changement de schéma qui touche un principe (traçabilité, visibilité), seuil de vérification, changement de licence.
- La skill Claude Code `/adr` crée le fichier à partir du gabarit et met à jour l'index.
- ADR initiaux livrés dans `docs/adr/` : monolithe modulaire, PostgreSQL unique, ASR Voxtral, embedder, LLM de position, Procrastinate, Next.js, licences.

## 4.9 Documentation

| Document | Public | Langue |
|---|---|---|
| `README.md` | Visiteurs, recruteurs | FR (+ résumé EN) |
| `CLAUDE.md` | Claude Code | FR/EN |
| `docs/*.md` | Développeur | FR |
| `docs/methodology.md` → page `/methodologie` du site | Grand public, journalistes | FR |
| Documentation de l'API | Réutilisateurs | OpenAPI (Swagger UI sur `/docs`, Redoc) |
| Docstrings | Développeur | EN |
| `CHANGELOG.md` | Tous | FR, généré à partir des commits conventionnels (`git-cliff`) |

Commits : **Conventional Commits** (`feat(search): …`, `fix(ingest-an): …`), petits et atomiques.


---

# 5. Feuille de route

## 5.0 Mode d'emploi

- **Capacité** : ~15 h/semaine. Les estimations incluent les tests et la relecture, mais pas les imprévus. Compte **+30 % de marge**.
- **Une étape = une branche = une PR** (même seul : la PR déclenche la CI et garde un historique lisible).
- **Protocole pour chaque étape avec Claude Code** (repris par la skill `/step`) :
  1. Lance Claude Code en **mode plan** (`Shift+Tab` ×2) et colle le prompt de l'étape.
  2. Relis le plan : périmètre, fichiers, tests. Corrige-le avant d'accepter.
  3. Laisse Claude implémenter par petits commits ; les hooks lancent le lint, le typage et les tests.
  4. Vérifie toi-même les **critères d'acceptation** (ils sont formulés pour être vérifiables).
  5. Fais mettre à jour par Claude : `docs/` concerné, ADR si nécessaire, case cochée dans `docs/05-roadmap.md`.
- Les prompts supposent que `CLAUDE.md` et `docs/` sont présents à la racine (Claude les lit). Ils restent volontairement précis sur le **quoi** et les **contraintes**, et laissent Claude proposer le **comment** en mode plan.

### Vue d'ensemble et calendrier indicatif

| Phase | Étapes | Effort | Semaines (15 h/sem.) |
|---|---|---|---|
| 0. Fondations | S00 à S02 | ~18 h | 1 à 2 |
| 1. Ingestion | S03 à S06 | ~40 h | 3 à 5 |
| 2. Recherche et ML | S07 à S11 | ~50 h (dont ~15 h d'annotation) | 6 à 9 |
| 3. Interface | S12 à S14 | ~28 h | 10 à 11 |
| 4. Mise en ligne du MVP | S15 à S18 | ~20 h | 12 à 13 (+ marge → **démo vers la semaine 16**) |
| V2. Contribution et vérification automatique | S19 à S25 | ~60 h | +4 à 5 |
| V3. Validation communautaire | S26 à S29 | ~45 h | +3 à 4 |

```mermaid
gantt
    dateFormat  YYYY-MM-DD
    axisFormat  S%W
    section Fondations
    S00-S02 :a1, 2026-12-01, 14d
    section Ingestion
    S03-S06 :a2, after a1, 21d
    section Recherche & ML
    S07-S11 :a3, after a2, 28d
    section Interface
    S12-S14 :a4, after a3, 14d
    section Mise en ligne
    S15-S18 + marge :a5, after a4, 28d
```

---

## Phase 0 : fondations

### S00 · Amorçage du dépôt et de l'outillage

- **Objectif** : un dépôt vide mais « professionnel », où `make up`, `make test` et `make lint` fonctionnent et la CI est verte.
- **Prérequis** : Docker, uv, pnpm, Node 22, un dépôt GitHub créé. `CLAUDE.md` et `docs/` de ce dossier copiés à la racine.
- **Tâches** : arborescence du §4.1 ; `backend/pyproject.toml` (configuration du §4.3) ; `src/paroles/` avec les sous-paquets vides et un `__init__.py` ; `settings.py` ; FastAPI minimal avec `/healthz` ; `docker-compose.yml` (db `pgvector/pgvector:pg18`, api, worker factice, web) ; Next.js 16 vide en TypeScript strict ; `Makefile` ; pre-commit ; `ci.yml` ; `.env.example` ; `LICENSE` (AGPL-3.0) ; ADR 0001 à 0008 recopiés ; `.claude/` (settings, hooks, agents, skills) recopié et testé.
- **Fichiers** : `Makefile`, `docker-compose.yml`, `backend/pyproject.toml`, `backend/src/paroles/{settings.py,api/app.py}`, `frontend/*`, `.github/workflows/ci.yml`, `.pre-commit-config.yaml`, `.claude/**`.
- **Critères d'acceptation** :
  - `make up` démarre les 4 services ; `curl localhost:8000/healthz` renvoie `{"status":"ok","db":"ok"}`.
  - `make lint` (ruff, mypy strict, lint-imports, eslint, tsc) passe sans erreur.
  - `make test` passe (au moins 1 test unitaire et 1 test d'intégration qui démarre Postgres via testcontainers).
  - La CI GitHub est verte sur `main`.
  - Modifier un `.py` via Claude Code déclenche le hook de formatage (visible dans le transcript).
- **Tests** : `test_settings_loads_from_env`, `test_healthz_reports_db_status` (intégration).
- **Risques** : versions incompatibles (torch et Python 3.13) → isoler `ml` en extra optionnel ; temps passé sur Docker Desktop.
- **Durée** : 6 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/04-quality.md (sections 4.1 to 4.5) first.
Goal: bootstrap the monorepo skeleton exactly as described in docs/04-quality.md §4.1, with working tooling.
Constraints:
- Backend: single uv project in backend/, package src/paroles with empty subpackages
  domain, ports, application, adapters/{db,ml,sources,archive,queue}, pipelines, api, worker, cli.
  Use the pyproject config from docs/04-quality.md §4.3 (ruff, mypy strict, pytest markers, import-linter contracts).
  Dependencies: add only what S00 needs (fastapi, uvicorn, pydantic-settings, sqlalchemy[asyncio], psycopg, structlog, typer;
  dev: pytest, pytest-asyncio, testcontainers[postgres], mypy, ruff, import-linter, pre-commit). Do NOT add ML deps yet.
- settings.py: pydantic-settings Settings class, all config via env vars, SecretStr for secrets. Write .env.example.
- FastAPI app factory with GET /healthz returning {"status":"ok","db":"ok|error"} (real SELECT 1).
- docker-compose.yml: db (pgvector/pgvector:pg18, healthcheck), api (uvicorn --reload, mounts backend), worker (placeholder loop),
  web (Next.js 16 dev). Makefile targets: up, down, logs, test, test-int, lint, fmt, typecheck, gen-api.
- frontend/: Next.js 16 App Router, TypeScript strict (noUncheckedIndexedAccess, exactOptionalPropertyTypes), ESLint, Prettier, Vitest.
- .pre-commit-config.yaml and .github/workflows/ci.yml per docs/04-quality.md §4.5 (skip e2e job for now).
- Verify .claude/settings.json hooks run (they call scripts in .claude/hooks/); make scripts executable.
First produce a plan listing every file you will create. Then implement in small commits (Conventional Commits).
Done when: make up works, make lint and make test pass, and you have shown me the output of each.
```

### S01 · Modèle de domaine, schéma et historique des versions

- **Objectif** : toutes les tables de `03-architecture.md` §3.4 (y compris celles de la V2/V3), des migrations Alembic propres et le mécanisme `revision`.
- **Prérequis** : S00.
- **Tâches** : énumérations et entités du domaine (`domain/`), **y compris `layer`, `language`, `country_codes` et les niveaux de vérification de l'ADR-0009** ; modèles ORM SQLAlchemy (`adapters/db/models.py`) ; migration initiale (extensions `vector`, `unaccent`, `pg_trgm`, configuration FTS `paroles_fr`) ; dépôts génériques avec écriture de `revision` dans la même transaction ; rôle SQL applicatif sans `UPDATE`/`DELETE` sur `revision` et `audit_event` ; machine à états `Contribution` (domaine pur) ; utilisateurs robots par défaut (données d'amorçage).
- **Fichiers** : `domain/{enums.py,entities.py,contribution.py,errors.py}`, `ports/repositories.py`, `adapters/db/{models.py,repositories.py,session.py}`, `migrations/versions/0001_initial.py`.
- **Critères d'acceptation** :
  - `alembic upgrade head` puis `downgrade base` puis `upgrade head` passent sur une base vide (test d'intégration).
  - Modifier un `Statement` via le dépôt crée `revision` n° 2 avec l'auteur et le motif ; une tentative d'`UPDATE revision` avec le rôle applicatif échoue.
  - Toutes les transitions interdites de la machine à états lèvent `InvalidTransition` (test exhaustif généré avec hypothesis).
  - `CHECK (is_direct_quote)` est actif sur `statement`.
- **Tests** : `test_contribution_state_machine` (property-based), `test_migrations_roundtrip`, `test_revision_written_on_update`, `test_app_role_cannot_mutate_revisions`.
- **Risques** : un schéma trop ambitieux qui ralentit le reste → les tables V2/V3 sont créées mais restent minimales (pas de logique).
- **Durée** : 8 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/03-architecture.md §3.4 and §3.6.
Goal: implement the full data model and versioning mechanism.
1) domain/: enums (all enum types in §3.4), frozen dataclasses for core entities, typed IDs (NewType over UUID),
   and a pure Contribution state machine matching the mermaid diagram in §3.6 (raise InvalidTransition otherwise).
2) adapters/db/: SQLAlchemy 2 typed ORM models for EVERY table in §3.4 (including V2/V3 tables), uuid v7 PKs,
   timestamptz, halfvec(1024) via pgvector, tsvector column, GIN + HNSW indexes (HNSW can be created later, add a TODO in the migration).
3) Alembic initial migration: CREATE EXTENSION vector, unaccent, pg_trgm; custom FTS config `paroles_fr` (french + unaccent);
   an application role `paroles_app` without UPDATE/DELETE on revision and audit_event.
4) Generic repository base that, for versioned entities (marked 🕓), writes a `revision` row (full JSON snapshot, author_id, reason)
   in the same transaction as the change.
5) Seed bot users: bot:vie-publique, bot:an, bot:podcast.
Tests (write them first for the state machine): property-based transitions with hypothesis, migration roundtrip, revision on update,
app role cannot UPDATE revision. Keep domain/ free of SQLAlchemy imports (import-linter must pass).
Plan first, then implement in small commits. Update docs/03-architecture.md if you had to deviate, and explain why.
```

### S02 · Registre des personnes et import Wikidata

- **Objectif** : 30 personnalités chargées avec leurs QID, alias, affiliations datées et identifiants AN.
- **Prérequis** : S01 ; **toi** : établir `persons.yaml` (liste et grille d'équilibre) avant la session.
- **Tâches** : schéma Pydantic de `persons.yaml` ; adaptateur Wikidata (SPARQL, avec cache disque) : libellés, alias, partis P102 avec qualificatifs de début et de fin, fonctions P39, identifiant AN (⚠️ vérifier la propriété Wikidata de l'identifiant de député AN) ; commande `paroles registry sync` idempotente ; test de la grille d'équilibre (nombre de personnes par famille ≥ seuil).
- **Fichiers** : `data/registry/persons.yaml`, `adapters/sources/wikidata.py`, `application/registry.py`, `cli/registry.py`.
- **Critères d'acceptation** : `paroles registry sync` crée 30 `person` ; relancé, il crée 0 doublon et une révision seulement en cas de changement ; chaque personne a au moins une affiliation datée ; `test_balance_grid` échoue si une famille a moins de 4 personnes.
- **Tests** : parseur SPARQL sur une réponse JSON enregistrée (fixture), idempotence (intégration), grille d'équilibre.
- **Risques** : Wikidata incomplet sur les dates de parti → complément manuel dans le YAML (champ `overrides`).
- **Durée** : 4 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/03-architecture.md §3.4.1.
Goal: a person registry synced from data/registry/persons.yaml + Wikidata.
- Define a Pydantic schema for persons.yaml (qid, display_name, family [one of: radical_left, left_green, center, right, far_right, non_partisan],
  in_mvp_scope, overrides{aliases, affiliations}). Validate the file at load time.
- Wikidata adapter (port: PersonDirectory): one SPARQL query per batch of QIDs returning labels (fr), aliases (fr),
  P102 party memberships with P580/P582 qualifiers, P39 positions with dates, and the French National Assembly deputy ID
  (find and document the right property; do not guess — if unsure, leave a TODO and make the field optional).
  Cache raw responses on disk (data/cache/wikidata/, gitignored) and use tenacity with backoff; set a descriptive User-Agent.
- CLI: `paroles registry sync [--dry-run]`, idempotent, writes revisions only on actual changes.
- Test: balance grid (each family >= 4 persons) as a unit test on persons.yaml.
Use a recorded SPARQL JSON fixture in tests; no live network in tests (mark any live test with @pytest.mark.live).
```

---

## Phase 1 : ingestion

### S03 · Importeur vie-publique.fr (avec segmentation en tours de parole)

- **Objectif** : importer les discours des 30 personnalités depuis 2017, avec **uniquement leurs propres mots** comme `Statement`.
- **Prérequis** : S02. Lire la spécification DILA (`Specifications-datagouv-referentiel-discours_V1_*.pdf`) et inspecter 20 entrées réelles (déclarations, entretiens, conférences de presse).
- **Tâches** : téléchargement de `vp_discours.json` (ETag, checksum) ; modèle Pydantic d'une entrée ; **correspondance des intervenants** (champ d'intervenants ⚠️ ou titre « Déclaration de M. X… »), puis résolution vers `person` par alias ; **segmentation des entretiens en tours** (heuristiques sur les marqueurs de question des journalistes, noms en capitales, « Q - » ⚠️ à confirmer sur les données) ; création `Contribution(bot)` → vérifications → `Source` + `Statement` + `ContextTurn` ; rapport d'import (compteurs, cas non résolus en CSV pour revue).
- **Fichiers** : `adapters/sources/vie_publique.py`, `pipelines/ingest_text.py`, `domain/turns.py`, `cli/ingest.py`, `tests/fixtures/vie_publique/*.json`.
- **Critères d'acceptation** :
  - Sur 30 entrées de test annotées à la main (fixtures), la segmentation des tours atteint **≥ 95 %** de tours correctement attribués (personne ou intervieweur).
  - **0** question de journaliste stockée comme `Statement` sur les fixtures.
  - Un réimport ne crée aucun doublon ; une entrée modifiée à la source crée une révision.
  - Le rapport liste les discours à plusieurs intervenants non résolus.
- **Tests** : parseur (unitaire, paramétré par fixture), idempotence (intégration), propriété : la concaténation des tours égale le texte source normalisé (aucune perte de texte).
- **Risques** : **le plus gros risque de qualité de données du MVP**. Format des entretiens hétérogène → règles plus file « à revoir » ; ne jamais deviner.
- **Durée** : 10 h.

**Prompt Claude Code :**
```
Read CLAUDE.md (non-negotiable principles!), docs/03-architecture.md §3.3.1.
Goal: import vie-publique.fr public speeches for in-scope persons since 2017, storing ONLY the person's own words as Statements.
Step 1 (do this before coding the parser): download a sample of the DILA JSON (or use tests/fixtures/vie_publique/ if I already put files there),
print the schema, and show me 5 interview-type entries so we agree on turn-segmentation heuristics. STOP and wait for my confirmation.
Step 2: implement
- adapters/sources/vie_publique.py: download with ETag/If-Modified-Since, sha256, Pydantic model of an entry.
- domain/turns.py: pure function segment_turns(text, speakers) -> list[Turn(speaker_raw, role, text, char_start, char_end)].
  Never guess: ambiguous segments get role=unknown and are excluded from Statements but kept as context.
- pipelines/ingest_text.py: for each entry, create a bot Contribution -> run checks (schema_valid, duplicate, publisher_allowlist)
  -> Source(kind=speech_text, license='etalab-2.0') + Statements (person's turns only, verification_level=official) + ContextTurns.
- CLI: `paroles ingest vie-publique --since 2017-01-01 [--limit N] [--dry-run]` producing a report (counts + unresolved CSV).
Tests: parametrized fixtures with hand-labeled expected turns (I will label ~30; create the fixture format and 5 examples),
property test: concatenation of turns == normalized source text; idempotency integration test.
Acceptance: >=95% correct turns on fixtures, zero interviewer questions stored as Statement.
```

### S04 · Importeur des comptes rendus de l'Assemblée nationale

- **Objectif** : interventions en séance publique des personnalités qui sont députés (ou ministres qui répondent).
- **Prérequis** : S02, S03 (réutilise le pipeline texte).
- **Tâches** : téléchargement des comptes rendus XML (data.assemblee-nationale.fr, format Syceron ⚠️ ; sinon le XML de la DILA) ; parseur (orateurs `acteurRef`, interruptions, mentions du type « Applaudissements » exclues du texte de la personne mais gardées en contexte) ; correspondance `acteurRef` → `person.an_actor_ref` ; date de séance et ancre URL vers le compte rendu.
- **Fichiers** : `adapters/sources/assemblee_nationale.py`, `tests/fixtures/an/*.xml`.
- **Critères d'acceptation** : sur 3 séances de fixture, 100 % des interventions des personnes concernées sont importées, sans aucune didascalie dans `Statement.text` ; chaque `Statement` a une URL qui ouvre le compte rendu au bon endroit (ancre) quand elle existe.
- **Tests** : parseur sur fixtures ; comparaison facultative avec ParlaMint-FR sur une séance commune (test `slow`).
- **Risques** : changements de format entre législatures → parseurs versionnés par législature.
- **Durée** : 8 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/03-architecture.md. Reuse pipelines/ingest_text.py from S03.
Goal: import French National Assembly plenary records (comptes rendus) for in-scope persons, 17th legislature first, then 16th and 15th.
- First, inspect the official open-data XML (data.assemblee-nationale.fr; fall back to DILA's echanges.dila.gouv.fr XML + XSD)
  using a fixture I place in tests/fixtures/an/. Show me the structure of one speech element before writing the parser.
- Parser: speakers via actor reference (PAxxxx), map to person.an_actor_ref; strip stage directions (applause, interruptions)
  from the person's text but store them as ContextTurn(role=other); keep sitting date and a deep-link URL/anchor.
- Version parsers per legislature if formats differ (strategy pattern).
Tests: fixtures for 3 sittings with expected speech counts per person; no stage direction text inside Statement.text.
```

### S05 · Pipeline audio : récupération locale, Voxtral, attribution des locuteurs, validation

- **Objectif** : transcrire ~150 épisodes et obtenir des `Statement` attribués **et validés par un humain**.
- **Prérequis** : S01, S02 ; clé API Mistral ; choix des 2 ou 3 émissions (**podcasts de préférence**) dans `publishers.yaml`.
- **Tâches** : port `Transcriber` et adaptateur Voxtral (diarisation, horodatage au mot, découpage si > 3 h) ; adaptateur factice pour les tests ; CLI locale `paroles media fetch --feed <rss> --since …` (+ `--youtube <url>` via yt-dlp, **en local seulement**) qui transcrit puis envoie à `POST /admin/transcripts` ; suppression de l'audio ; tâche `attribute_speakers` (indices LLM + métadonnées ; empreinte vocale en option derrière un drapeau) ; page d'administration minimale (FastAPI + HTMX, ou une page Next.js protégée) pour valider ; `materialize_statements` après validation.
- **Fichiers** : `ports/transcriber.py`, `adapters/ml/voxtral.py`, `adapters/sources/rss_podcast.py`, `cli/media.py`, `application/speaker_attribution.py`, `api/routes/admin_transcripts.py`.
- **Critères d'acceptation** :
  - Un épisode de test passe de bout en bout : audio → transcription stockée (`raw` conservé) → attributions proposées → validées → `Statement` avec `start_ms` et `end_ms`.
  - Aucun `Statement` n'est publié tant qu'une attribution n'est pas `validated`.
  - Le lien source généré ouvre le média au bon horodatage (±2 s).
  - Le coût est journalisé par épisode (minutes × tarif) dans `ingestion_run.stats`.
- **Tests** : contrat `Transcriber` (adaptateurs factice et Voxtral sur cassette) ; attribution sur une transcription enregistrée ; règle « pas de publication sans validation ».
- **Risques** : chevauchements dans les débats ; blocage YouTube (d'où l'exécution locale) ; coût ASR → `--max-minutes` et confirmation interactive.
- **Durée** : 14 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/02-tech-study.md §2.1 and docs/03-architecture.md §3.3.2.
Goal: audio pipeline producing human-validated, speaker-attributed Statements. The server must NEVER download from YouTube.
1) ports/transcriber.py: Transcriber protocol -> Transcript(segments with speaker_label, start_ms, end_ms, words[]).
   adapters/ml/voxtral.py (Mistral API, diarization + word timestamps; split files > 3h; record engine/version/raw JSON)
   and adapters/ml/fake_transcriber.py. Contract test suite both must pass (Voxtral via recorded cassette).
2) cli/media.py: `paroles media fetch --feed URL --since DATE [--max-minutes N] [--youtube URL]` runs on my LOCAL machine:
   downloads audio to a temp dir (feed enclosure; yt-dlp only for --youtube), transcribes, POSTs to /admin/transcripts
   with source metadata, deletes audio. Ask for confirmation showing estimated cost before transcribing.
3) application/speaker_attribution.py: propose SpeakerAttribution per speaker label using (a) LLM text cues with structured output
   returning evidence spans that MUST exist verbatim in the transcript (reject otherwise), (b) episode guest metadata.
   Voiceprint matching behind a feature flag only (stub interface, not implemented now).
4) Admin UI (protected, minimal): list transcripts, show each speaker's 3 longest segments + proposed person + evidence,
   buttons validate / change person / mark interviewer / unknown. On validation -> materialize Statements (+ ContextTurns for others).
Rule to test: no Statement from a transcript is public until all its subject speakers are validated.
```

### S06 · Segmentation en passages et contexte

- **Objectif** : découper toutes les `Statement` en `Passage` recherchables, avec un contexte reconstituable.
- **Prérequis** : S03 à S05.
- **Tâches** : segmenteur de phrases FR (spaCy `fr_core_news_sm` ou pysbd ⚠️ à comparer sur 50 exemples) ; regroupement en passages de 60 à 180 mots, sans couper les phrases ; chaînage précédent/suivant ; dénormalisation de `person_id` et `spoken_at` ; correspondance caractère → milliseconde pour l'audio (via les horodatages des mots) ; endpoint `GET /v1/statements/{id}` avec le contexte.
- **Critères d'acceptation** : couverture de 100 % du texte de chaque `Statement` (propriété : la concaténation des passages redonne le texte) ; aucun passage de plus de 250 mots ; pour l'audio, `start_ms` de chaque passage à ±1 s du premier mot.
- **Tests** : propriétés (hypothesis) sur des textes générés ; fixtures audio.
- **Durée** : 6 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/03-architecture.md §3.3.3.
Goal: deterministic segmentation of Statements into Passages (60–180 words, sentence-aligned, no overlap, prev/next links).
- Compare spaCy fr_core_news_sm sentencizer vs pysbd on tests/fixtures/sentences_fr.txt (50 tricky sentences I provide:
  abbreviations like "M.", "art. 49.3", quotes, ellipses). Pick one, record the comparison in an ADR via /adr.
- Pure function in domain or pipelines (no DB) + pipeline step + task. For audio statements, map passage char offsets to ms using word timestamps.
- GET /v1/statements/{id}: statement, passages, previous/next context (N=2 passages), the last interviewer turn before it, source, archives.
Property tests: concat(passages) == statement.text (normalized whitespace); max length; offsets monotonic.
```

---

## Phase 2 : recherche et ML

### S07 · Embeddings et recherche hybride

- **Objectif** : `search_passages(person_id, query, k)` hybride (FTS + vecteurs, fusion RRF), mesurable.
- **Prérequis** : S06. Pour l'indexation initiale : un GPU loué (procédure documentée) ou une nuit de CPU.
- **Tâches** : ports `Embedder` et `LexicalIndex`/`VectorIndex` ; adaptateur Qwen3-Embedding-0.6B (instruction de requête, `halfvec`) et adaptateur BGE-M3 ; commande d'indexation par lots reprenable (`paroles index embed --model … --batch 64`) ; script `scripts/gpu_batch.md` (procédure de location de GPU dans l'UE, export et import des vecteurs en Parquet) ; index HNSW ; requête SQL hybride avec RRF (`k=60`) et `hnsw.iterative_scan` ; filtres par date, type de source et thème.
- **Critères d'acceptation** : sur le jeu de démo, une requête prend moins de 300 ms côté base (EXPLAIN ANALYZE joint) ; l'embedding de requête prend moins de 400 ms sur CPU ; réindexer ne mélange jamais deux modèles (contrainte et test).
- **Tests** : contrat `Embedder` ; RRF (unitaire) ; recherche sur un mini-corpus en intégration (les attendus vont dans le top 5).
- **Risques** : RAM du VPS → modèle chargé une seule fois par processus et `halfvec`.
- **Durée** : 8 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/02-tech-study.md §2.3–2.4, docs/03-architecture.md §3.3.4–3.3.5.
Goal: hybrid retrieval for passages of one person.
- ports: Embedder (embed_documents, embed_query, dim, model_id), LexicalIndex, VectorIndex.
- adapters/ml: qwen3_embedder.py (Qwen3-Embedding-0.6B, query instruction prompt, normalize, pinned HF revision from settings),
  bge_m3_embedder.py. Add the `ml` extra deps only now, and justify in the commit message.
- Resumable batch job `paroles index embed --model X --batch 64 [--export-parquet path] [--import-parquet path]`
  so I can compute vectors on a rented GPU and import them on the VPS. Document the GPU procedure in docs/ops/gpu-batch.md.
- SQL: HNSW on halfvec cosine; FTS on tsv with `paroles_fr`; hybrid query = top100 lexical ∪ top100 vector (iterative_scan=relaxed_order,
  filtered by person_id and is_searchable) fused with RRF(k=60). Keep the SQL in one well-tested module.
- Guarantee: one index = one embedding_model (DB constraint or partial index + test).
Tests: Embedder contract suite (use a tiny deterministic fake embedder in CI; real models marked @pytest.mark.ml),
RRF unit tests, integration test on a 200-passage fixture corpus.
Show EXPLAIN ANALYZE of the hybrid query on the demo dataset.
```

### S08 · Jeu d'évaluation v1 : outil, protocole et annotation

- **Objectif** : ~300 triplets (hypothèse, passage, position) et des jugements de pertinence pour la recherche, annotés selon `07-evaluation.md`.
- **Prérequis** : S07 (pour constituer le *pool* de candidats). **Toi** : rédiger 70 à 80 hypothèses équilibrées (voir `07-evaluation.md` §7.1).
- **Tâches** : `paroles eval build-pool` (pour chaque hypothèse, union des top 10 BM25, dense et hybride → candidats dédupliqués) ; export vers l'outil d'annotation (**Label Studio** ⚠️ ou une page d'administration maison) ; schéma JSONL ; import ; calcul de l'accord inter-annotateurs (alpha de Krippendorff) ; split dev/test **verrouillé** ; `DATASHEET.md`.
- **Critères d'acceptation** : au moins 300 triplets de position, 30 % doublement annotés, α ≥ 0,67 (sinon révision du guide et nouvelle passe) ; split test verrouillé (hook) ; datasheet complète.
- **Tests** : validation du schéma JSONL ; calcul de l'α sur des cas connus.
- **Risques** : **temps d'annotation sous-estimé** (compter ~15 h) ; biais de l'annotateur unique → second annotateur d'une autre sensibilité sur 30 %.
- **Durée** : 6 h de dev + 15 h d'annotation.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/07-evaluation.md entirely.
Goal: tooling for the v1 evaluation set (I do the annotation myself).
- evals/datasets/schema.py: Pydantic models for hypotheses.jsonl, stance items (hypothesis_id, passage_id, passage_text snapshot,
  context snapshot, label, flags, annotator, timestamp) and retrieval qrels (graded 0/1/2).
- `paroles eval build-pool --hypotheses evals/datasets/hypotheses_v1.jsonl --k 10`: pool = union of top-k from lexical, dense and hybrid
  (dedup), shuffled, system origin hidden from annotators.
- Export/import for Label Studio (provide the labeling config XML implementing the guide's labels + flags) — if you think a minimal
  admin page is simpler, propose it in the plan with pros/cons and let me choose.
- `paroles eval agreement`: Krippendorff's alpha (nominal) + confusion matrix between annotators.
- `paroles eval split --seed 42 --test-ratio 0.6` stratified by label and political family; write test.jsonl and mark it locked
  (a pre-commit/Claude hook must block edits to evals/datasets/*/test.jsonl).
- DATASHEET.md template filled with what we know.
```

### S09 · Reranker et harnais d'évaluation de la recherche

- **Objectif** : comparer BM25 seul, dense seul, hybride, puis hybride + reranker, avec des métriques publiées.
- **Prérequis** : S08 (qrels).
- **Tâches** : port `Reranker` ; adaptateurs bge-reranker-v2-m3 et Qwen3-Reranker-0.6B ; `paroles eval retrieval --config evals/configs/*.yaml` → Recall@k, P@k, nDCG@10, MRR, latence p50/p95 ; génération de `LEADERBOARD.md` ; ADR-0004 (choix de l'embedder et du reranker) basé sur les chiffres.
- **Critères d'acceptation** : résultats de 6 configurations dans `evals/results/` ; ADR rédigé avec les chiffres ; reranker activé seulement s'il améliore le nDCG@10 d'au moins 2 points **et** reste sous 3 s p95 sur CPU.
- **Tests** : métriques IR sur des cas calculés à la main ; contrat `Reranker`.
- **Durée** : 6 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/07-evaluation.md §7.2–7.4.
Goal: retrieval evaluation harness + reranker.
- ports/reranker.py + adapters bge_reranker.py and qwen3_reranker.py (CPU-friendly, batch, max_length 512, pinned revisions).
- evals runner: config YAML (retriever: lexical|dense|hybrid, embedder, reranker|none, k values) -> metrics Recall@{5,10,20,50},
  P@{5,10}, nDCG@10, MRR, latency p50/p95, all with bootstrap 95% CIs. Implement metrics yourself (small, tested) — no heavy deps.
- Results to evals/results/<date>_<sha>_<config>.json and regenerate evals/results/LEADERBOARD.md.
- Run the 6 configs listed in docs/07-evaluation.md §7.3 on the dev split only. Then draft ADR-0004 with numbers via /adr.
Tests: metric functions on hand-computed examples; reranker contract.
```

### S10 · Classification de la position (LLM et baselines) et évaluation

- **Objectif** : un `StanceClassifier` de production évalué contre des baselines, avec des sorties traçables.
- **Prérequis** : S08, S09 ; clé Mistral ; compte Langfuse UE.
- **Tâches** : port `StanceClassifier` ; prompt versionné (`prompts/stance_v1.md`) : hypothèse **de l'utilisateur**, passage, contexte, définitions des étiquettes et drapeaux, sortie JSON validée par Pydantic, **span justificatif obligatoirement présent dans le passage** ; adaptateurs Mistral (sortie structurée, température 0, nouvelles tentatives, plafond budgétaire) et NLI (baseline) ; cache `stance_judgment` ; traces Langfuse ; `paroles eval stance` → F1 macro, F1 par classe, matrice de confusion, **taux d'inversion critique** (`supports↔contradicts`), F1 par famille politique ; itération de prompt **sur le split dev uniquement** ; évaluation finale sur test ; ADR-0005.
- **Critères d'acceptation** : F1 macro sur test publié avec un intervalle de confiance ; inversion critique ≤ 3 % (sinon réglage du seuil et repli `nuanced`) ; écart de F1 entre familles politiques ≤ 0,08 (sinon analyse documentée) ; coût moyen par recherche mesuré ; aucune prose affichée (seulement étiquette, span et confiance).
- **Tests** : validation du JSON (sortie invalide → nouvelle tentative, puis `error`) ; span hors du passage → rejet ; cassettes pour le *smoke eval* de la CI.
- **Risques** : surapprentissage du prompt sur dev ; dérive du modèle d'API (version datée épinglée, réévaluation à chaque changement).
- **Durée** : 10 h.

**Prompt Claude Code :**
```
Read CLAUDE.md (principle: the platform never concludes), docs/02-tech-study.md §2.5, docs/07-evaluation.md.
Goal: stance classification with a strict, auditable contract.
- ports/stance.py: StanceClassifier.classify(hypothesis, passage, context) -> StanceResult(label in {supports, contradicts, nuanced, off_topic},
  flags subset of {reported_speech, irony_suspected, conditional, question, negation_scope}, confidence 0..1, evidence_char_start/end).
  The evidence span MUST lie inside the passage; otherwise the result is rejected (retry once, then label=error).
- Prompt file adapters/ml/prompts/stance_v1.md (French): the claim is "l'hypothèse formulée par un utilisateur", we judge only the relation
  between THIS passage and the hypothesis, reported speech of opponents must be flagged, never infer beyond the text. Few-shot examples
  taken ONLY from the dev split. prompt_version = filename + short hash.
- adapters: mistral_stance.py (structured JSON output, temperature 0, tenacity retries, cost accounting, monthly budget guard from settings,
  Langfuse tracing), nli_stance.py (zero-shot NLI baseline mapping entailment/contradiction/neutral + relevance threshold).
- Cache in stance_judgment keyed by (passage_id, hypothesis_hash, engine, engine_version, prompt_version).
- `paroles eval stance --config ...`: macro-F1, per-class F1, confusion matrix, critical flip rate (supports<->contradicts),
  per-political-family F1 and max gap, cost/query, latency; bootstrap CIs. Record cassettes for a 30-item smoke subset used in CI.
Iterate on dev only. When I say "final", run once on test and write ADR-0005 with results and error analysis (10 worst errors, categorized).
```

### S11 · API de recherche par affirmation (SSE) et cache

- **Objectif** : `POST /v1/claims/search` + flux SSE, robustes et économes.
- **Prérequis** : S07, S09, S10.
- **Tâches** : cas d'usage `SearchClaim` (normalisation, hash, cache, recherche → reranker → classification par lots de 5, en parallèle borné) ; SSE ; limitation de débit par IP ; `method_version` ; statistiques de transparence (examinés, hors sujet, non classés pour cause de budget) ; `noindex` dans les en-têtes ; partage par identifiant opaque.
- **Critères d'acceptation** : premier résultat en moins de 4 s, tout en moins de 15 s sur le VPS cible (mesuré) ; un second appel identique sort du cache en moins de 500 ms sans appel au LLM ; budget dépassé → résultats « non classés » affichables, pas d'erreur 500.
- **Tests** : intégration avec un classifieur factice ; test SSE (httpx) ; limitation de débit ; garde budgétaire.
- **Durée** : 6 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/03-architecture.md §3.3.5 and §3.5.
Goal: claim search use case + API.
- application/search_claim.py: normalize hypothesis (NFKC, lowercase, whitespace, French quotes), hash, check cache,
  hybrid retrieve top50 -> rerank top20 -> classify in batches of 5 with bounded concurrency (asyncio.Semaphore from settings).
- POST /v1/claims/search -> 202 {query_id}; GET /v1/claims/{id}/stream (SSE events: passage_classified, progress, done);
  GET /v1/claims/{id} (cached full result). Responses carry X-Method-Version and X-Robots-Tag: noindex.
- done event includes transparency stats: examined, off_topic, unclassified_budget, coverage per source kind.
- Rate limit per IP (in-DB token bucket or slowapi — justify), budget guard fallback (results with label=unclassified).
Tests: integration with fake classifier, SSE ordering, cache hit path makes zero classifier calls, budget exhaustion path.
```

---

## Phase 3 : interface

### S12 · Frontend : base et page de recherche

- **Objectif** : choisir une personne, saisir une hypothèse, voir les colonnes **« Va dans ce sens » | « Va contre »** côte à côte, plus « Nuancé » en dessous ou en troisième colonne.
- **Prérequis** : S11.
- **Tâches** : client API généré ; mise en page, accessibilité (RGAA/WCAG AA) ; sélecteur de personne (autocomplétion) ; formulaire avec le libellé **« Votre hypothèse »** ; consommation du SSE ; carte de passage (extrait, span surligné, date, média, niveau de confiance, lien source horodaté, « voir le contexte ») ; bandeau méthodologique permanent ; **aucun compteur sous forme de ratio ni de verdict** ; boutons « Ce classement me semble faux » et « Signaler ».
- **Critères d'acceptation** : les deux colonnes sont toujours rendues, même vides (« Aucun passage trouvé dans les sources couvertes »), avec la même largeur ; test E2E Playwright du parcours ; Lighthouse accessibilité ≥ 95 ; le test de neutralité des chaînes passe ; le sous-agent `neutrality-reviewer` a relu les textes.
- **Tests** : composants (colonnes vides, ordre stable), E2E.
- **Durée** : 10 h.

**Prompt Claude Code :**
```
Read CLAUDE.md (UI rules), docs/03-architecture.md §3.5. Use the generated API client only.
Goal: the claim search page in Next.js 16 (App Router, server components by default, Tailwind + shadcn/ui).
- Route /recherche: person combobox (GET /v1/persons?q=), textarea labeled "Votre hypothèse", submit -> POST then EventSource stream.
- Layout: two equal columns "Va dans ce sens" | "Va contre", always rendered (empty state text from i18n), "Nuancé" section below.
  NO totals ratio, NO verdict sentence, NO color implying good/bad (use neutral palette; distinguish columns by icons + headings).
- PassageCard: excerpt with evidence span highlighted, date, publisher, verification badge, source link with timestamp,
  "Voir le contexte" (expands prev/next + interviewer question), "Ce classement me semble faux", "Signaler".
- Permanent method banner linking /methodologie, showing method_version and transparency stats.
- All strings in src/i18n/fr.ts. Page metadata: robots noindex; title must NOT contain the hypothesis.
Tests: Vitest for empty columns & card; Playwright e2e against the docker stack with the fake classifier.
After implementing, ask the neutrality-reviewer subagent to review src/i18n/fr.ts and the page, and apply its fixes.
```

### S13 · Page d'une prise de parole et page méthodologie

- **Objectif** : la traçabilité totale (principe n°4) est visible.
- **Tâches** : `/parole/[id]` : texte, contexte, source, archives (lien Wayback), niveau de vérification expliqué, **historique des versions** (diff), contributeur (robot ou humain), bouton de droit de réponse ; `/methodologie` générée depuis `docs/methodology.md` plus les métriques et versions servies par `/v1/methodology` ; `/couverture` : nombre de sources et de passages par personne et par famille politique.
- **Critères d'acceptation** : depuis n'importe quel passage, on remonte en 2 clics au minimum à la source d'origine **et** à l'archive ; l'historique affiche chaque révision avec son motif.
- **Durée** : 6 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/03-architecture.md §3.4.9.
Goal: traceability pages.
- /parole/[id]: statement text, context, source metadata, archive links, verification level with plain-French explanation,
  contributor (bot or user handle), revisions timeline with text diff and reason, buttons "Droit de réponse" and "Signaler".
- /methodologie: render docs/methodology.md (MDX or remark) + live data from GET /v1/methodology (model/prompt versions, published metrics, date).
- /couverture: table of sources/passages per person and per political family, with a caveat paragraph.
Backend: add GET /v1/methodology and GET /v1/coverage if missing. E2E test: from a search result, reach source + archive in ≤2 clicks.
```

### S14 · Thèmes et page profil

- **Objectif** : profil = identité, thèmes, frise chronologique ; **aucune « position » calculée**.
- **Tâches** : `topics.yaml` (~25 thèmes, définitions neutres relues) ; `TopicAssigner` (similarité aux centroïdes + arbitrage LLM, étiquette uniquement) ; évaluation sur 200 passages annotés (F1 micro) ; notebook BERTopic d'exploration ; page `/personne/[id]` : affiliations datées (Wikidata), thèmes (nombre de passages, pas de pourcentage d'opinion), frise filtrable par thème et par période, lien « Interroger cette personne sur une hypothèse ».
- **Critères d'acceptation** : F1 micro des thèmes ≥ 0,75 sur l'échantillon annoté ; la page profil ne contient aucune formulation de position (test de neutralité) ; temps de rendu serveur < 1 s.
- **Durée** : 12 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/02-tech-study.md §2.6, docs/01-hypotheses.md §1.3 (point 1: no computed positions).
Goal: topics + profile page.
- data/registry/topics.yaml schema (slug, label_fr, definition_fr, examples[]), loader + validation; I will write the content.
- ports/topics.py TopicAssigner; adapter: cosine similarity between passage embedding and topic centroids (definition + examples),
  multi-label with threshold; LLM arbitration only for passages within a margin (label output only). Nightly incremental task.
- `paroles eval topics` on evals/datasets/topics_v1 (I annotate 200 passages): micro/macro F1.
- notebooks/bertopic_exploration.ipynb (BERTopic on a sample) — exploration only, not imported by src.
- /personne/[id]: Wikidata identity + dated affiliations, topics with passage counts, timeline (cursor-paginated, filters topic/date/source kind),
  CTA to search with this person preselected. No stance aggregation anywhere.
```

---

## Phase 4 : mise en ligne du MVP

### S15 · Signalements, droit de réponse et pages légales (minimum avant la mise en ligne)

- **Tâches** : formulaire de notification DSA (catégories, explication motivée, nom et e-mail si requis, déclaration de bonne foi) ; accusé de réception par e-mail ; file d'administration ; `moderation_action` avec exposé des motifs ; masquage conservatoire en un clic ; formulaire de droit de réponse ; pages Mentions légales, Confidentialité, CGU, Point de contact (DSA), Méthodologie ; journal d'audit.
- **Critères d'acceptation** : un signalement crée `report` + accusé de réception + entrée d'audit ; une action de modération exige un motif ; le contenu masqué disparaît de la recherche immédiatement (test).
- **Durée** : 5 h. **Faire relire les textes par un juriste** (voir `08-legal-checklist.md`).

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/08-legal-checklist.md (items marked MVP).
Goal: notice-and-action, moderation log, right of reply, legal pages.
- POST /v1/reports with DSA art.16-style fields; acknowledgment email (SMTP via settings; console backend in dev).
- Admin queue: list/filter reports, actions hide/restore/relabel/correct_attribution/remove_legal, each REQUIRING a statement of reasons
  (facts, ground), writing moderation_action + audit_event; hidden content leaves search instantly (is_searchable trigger in the repository).
- POST /v1/replies + admin handling; published replies are shown next to the targeted statement.
- Frontend pages (placeholders with TODO for lawyer review): /mentions-legales, /confidentialite, /cgu, /contact-dsa, /signaler.
Tests: report lifecycle, moderation requires reasons, hidden statement not returned by hybrid search.
```

### S16 · Observabilité, maîtrise des coûts et sécurité

- **Tâches** : structlog JSON + identifiant de corrélation ; GlitchTip/Sentry ; Langfuse ; `/metrics` ; tableau de bord des coûts (requête SQL sur les coûts journalisés) ; alertes e-mail sur le budget à 80 % ; en-têtes de sécurité (CSP, HSTS via Caddy) ; CORS strict ; dépendances auditées ; utilisateur non root dans les images.
- **Critères d'acceptation** : une erreur volontaire apparaît dans GlitchTip avec l'identifiant de requête ; le budget LLM simulé à 80 % déclenche l'alerte ; Mozilla Observatory ≥ B+.
- **Durée** : 4 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/02-tech-study.md §2.11.
Goal: production-grade observability and guards.
- structlog JSON with request_id/correlation_id propagated api->worker; secret-redaction processor with a unit test.
- Sentry SDK pointed at GlitchTip via SENTRY_DSN (no-op if unset); Langfuse tracing for every LLM/ASR call (no-op if unset).
- Cost ledger table or reuse of existing cost fields + `paroles ops costs --month` + alert email at 80% of LLM_MONTHLY_BUDGET_EUR.
- Security headers (Caddyfile snippet in deploy/), strict CORS, non-root Docker users, pip-audit/pnpm audit in CI (non-blocking).
```

### S17 · Déploiement et démarrage local en une commande

- **Tâches** : Dockerfiles multi-étapes ; `docker-compose.prod.yml` + Caddyfile ; service `migrate` ; sauvegardes `pg_dump` chiffrées (age) vers le stockage objet, avec rotation et **test de restauration** ; `deploy.yml` ; **`make demo`** : télécharge le dump de démo (3 personnes, vecteurs précalculés) depuis une release GitHub et lance tout, sans clé API (classifieur rejoué depuis des cassettes ou classifieur NLI).
- **Critères d'acceptation** : sur une machine vierge, `git clone && make demo` mène à une recherche fonctionnelle en moins de 10 min ; un tag `v0.1.0` déploie sur le VPS ; la restauration d'une sauvegarde est testée et documentée (`docs/ops/restore.md`).
- **Durée** : 6 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/02-tech-study.md §2.11 and docs/04-quality.md §4.5.
Goal: deployment + one-command local demo.
- Multi-stage Dockerfiles for api, worker (with ml extra, CPU torch wheels), web (Next standalone); non-root; healthchecks.
- docker-compose.prod.yml + deploy/Caddyfile (TLS, security headers, /api reverse proxy), migrate one-shot service.
- Backups: nightly pg_dump | age-encrypt | upload to S3-compatible bucket, 7 daily + 4 weekly retention; scripts/restore.sh and docs/ops/restore.md;
  a CI job that restores the latest demo dump into a fresh container and runs smoke queries.
- .github/workflows/deploy.yml on tags v*: build+push to GHCR, SSH deploy, run migrate, check /healthz, rollback on failure.
- `make demo`: fetch demo dump from GitHub release assets, start stack with STANCE_ENGINE=nli (or replay cassettes), print URL.
```

### S18 · Publication des évaluations et README « portfolio »

- **Tâches** : `README.md` (problème, principes, démo GIF, architecture, résultats chiffrés, limites connues) ; `docs/methodology.md` finalisée ; `LEADERBOARD.md` ; billet technique (optionnel) ; analyse des erreurs publiée ; licences en place.
- **Critères d'acceptation** : un lecteur externe comprend en 2 minutes ce que fait la plateforme, ce qu'elle ne fait pas, et à quel point elle se trompe.
- **Durée** : 4 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/07-evaluation.md, evals/results/LEADERBOARD.md.
Goal: publication-quality README.md (French, with an English summary) and docs/methodology.md.
Include: problem, non-negotiable principles, what the platform does NOT do, architecture diagram (mermaid), data sources and licenses,
evaluation results with CIs and error analysis, known limitations and biases (coverage imbalance, ASR errors, LLM drift), how to run (make demo),
how to contribute (V2 roadmap), licenses. Keep claims strictly supported by results files. Ask the neutrality-reviewer to review.
```

---

## V2 : couche communautaire (contribution + vérification automatique qui étiquette)

> Politique de publication : ADR-0009 et `03-architecture.md` §3.7. La vérification **étiquette** (auto_verified, quote_found_unrated_source, unverifiable) et **ne bloque que les contradictions**. Ajouter à S20 : `POST /v1/persons` (ajout par QID Wikidata, statut `proposed` sans QID), profil public `GET /v1/users/{handle}`, interrupteur « Inclure les contributions non vérifiées » dans la recherche (S24).

> Avant de démarrer : **ouvrir l'ADR d'authentification** et **faire valider le parcours de contribution par un juriste** (statut d'hébergeur, modération a priori des contenus en attente).

### S19 · Comptes et authentification

- **Objectif** : comptes contributeurs (e-mail avec lien magique + OAuth GitHub), rôles, suppression de compte RGPD.
- **Tâches** : ADR auth (FastAPI Users ou autre, à réévaluer) ; port `AuthService` ; sessions par cookie `HttpOnly` et `SameSite=Lax` ; vérification de l'e-mail ; e-mail chiffré ; export et suppression de compte ; CGU acceptées et versionnées ; anti-abus à l'inscription (limitation de débit, captcha respectueux de la vie privée ⚠️ type ALTCHA ou Friendly Captcha).
- **Critères d'acceptation** : inscription, connexion et déconnexion testées en E2E ; suppression de compte = anonymisation du contributeur (les contributions restent sous `deleted-user-xxxx`, conformément aux CGU) ; aucun e-mail en clair en base.
- **Durée** : 8 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/adr (auth ADR), docs/08-legal-checklist.md (RGPD items).
Goal: contributor accounts. Implement behind ports/auth.py so the provider can change.
Magic-link email + GitHub OAuth, HttpOnly SameSite=Lax session cookies, CSRF protection for state-changing routes,
email stored encrypted + hashed for lookup, ToS version acceptance stored, account export (JSON) and deletion (anonymize to deleted-user-<id>,
keep contributions per ToS), rate-limited signup with privacy-friendly captcha (propose options). E2E tests for the full flow.
```

### S20 · API de contribution et machine à états

- **Tâches** : `POST /v1/contributions` (types `add_source` et `add_statement` en premier) ; schémas de payload versionnés ; **URL obligatoire**, horodatage obligatoire pour l'audio et la vidéo, **aucun fichier téléversé** ; quotas par niveau de réputation ; état visible par le contributeur ; contenus en attente **jamais** publics.
- **Critères d'acceptation** : une soumission sans URL ou avec un fichier est rejetée (422) ; une contribution en attente n'apparaît dans aucune route publique (test sur toutes les routes de lecture) ; les transitions respectent la machine à états du domaine (réutilisée).
- **Durée** : 8 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/03-architecture.md §3.4.5 and §3.6.
Goal: contribution submission API reusing the domain state machine and the bot pipeline.
- Versioned Pydantic payload schemas: add_source{url, kind, published_at?}, add_statement{source_url, person_id, quote_text,
  char_hint? | start_ts, end_ts for AV}. URL mandatory, timestamps mandatory for AV, NO file upload field anywhere.
- Quotas per reputation tier (settings). Contributor can see status + check results of own contributions.
- Enqueue verification tasks on submit. Test: a parametrized test hitting EVERY public read route asserting pending items never leak.
```

### S21 · Vérification automatique des textes et archivage

- **Tâches** : `Fetcher` (httpx, respect de robots.txt, limitation par domaine, User-Agent explicite) ; extraction trafilatura ; normalisation ; RapidFuzz avec seuils 95 / 85 ; contrôle de liste blanche des éditeurs ; détection de doublon (empreinte de la citation normalisée + trigrammes) ; archive Wayback (SPN2, file d'attente, ralentissement progressif) ; instantané interne privé (HTML gzip + SHA-256) ; jeu d'évaluation de vérification (100 cas : vrais, altérés, paraphrases, hors page) ; seuils calibrés et ADR.
- **Critères d'acceptation** : sur le jeu de vérification, faux positifs (citation altérée vérifiée) ≤ 1 %, rappel des vraies citations ≥ 90 % ; une erreur 429 du Wayback ne bloque pas la vérification (archive `pending`, nouvelle tentative).
- **Durée** : 10 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/02-tech-study.md §2.9.
Goal: automatic verification of text contributions + archiving.
- adapters/archive: wayback.py (SPN2 authenticated API, job polling, exponential backoff on 429, non-blocking), internal_snapshot.py
  (gzip HTML + sha256 to private S3 bucket; never publicly served).
- Fetcher: httpx, robots.txt respected, per-domain rate limit, explicit User-Agent with contact URL, size/time limits, content-type checks.
- Checks (plugins implementing ports.VerificationCheck): url_reachable, publisher_allowlist, text_match (trafilatura extract -> normalize
  [quotes, apostrophes, NBSP, case, ligatures, hyphenation] -> rapidfuzz partial_ratio, thresholds from settings), duplicate, archive_created.
- evals/datasets/verification_v1: build 100 cases (genuine, altered word, negation inserted, truncated, paraphrase, absent) from real pages
  (store snapshots as fixtures). `paroles eval verification` -> FPR/recall per category; tune thresholds; ADR.
```

### S22 · Vérification automatique de l'audio et de la vidéo

- **Tâches** : récupération du segment [début − 20 s ; fin + 20 s] (côté **poste local ou worker selon la source** : les podcasts passent par le serveur, YouTube reste en local ou en file manuelle) ; transcription Voxtral ; alignement de la citation soumise sur la transcription (WER sur la meilleure fenêtre glissante) ; contrôle de liste blanche AV ; seuils ; affichage du diff au relecteur.
- **Critères d'acceptation** : sur 40 cas (vrais, altérés, mauvais horodatage), WER de seuil calibré, faux positifs ≤ 2 % ; une source YouTube non récupérable côté serveur passe en `needs_review` avec un motif explicite, sans erreur.
- **Durée** : 8 h.

### S23 · Assistant d'extraction des citations dans un article

- **Tâches** : candidats par règles (« », verbes introducteurs) + attribution par LLM (sortie structurée) + **présence exacte obligatoire** + **citations directes uniquement** ; évaluation sur FRACAS (si l'accès est obtenu) ou sur 50 articles annotés ; l'interface propose, le contributeur choisit et confirme.
- **Critères d'acceptation** : précision ≥ 90 % sur les citations directes proposées ; aucune citation indirecte proposée comme citation.
- **Durée** : 8 h.

### S24 · Interface de contribution

- **Tâches** : assistant en 3 étapes (URL → passage ou horodatage → personne et contexte) ; affichage en direct des vérifications ; page « Mes contributions » ; règles de contribution en langage clair.
- **Critères d'acceptation** : test E2E de contribution valide jusqu'à `awaiting_review` ; messages d'échec compréhensibles (test des textes).
- **Durée** : 10 h.

### S25 · File de modération (administrateurs et modérateurs de confiance)

- **Tâches** : file unifiée (contributions en attente, signalements, retours de classement) ; décisions motivées ; notification au contributeur (exposé des motifs) ; recours interne (contestation simple).
- **Critères d'acceptation** : chaque décision produit une `moderation_action` complète et une notification ; un recours rouvre l'élément.
- **Durée** : 8 h.

*(Prompts S22 à S25 : même structure que les précédents. Génère-les avec la skill `/step S22` qui lit cette fiche et produit le prompt détaillé ; ou adapte le modèle de S21.)*

---

## V3 : validation communautaire

### S26 · Votes de relecture et algorithme de pont

- **Tâches** : `POST /v1/contributions/{id}/votes` (utile / pas utile + motifs) ; tâche nocturne `scoring_run` ; implémentation du noyau de factorisation (`r̂ = μ + i_u + i_n + f_u·f_n`, régularisation des ordonnées plus forte que celle des facteurs, comme dans la documentation de X) ; seuils de statut ; **test « golden »** contre le scorer open source de X sur un jeu synthétique ; démarrage à froid (relecteurs fondateurs, N minimum de votes).
- **Critères d'acceptation** : sur un jeu synthétique à deux camps, une contribution approuvée par un seul camp n'est **pas** validée, et une contribution approuvée par les deux l'est ; corrélation de Spearman ≥ 0,9 avec le scorer de référence sur le jeu synthétique.
- **Durée** : 14 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/02-tech-study.md §2.10 and the Community Notes ranking documentation
(https://communitynotes.x.com/guide/en/under-the-hood/ranking-notes — fetch it).
Goal: bridging-based validation of contributions.
- community/bridging.py: 1-D matrix factorization r_hat = mu + i_u + i_n + f_u*f_n trained by full-batch gradient descent (PyTorch, CPU),
  with intercept regularization stronger than factor regularization (cite the doc values; make them settings), deterministic seeds.
  Status rules from intercept thresholds; minimum ratings per contribution before the algorithm can decide; founders' bootstrap mode.
- Synthetic data generator: two polarized rater camps + neutral raters, contributions of types {bridging, camp-A-only, camp-B-only, bad}.
- Golden test: compare our intercepts to the reference scorer from github.com/twitter/communitynotes run on the same synthetic data
  (script in scripts/golden_cn.py, run manually, store expected output as fixture); Spearman >= 0.9.
- Nightly scoring_run task writing rater_factor/contribution_score; contributions move to published/rejected accordingly.
```

### S27 · Réputation et privilèges

- **Tâches** : score des contributeurs (acceptées et rejetées, pondérées par l'impact), *helpfulness* des évaluateurs (accord avec le statut final, comme dans CN), privilèges par palier (contribuer, relire, signaler en priorité, modérer) ; décroissance ; transparence (« pourquoi j'ai ce niveau »).
- **Critères d'acceptation** : la simulation de 1 000 utilisateurs synthétiques montre qu'un groupe coordonné ne peut pas atteindre le palier « modérer » en moins de X jours sans votes approuvés transversalement.
- **Durée** : 8 h.

### S28 · Anti-abus et campagnes coordonnées

- **Tâches** : signaux (comptes créés en rafale, votes corrélés, même ASN/empreinte, temps de vote trop court) ; quarantaine des votes suspects (exclus du scoring, pas de bannissement automatique) ; tableau de bord ; limitation de débit adaptative.
- **Critères d'acceptation** : la simulation d'une campagne de 50 faux comptes ne change le statut d'aucune contribution.
- **Durée** : 10 h.

### S29 · Droit de réponse complet et vérification d'identité

- **Tâches** : parcours pour les personnes concernées ou leurs équipes (vérification via un e-mail institutionnel, un courrier signé ou un compte officiel) ; publication de la réponse à côté du contenu ; délais suivis ; journal.
- **Durée** : 6 h.

*(Prompts S27 à S29 : générer avec `/step`.)*

---

## V2.5 · Ouverture internationale (après la V2)

### S30 · Premier pays supplémentaire et sous-ensemble d'évaluation multilingue
- **Objectif** : prouver que l'ajout d'un pays ne touche que des adaptateurs.
- **Tâches** : adaptateur ParlaMint (TEI) ou Hansard ; FTS par langue ; détection de langue ; 60 triplets d'évaluation dans la nouvelle langue (dont 20 « hypothèse en français, passage dans l'autre langue ») ; affichage en langue d'origine + traduction marquée.
- **Critères d'acceptation** : aucun fichier modifié hors `adapters/sources/<pays>/`, `publishers.yaml`, la config FTS et les évals ; F1 de position dans la nouvelle langue à moins de 0,05 du français, sinon analyse documentée.
- **Durée** : 12 h.

## Suivi

- [ ] S00 · [ ] S01 · [ ] S02 · [ ] S03 · [ ] S04 · [ ] S05 · [ ] S06
- [ ] S07 · [ ] S08 · [ ] S09 · [ ] S10 · [ ] S11
- [ ] S12 · [ ] S13 · [ ] S14
- [ ] S15 · [ ] S16 · [ ] S17 · [ ] S18 → **Démo MVP**
- [ ] S19 … S25 → **V2**
- [ ] S26 … S29 → **V3**
- [ ] S30 → **international**


---

# 6. CLAUDE.md et configuration Claude Code

Le fichier **`CLAUDE.md`** prêt à copier est à la racine de ce dossier (il est reproduit en annexe A du document maître). Il est rédigé **en anglais** (langue du code) et reprend les principes en tête : Claude le relit au début de chaque session, c'est la meilleure place pour des règles qui ne doivent jamais être oubliées. Il reste court (~100 lignes) et renvoie vers `docs/` pour le détail.

## 6.1 Ce qui est livré dans `.claude/`

| Fichier | Type | Rôle |
|---|---|---|
| `.claude/settings.json` | Paramètres projet (versionnés) | Permissions (autorise `make`, `uv run`, `pnpm`, `docker compose`, git en lecture et commit ; **interdit** de lire `.env*`, `rm -rf`, `push --force`) et déclaration des hooks |
| `.claude/hooks/protect-files.sh` | Hook `PreToolUse` (Edit\|Write) | **Bloque** (code de sortie 2) l'écriture dans `.env*`, dans les splits de test verrouillés, dans le client API généré et dans les migrations déjà commitées. Le message d'erreur est renvoyé à Claude, qui s'ajuste |
| `.claude/hooks/format-and-lint.sh` | Hook `PostToolUse` (Edit\|Write) | Formate (ruff format / prettier) et corrige (ruff --fix / eslint --fix) le fichier modifié, puis renvoie les erreurs restantes à Claude |
| `.claude/hooks/stop-checks.sh` | Hook `Stop` | Avant que Claude ne déclare avoir fini : mypy, import-linter, tests rapides et tsc **si du code a changé**. En cas d'échec, Claude doit continuer. Protégé contre les boucles infinies par `stop_hook_active` |
| `.claude/agents/neutrality-reviewer.md` | Sous-agent (lecture seule) | Relit les formulations d'interface, les prompts, le README et la méthodologie selon les principes 2 et 3 |
| `.claude/agents/ml-evaluator.md` | Sous-agent | Lance les évals (dev ou cassettes uniquement), compare aux résultats précédents, analyse les erreurs |
| `.claude/agents/schema-reviewer.md` | Sous-agent | Vérifie les migrations : réversibilité, révisions, filtres de visibilité, index, données personnelles |
| `.claude/skills/step/SKILL.md` | Commande `/step S07` | Exécute une étape de la roadmap avec le protocole standard (plan → tests → commits → critères → docs) |
| `.claude/skills/adr/SKILL.md` | Commande `/adr "titre"` | Crée un ADR à partir du gabarit et met à jour l'index |
| `.claude/skills/eval/SKILL.md` | Commande `/eval stance dev` | Lance une éval, refuse le split test sans « final test » explicite, délègue l'analyse au sous-agent |

Formats conformes à la documentation actuelle de Claude Code : les sous-agents de projet sont des fichiers Markdown avec un en-tête YAML dans `.claude/agents/` ; les skills de projet vivent dans `.claude/skills/<nom>/SKILL.md` (l'ancien format `.claude/commands/<nom>.md` fonctionne toujours) ; les hooks sont déclarés dans `.claude/settings.json`, reçoivent le JSON de l'événement sur l'entrée standard, et un code de sortie 2 bloque l'action en renvoyant stderr à Claude. Sources : https://code.claude.com/docs/en/hooks-guide · https://code.claude.com/docs/en/sub-agents · https://code.claude.com/docs/en/skills · https://code.claude.com/docs/en/memory

## 6.2 Installation

```bash
# depuis la racine du dépôt
chmod +x .claude/hooks/*.sh
# prérequis des hooks : jq, uv, pnpm
jq --version && uv --version && pnpm --version
```

Dans VS Code : ouvre le dépôt, lance Claude Code (extension ou terminal intégré), puis tape `/hooks` pour vérifier que les 3 hooks sont chargés et `/agents` pour les sous-agents.

## 6.3 Façon de travailler recommandée

1. **Une session par étape** : `/step S03`. En cas de dérive, `/clear` puis relance avec le prompt de l'étape.
2. **Mode plan** systématique pour les étapes ; tu valides le plan, c'est là que tu as le plus d'effet sur la qualité.
3. Les étapes qui ont une étape « STOP » (S03, S04) : tu fournis les fixtures ou validations demandées. C'est voulu : ce sont les points où une erreur d'interprétation des données coûte le plus cher.
4. Fin d'étape : PR GitHub, CI verte, merge. Ne commence pas l'étape suivante sur une CI rouge.
5. Mémoire : si tu corriges Claude sur une convention récurrente, ajoute une ligne dans `CLAUDE.md`, section *Working rules* ou *Do NOT* (garde-le court : moins de 150 lignes).

## 6.4 Points d'attention

- Le hook `Stop` lance des tests : garde le marqueur `slow` pour tout test de plus de 2 s, sinon chaque fin de tour devient lente.
- Les hooks utilisent `jq` : installe-le (`brew install jq` / `apt install jq` / `winget install jqlang.jq`). Sous Windows, utilise WSL2.
- `allowed-tools` d'une skill ne vaut que pour le tour où elle est invoquée.
- Avant de lancer une éval « live », le sous-agent `ml-evaluator` demande une confirmation, parce que ça coûte de l'argent.


---

# 7. Plan d'évaluation ML

Trois choses sont évaluées séparément, parce qu'elles échouent séparément :
1. **Recherche** : trouve-t-on les passages pertinents pour une hypothèse ?
2. **Position** : classe-t-on correctement la relation entre le passage et l'hypothèse ?
3. **Briques d'ingestion** : segmentation des tours, attribution des locuteurs, thèmes et (en V2) vérification et extraction des citations.

## 7.1 Construction du jeu annoté

### Hypothèses (requêtes)

- **70 à 80 hypothèses** rédigées par toi, puis relues par une seconde personne d'une autre sensibilité politique.
- **Équilibre par construction** :
  - chaque **famille politique** (6 familles de `persons.yaml`) apparaît dans au moins 10 hypothèses ;
  - **gabarits symétriques** : pour un thème, on formule l'hypothèse dans les deux sens et pour plusieurs bords (« X est favorable à la hausse du SMIC » et « X est opposé à la hausse du SMIC », appliqués à des personnes de familles différentes) ;
  - au moins 20 % d'hypothèses **sensibles** (violence, immigration, sécurité, laïcité, Europe, retraites…), parce que c'est là que l'erreur coûte le plus ;
  - au moins 15 % d'hypothèses **hors corpus probable** (pour mesurer la capacité à répondre « rien trouvé »).
- Formulations variées : affirmatives, négatives, avec modalité (« X souhaiterait… »).

### Candidats (pooling)

Pour éviter de favoriser un système : **pool = union des top 10** de BM25, du dense et de l'hybride (et du reranker quand il existe), dédupliquée et mélangée ; l'annotateur ne voit pas quel système a proposé quoi. Les passages jamais remontés sont supposés non pertinents (limite connue et documentée).

### Étiquettes

| Tâche | Étiquettes |
|---|---|
| Pertinence (recherche) | `2` = traite directement le sujet de l'hypothèse ; `1` = en rapport mais périphérique ; `0` = hors sujet |
| Position (uniquement si la pertinence vaut 1 ou 2) | `supports` (va dans le sens de l'hypothèse) ; `contradicts` (va contre) ; `nuanced` (les deux, conditions, réserves, position intermédiaire) ; `off_topic` |
| Drapeaux (multi) | `reported_speech` (cite ou résume un adversaire) ; `irony_suspected` ; `conditional` (« si… alors ») ; `question` (question rhétorique) ; `negation_scope` (négation qui inverse le sens) ; `needs_context` (inclassable sans le contexte) |

### Guide d'annotation (résumé, version complète dans `evals/annotation/GUIDE.md`)

1. On juge **uniquement le passage et son contexte affiché**, jamais ce qu'on sait de la personne par ailleurs.
2. L'hypothèse est celle **d'un utilisateur** ; elle peut être fausse, caricaturale ou mal posée. Si elle est trop vague pour être jugée, on étiquette `off_topic` avec une note.
3. **Discours rapporté** : « Mes adversaires disent qu'il faut tout privatiser » ne va pas dans le sens de « X veut tout privatiser ». On étiquette selon la position **de la personne**, sinon `nuanced` + `reported_speech` si c'est indécidable.
4. **Ironie** : on étiquette selon le sens voulu **seulement si l'ironie est manifeste dans le texte** (marqueurs, contexte) ; sinon `nuanced` + `irony_suspected`.
5. **Condition et négation** : « Je ne suis pas opposé à… sous réserve que… » → `nuanced`.
6. **Doute** → `nuanced` plutôt qu'une étiquette forte. Une fausse étiquette forte est l'erreur la plus grave.
7. Chaque cas difficile est consigné dans `GUIDE.md` (jurisprudence d'annotation, avec exemples), ce qui fait vivre le guide.

### Accord inter-annotateurs

- **30 % des items doublement annotés** (et 100 % des hypothèses sensibles), dont une partie par un annotateur **d'une autre sensibilité politique**.
- **Alpha de Krippendorff (nominal)** sur la position ; **kappa de Cohen pondéré** sur la pertinence graduée.
- Cible : α ≥ 0,67 pour publier (seuil classique pour des conclusions « provisoires ») ; α ≥ 0,80 visé en v2 du jeu. En dessous : on analyse la matrice de confusion entre annotateurs, on révise le guide et on réannote.
- Les désaccords sont **arbitrés** par discussion ; on garde les deux étiquettes d'origine dans le fichier (`annotations[]`) et l'étiquette arbitrée dans `gold`.

### Splits et hygiène

- `dev` (40 %) : itération sur les prompts, les seuils, le choix des modèles. `test` (60 %) : **verrouillé**, évalué **une seule fois** par version de système majeure.
- Stratification par étiquette, par famille politique et par type de source. **Pas de fuite** : une même hypothèse ne se trouve que dans un seul split.
- Les exemples *few-shot* des prompts viennent **exclusivement** de `dev`.
- `DATASHEET.md` : motivation, composition, processus de collecte, annotateurs (profil, sans identité), limites, licence (CC BY-SA 4.0 pour les annotations ; les textes sont des extraits sous leur licence d'origine).

### Jeux auxiliaires

| Jeu | Taille | Usage |
|---|---|---|
| `turns_v1` | 30 entretiens vie-publique | Segmentation des tours (S03) |
| `speakers_v1` | 20 épisodes | Attribution des locuteurs (S05) |
| `topics_v1` | 200 passages | Thèmes (S14) |
| `verification_v1` | 100 cas texte + 40 cas audio | Vérification (V2) |
| `quotes_v1` | 50 articles (+ FRACAS si accès) | Extraction des citations (V2) |

## 7.2 Métriques

**Recherche** (par hypothèse, moyennées, avec IC à 95 % par bootstrap) :
- **Recall@20** (métrique principale : ce que le classifieur verra ; un passage pertinent manqué est invisible pour l'utilisateur) ;
- nDCG@10, P@5, MRR ;
- taux de « rien trouvé » correct sur les hypothèses hors corpus ;
- latence p50/p95.

**Position** :
- **F1 macro** sur `{supports, contradicts, nuanced}` (+ `off_topic` rapporté séparément) ;
- **taux d'inversion critique** = proportion de `supports` prédits `contradicts` ou l'inverse (**métrique de sécurité n°1**, seuil ≤ 3 %) ;
- précision par classe forte (`supports`, `contradicts`) : on préfère sous-classer en `nuanced` que se tromper fortement ;
- **équité** : F1 macro par famille politique et **écart max** (seuil ≤ 0,08), taux d'inversion critique par famille ;
- calibration (ECE) de la confiance, si elle est affichée ;
- performance par drapeau (`reported_speech`, `irony_suspected`…) : c'est là que se trouvent les erreurs intéressantes ;
- coût moyen par recherche et latence.

**Bout en bout** (sur 30 hypothèses de test) : proportion de passages affichés dans la bonne colonne parmi ceux affichés (précision affichée) et rappel des passages *gold* pertinents.

## 7.3 Baselines

| Tâche | Systèmes comparés |
|---|---|
| Recherche | (1) BM25/FTS seul ; (2) dense Qwen3-0.6B ; (3) dense BGE-M3 ; (4) hybride RRF (meilleur dense) ; (5) hybride + bge-reranker-v2-m3 ; (6) hybride + Qwen3-Reranker-0.6B |
| Position | (a) classe majoritaire ; (b) NLI zéro-shot multilingue ; (c) LLM petit zéro-shot (Ministral ou Mistral Small) ; (d) LLM petit *few-shot* + drapeaux ; (e) LLM plus grand (Mistral Medium ou Large) pour mesurer le plafond ; (f) option recherche : modèle ouvert fine-tuné sur X-Stance (CC BY-NC, **évaluation seulement**) |
| Segmentation des tours | Règles v1 vs règles + LLM pour les cas ambigus |
| Thèmes | Similarité aux centroïdes seule vs centroïdes + arbitrage LLM |

## 7.4 Suivi des résultats dans le temps

- `paroles eval <task> --config evals/configs/<name>.yaml --split dev|test` → `evals/results/<YYYY-MM-DD>_<git-sha>_<config>.json` (métriques, IC, versions exactes des modèles et prompts, hash du jeu, coût).
- `LEADERBOARD.md` régénéré automatiquement (tableau par tâche, meilleure configuration en gras, lien vers le JSON).
- **CI** : `eval smoke` à chaque PR (30 items, cassettes, déterministe) ; échec si la régression dépasse les seuils de `evals/thresholds.yaml`.
- **Hebdomadaire** (workflow manuel ou cron) : eval complète sur dev avec les vraies API, pour détecter la **dérive du fournisseur** (même version annoncée, comportement différent).
- **Chaque changement de modèle ou de prompt en production** exige un résultat sur `test` et un ADR (ou une mise à jour de l'ADR-0005).
- La page `/methodologie` affiche les **métriques de la version en production**, avec leur date.
- **Boucle de retour** : les retours « Ce classement me semble faux » sont relus chaque mois. Les cas confirmés alimentent `dev` (jamais `test`) et la jurisprudence du guide.


---

# 8. Checklist juridique et éthique

> ⚠️ Je ne suis pas juriste. Cette liste sert à **préparer** une consultation, idéalement avec un avocat en droit de la presse et du numérique et un DPO, pas à la remplacer. Budget à prévoir : une consultation de quelques heures avant la mise en ligne publique, puis une avant la V2. Pistes moins coûteuses : cliniques juridiques universitaires, associations (La Quadrature du Net pour l'analyse, Regards Citoyens pour le retour d'expérience), permanences d'avocats de l'incubateur ou de la CCI.

Légende : **[MVP]** à régler avant la mise en ligne publique ; **[V2]** avant d'ouvrir les contributions ; **[V3]** avant la validation communautaire.

| # | Point à valider | Question précise pour le professionnel | Implications concrètes dans le code |
|---|---|---|---|
| 1 | **Statut de la plateforme** [MVP] | Pour le MVP (contenus sélectionnés et importés par nous), sommes-nous **éditeur** (responsabilité pleine) ? En V2, deviendrons-nous **hébergeur** (LCEN art. 6, DSA art. 6) pour les contributions, tout en restant éditeur des contenus importés et de l'interface ? | Champ `origin` (`bulk_import` ou `contribution`) et contributeur traçable sur chaque `statement` ; mentions légales distinctes ; **les contenus en attente ne sont jamais publics** (l'hébergeur réagit au signalement, l'éditeur répond de tout) |
| 2 | **Directeur de la publication et mentions légales** [MVP] | Quelle personne morale ? Qui est directeur de la publication ? Peut-on être un particulier ? (LCEN art. 6-III) | Page `/mentions-legales` alimentée par la configuration ; identité de l'hébergeur (VPS) |
| 3 | **Diffamation (loi du 29/07/1881)** [MVP] | Le fait d'afficher, pour une **hypothèse saisie par un tiers** (« X soutient les violences »), des citations classées « va dans ce sens » peut-il être regardé comme une **imputation d'un fait** par la plateforme ? Quelles précautions de présentation sont suffisantes ? Prescription de 3 mois : à partir de quand court-elle pour un contenu en ligne ? | Libellé « Votre hypothèse » ; **pas de verdict ni de score** ; colonnes toujours côte à côte ; pages de recherche en `noindex` et titre neutre ; partage par identifiant opaque ; aperçu social sans l'hypothèse ; avertissement permanent ; journal `claim_query` (durée limitée) pour répondre à une réquisition |
| 4 | **Exactitude des citations** [MVP] | Une citation exacte mais **mal attribuée** (erreur de diarisation) ou **sortie de son contexte** engage-t-elle la responsabilité ? Quel délai de correction est raisonnable ? | Attribution audio validée par un humain avant publication ; contexte toujours accessible ; niveau de vérification affiché ; masquage conservatoire en 1 clic ; `revision` avec motif ; catégorie de signalement `wrong_attribution` / `out_of_context` traitée en priorité |
| 5 | **RGPD, base légale** [MVP] | Les propos politiques révèlent des **opinions politiques** (art. 9). Peut-on s'appuyer sur l'art. 9.2.e (**données manifestement rendues publiques par la personne**) pour des discours publics, des débats parlementaires et des interviews ? Sinon, l'exception **journalistique** (art. 85 RGPD, art. 80 de la loi Informatique et Libertés) ou **de recherche** (art. 89) est-elle applicable à notre projet ? Quelle base de l'art. 6 retenir (intérêt légitime, mission d'information) ? | Registre des traitements (`docs/legal/registre.md`) ; périmètre limité aux **propos tenus publiquement en qualité de personnalité publique** (champ `kind` et `is_in_mvp_scope`) ; **aucune inférence d'opinion stockée sur la personne** (pas de table « position de X ») ; pas de propos privés ni de comptes personnels non publics |
| 6 | **AIPD (analyse d'impact)** [MVP] | L'AIPD est-elle obligatoire (données sensibles à grande échelle, évaluation systématique) ? Qui la rédige et la valide ? | `docs/legal/aipd.md` (modèle CNIL / logiciel PIA) ; mesures : minimisation, journaux, durées de conservation, sécurité ; à mettre à jour à chaque version majeure |
| 7 | **Droits des personnes concernées** [MVP] | Comment articuler le droit d'opposition (art. 21) et d'effacement (art. 17) des personnalités avec la liberté d'information (art. 17.3.a) ? Délai de réponse : 1 mois. | Point de contact RGPD ; procédure `docs/legal/droits.md` ; gel conservatoire possible (`visibility=hidden_moderated`) pendant l'examen ; décisions journalisées |
| 8 | **Données des utilisateurs** [MVP/V2] | Durées de conservation des journaux de recherche, des adresses IP (limitation de débit) et des e-mails des contributeurs ? Faut-il un bandeau cookies (analytics) ? | `client_fingerprint_hash` salé et **purgé à 30 jours** (tâche planifiée testée) ; analytics sans cookie (Plausible ou Matomo configuré en exemption CNIL) ou aucun ; e-mails chiffrés ; export et suppression de compte (V2) ; `docs/legal/retention.md` = source unique des durées, reprises par les tâches de purge |
| 9 | **DSA : obligations applicables** [MVP/V2] | Statut micro ou petite entreprise (< 50 salariés et < 10 M€) : quelles obligations restent (points de contact art. 11-12, CGU art. 14, notification et action art. 16, exposé des motifs art. 17) ? Faut-il un rapport de transparence ? | `/contact-dsa` (autorités + utilisateurs) ; formulaire de notification structuré (art. 16 : motifs, URL, identité si requise, déclaration de bonne foi) ; accusé de réception ; `moderation_action` avec faits, fondement, caractère automatisé ou non ; notification au contributeur ; CGU décrivant la modération et les outils automatisés |
| 10 | **Droit de réponse** [MVP] | Le droit de réponse en ligne (LCEN art. 6-IV, décret 2007-1527) s'applique-t-il à un service qui publie des citations ? Délais (3 mois pour demander, 3 jours pour insérer) et forme ? | Formulaire `right_of_reply` ; affichage de la réponse **à côté** du contenu ; suivi des délais dans l'interface d'administration (alerte J+2) ; journal |
| 11 | **Droit d'auteur : discours et transcriptions** [MVP] | Les discours publics (art. L.122-5 3° b et c du CPI : discours destinés au public, revue de presse, courte citation) peuvent-ils être reproduits **intégralement** dans l'index et **partiellement** à l'affichage ? Une transcription intégrale d'une émission est-elle une reproduction de l'œuvre audiovisuelle (droits du producteur et de l'animateur) ? | vie-publique (Licence Ouverte) : affichage OK ; émissions : **transcription stockée pour l'indexation, affichage limité** à un extrait plus son contexte (paramètre `MAX_DISPLAY_WORDS`, ex. 150), et **lien vers la source** ; jamais d'audio ni de vidéo hébergés ; les répliques des journalistes ne sont affichées qu'en contexte court |
| 12 | **Droit voisin des éditeurs de presse** [V2] | Quelle longueur d'extrait d'un article est admissible (art. L.218-2 du CPI : « très courts extraits ») ? L'instantané interne privé (preuve) est-il une reproduction problématique ? | Seule la citation directe de la personne est stockée et affichée, **pas le texte de l'article** ; instantané interne privé, jamais servi, conservé X mois (à valider), avec purge ; lien vers l'article et vers l'archive Wayback |
| 13 | **Réutilisation des données publiques** [MVP] | Conditions de la Licence Ouverte 2.0 (mention de la source, de la date de mise à jour) ; compatibilité avec la licence ODbL de notre base | Attribution automatique sur chaque prise de parole (« Source : vie-publique.fr / DILA, Licence Ouverte 2.0, mis à jour le… ») ; `source.license` obligatoire |
| 14 | **Conditions d'utilisation de YouTube et des plateformes** [MVP] | Le téléchargement de l'audio pour transcription est-il compatible avec les CGU de YouTube ? Les flux de podcasts autorisent-ils ce traitement ? | Privilégier les podcasts ; YouTube via un poste local, uniquement pour la transcription, sans conservation ; lien vers la vidéo d'origine ; liste des émissions et de leurs conditions dans `publishers.yaml` |
| 15 | **IA : transparence et AI Act** [MVP] | Le classement par LLM relève-t-il d'obligations de transparence (AI Act, art. 50, contenus générés ou manipulés ; calendrier d'application à vérifier) ? | Mention claire « classement automatique par un modèle de langue, susceptible d'erreurs » à côté de chaque étiquette ; **aucun texte généré au sujet d'une personne** ; méthodologie publique ; `engine` et `prompt_version` exposés |
| 16 | **Contributions et licences** [V2] | Quelles clauses de cession ou de licence dans les CGU pour les contributions (ODbL/DbCL) ? Faut-il une DCO pour le code ? | Case CGU versionnée ; licence affichée au moment de contribuer ; DCO (`Signed-off-by`) vérifiée en CI pour les PR de code |
| 17 | **Modération et responsabilité des relecteurs** [V3] | Les relecteurs bénévoles engagent-ils leur responsabilité ? La décision algorithmique (pont) doit-elle pouvoir être contestée devant un humain ? | Décision finale contestable (recours → modérateur humain) ; `moderation_action.automated=true` pour les décisions algorithmiques ; transparence sur l'algorithme (code publié) |
| 18 | **Période électorale** [MVP] | Obligations particulières en période électorale (pluralisme, règles de l'ARCOM pour les médias audiovisuels, qui ne nous visent pas en principe) ? Risque d'instrumentalisation ? | Grille d'équilibre et page `/couverture` publiques ; vigilance accrue (modération renforcée) ; possibilité de geler l'ajout de nouvelles personnalités |
| 20 | **Publication a posteriori des contributions** [V2] | Publier les contributions avec une étiquette, puis modérer sur signalement, est-ce compatible avec le statut d'hébergeur ? À l'inverse, la vérification automatique et le masquage par défaut des contenus non vérifiables constituent-ils un contrôle éditorial qui ferait perdre ce statut ? | Champ `layer` ; journal des décisions automatiques (`verification_check`, `moderation_action.automated`) ; signalement « faux / deepfake » traité en priorité |
| 21 | **Ajout de personnes par les utilisateurs** [V2] | Où passe la limite entre personnalité publique et personne privée ? Est-ce que « a une entrée Wikidata » suffit ? Quid des personnes dont la notoriété est passagère (buzz) ? | Ajout libre seulement avec QID ; sinon file de revue ; catégorie de signalement `private_person` → masquage immédiat |
| 22 | **Pseudonymat et identification** [V2] | Quelles données d'identification des contributeurs doit-on conserver, et combien de temps (obligations des hébergeurs en France, réquisitions) ? | Données minimales chiffrées ; durée inscrite dans `retention.md` ; profil public sans données personnelles |
| 23 | **Lois étrangères** [V2.5] | Quels risques pour des propos de personnalités étrangères consultés à l'étranger (diffamation au Royaume-Uni, aux États-Unis…) ? Où doit-on attendre une assignation ? | Mentions par pays dans les CGU ; procédure de signalement multilingue ; géoblocage possible au cas par cas (dernier recours) |
| 19 | **Sécurité** [MVP] | Niveau de sécurité attendu (art. 32 RGPD) ; notification des violations (72 h) | Chiffrement en transit (TLS) et au repos (sauvegardes chiffrées avec age) ; moindre privilège (rôle SQL) ; MFA sur les comptes d'hébergement et GitHub ; procédure d'incident `docs/ops/incident.md` |

### Durées de conservation proposées (à valider, centralisées dans `docs/legal/retention.md`)

| Donnée | Durée proposée | Mécanisme |
|---|---|---|
| Empreinte IP hachée (anti-abus) | 30 jours | Tâche `purge_fingerprints` quotidienne |
| `claim_query` (hypothèses saisies) | 12 mois, puis agrégation anonyme | Tâche mensuelle ; aucun lien vers un utilisateur au MVP |
| Journaux applicatifs | 90 jours | Rotation Docker / Loki |
| Signalements et décisions de modération | 3 ans après clôture (prescription, preuve) ⚠️ | Archivage puis purge |
| Comptes supprimés | Anonymisation immédiate ; contributions conservées sous pseudonyme | Procédure `delete_account` |
| Instantanés internes de sources (V2) | À fixer avec le juriste | Purge planifiée |
| Audio téléchargé pour transcription | Supprimé immédiatement après la transcription | CLI + test |


---

# 9. Risques principaux et parades

Échelle : P = probabilité, I = impact (1 = faible, 3 = fort). Classés par criticité (P × I).

| # | Risque | Type | P | I | Parades | Signal d'alerte |
|---|---|---|---|---|---|---|
| R1 | **Mauvaise attribution** : la question d'un journaliste ou la phrase d'un adversaire attribuée à la personnalité (entretiens vie-publique, diarisation des débats) | Technique et juridique | 3 | 3 | Segmentation des tours avec fixtures et seuil ≥ 95 % ; validation humaine des locuteurs audio ; `ContextTurn` séparés ; drapeau `reported_speech` ; catégorie de signalement prioritaire | Signalements `wrong_attribution` > 1 par mois |
| R2 | **Erreur de position forte** (un passage « contre » classé « pour ») sur un sujet sensible, puis capture d'écran virale | Réputation et juridique | 2 | 3 | Métrique d'inversion critique ≤ 3 % ; repli `nuanced` en cas de doute ou de confiance faible ; pas de verdict ; contexte à un clic ; mention de l'automatisation ; bouton de retour ; relecture mensuelle des retours | Retours « classement faux » > 5 % des affichages |
| R3 | **Perception de partialité** (« plateforme de gauche ou de droite ») | Perception | 3 | 2 | Grille d'équilibre publiée ; page `/couverture` ; métriques d'équité par famille ; hypothèses d'évaluation symétriques ; relecteurs de sensibilités différentes ; code, prompts et méthodologie publics ; vocabulaire d'interface relu par un sous-agent de neutralité | Critiques récurrentes du même bord ; déséquilibre de couverture > 30 % entre familles |
| R4 | **Déséquilibre de couverture des sources** (vie-publique est dominé par l'exécutif ; les députés de l'opposition sont plus présents à l'AN ; les émissions choisies ont leur propre biais) | Données et perception | 3 | 2 | Le mesurer et l'afficher (`/couverture`) ; choisir les émissions pour diversifier ; avertissement « absence de résultat ≠ absence de prise de position » | Écart du nombre médian de passages par personne entre familles |
| R5 | **Contentieux en diffamation ou mise en demeure** | Juridique | 2 | 3 | Checklist §8 validée avant la mise en ligne ; masquage conservatoire ; droit de réponse ; `noindex` des recherches ; structure juridique (association) ; assurance responsabilité civile professionnelle ⚠️ | Toute mise en demeure → procédure `docs/ops/legal-incident.md` |
| R6 | **Blocage de YouTube** et fragilité de l'ingestion audio | Technique | 3 | 1 | Podcasts d'abord ; récupération locale ; l'audio n'est pas sur le chemin critique de la démo | Échecs de `media fetch` |
| R7 | **Dérive ou fin de vie du fournisseur de LLM ou d'ASR** (changement de comportement, de prix, de disponibilité) | Technique et coût | 2 | 2 | Ports et adaptateurs ; versions de modèle datées ; eval hebdomadaire ; baseline NLI et option modèle ouvert ; cache des jugements | Variation des métriques > IC entre deux evals hebdomadaires |
| R8 | **Explosion des coûts** (bots, trafic viral) | Coût | 2 | 2 | Cache par (passage, hypothèse) ; plafond budgétaire applicatif avec repli « non classé » ; limitation de débit par IP ; captcha léger si abus ; alertes à 80 % | Coût journalier > 2 × la moyenne |
| R9 | **Disponibilité et prix de l'hébergement** (hausses Hetzner en 2026, capacité limitée) | Coût | 2 | 1 | Infrastructure décrite en Compose (portable) ; sauvegardes testées ; alternatives listées (Netcup, OVH, Scaleway) | — |
| R10 | **Campagne coordonnée ou vandalisme** (V2/V3) | Modération | 2 | 3 | Contenus en attente invisibles ; quotas par réputation ; algorithme de pont avec minimum de votes ; détection de corrélation ; quarantaine des votes ; recours humain | Pic d'inscriptions ou de votes corrélés |
| R11 | **Deepfakes audio et vidéo** soumis en V2 | Modération | 2 | 3 | Liste blanche d'éditeurs AV pour le niveau « vérifié » ; sinon en attente plus revue humaine ; pas de promesse de détection automatique | Contribution AV hors liste blanche avec beaucoup de votes |
| R12 | **Surcharge du mainteneur unique** (modération, signalements, droits de réponse) | Organisation | 3 | 2 | Périmètre MVP sans contributions publiques ; outils d'administration efficaces ; recrutement de modérateurs de confiance avant la V2 ; SLA affichés réalistes | Arriéré de signalements > 7 jours |
| R13 | **Surapprentissage de l'évaluation** (prompts réglés sur le test) | ML | 2 | 2 | Test verrouillé (hook) ; une seule évaluation par version ; *few-shot* tirés de dev ; jeu v2 constitué plus tard avec de nouvelles hypothèses | Écart dev/test > 10 points |
| R14 | **Qualité de l'ASR** sur les noms propres et les sigles (« LFI », « 49.3 ») | Technique | 3 | 1 | Biais de contexte Voxtral (liste de noms, expérimental pour le français) ; normalisation ; la recherche lexicale tolère les variantes (trigrammes) ; l'affichage renvoie toujours au média | Recherches nominatives sans résultat audio |
| R15 | **Projet abandonné à mi-chemin** (temps ou motivation) | Organisation | 2 | 2 | Jalons démontrables tous les 3 à 4 semaines (S06 : corpus consultable ; S11 : recherche en API ; S14 : démo locale) ; portfolio valorisable à chaque jalon (README et résultats d'éval) | Plus de 2 semaines sans commit |
| R17 | **Faux publiés via la couche communautaire** (citation inventée sur une source non vérifiable, capture d'écran truquée, deepfake) | Modération et juridique | 3 | 3 | ADR-0009 : la contradiction bloque ; non vérifiable = masqué par défaut et étiqueté ; quotas et période probatoire pour les nouveaux comptes ; pas de fichiers téléversés ; signalement prioritaire ; retrait en masse par compte | Taux de retrait après signalement > 2 % des non vérifiés |
| R18 | **Ajout de personnes privées ou visées par du harcèlement** | Juridique et éthique | 2 | 3 | Ajout libre seulement avec QID Wikidata ; file de revue sinon ; masquage immédiat sur signalement `private_person` | Tout signalement de ce type |
| R16 | **Fin de maintenance de dépendances clés** (Procrastinate cherche des mainteneurs ; FastAPI Users en maintenance) | Technique | 2 | 1 | Ports ; alternatives documentées dans les ADR ; tests de contrat | Pas de release depuis 12 mois |

### Les trois paris à surveiller en priorité

1. **R1 (attribution)** : c'est le principe n°1. Mieux vaut moins de données correctement attribuées que beaucoup de données douteuses.
2. **R2 + R3 (erreurs et perception)** : la confiance se perd à la première capture d'écran. Pas de verdict, côte à côte, contexte, méthode publique.
3. **R12 (charge)** : la V2 n'ouvre qu'une fois les outils de modération prêts et au moins 3 modérateurs de confiance recrutés.


---

# 10. Licences recommandées

## 10.1 Code : **AGPL-3.0-or-later**

| Option | Conséquences |
|---|---|
| **AGPL-3.0** ✅ | Quiconque fait tourner une version **modifiée** de la plateforme en ligne doit en publier le code source. Ça empêche un acteur (média, parti, entreprise) de reprendre le code, de modifier discrètement le classement ou la méthodologie et de l'exploiter en boîte noire. C'est **cohérent avec le principe n°3** (méthodologie publique) et avec l'écosystème civic tech français (CaptainFact, NosDéputés.fr sont en AGPL). Compatible avec nos dépendances (MIT, BSD, Apache 2.0) et avec ParadeDB (AGPL) si on l'adopte un jour. Inconvénient : certaines entreprises refusent par principe de réutiliser du code AGPL. |
| MIT | Réutilisation maximale, y compris dans des produits fermés : un fork opaque et « orienté » de la plateforme devient possible et légal. Plus « portfolio-friendly », mais contraire à l'esprit du projet. |
| Hybride | AGPL pour l'application, MIT pour des bibliothèques détachables (par exemple `paroles-eval` ou le noyau de l'algorithme de pont), si tu veux maximiser leur réutilisation. **Option recommandée plus tard**, si un module mérite d'être publié séparément. |

Mise en œuvre : fichier `LICENSE` (texte complet), en-têtes SPDX (`# SPDX-License-Identifier: AGPL-3.0-or-later`) vérifiés par `reuse lint` en CI, contributions de code sous **DCO** (`git commit -s`), lien « Code source » dans le pied de page du site (obligation AGPL §13).

## 10.2 Base de données collaborative : **ODbL 1.0** (+ DbCL pour les contenus produits par la plateforme)

| Option | Conséquences |
|---|---|
| **ODbL 1.0** ✅ | Licence *share-alike* pensée **pour les bases de données** (la structure et la sélection) : un réutilisateur qui publie une base dérivée doit la partager sous ODbL, avec attribution. Utilisée par OpenStreetMap et par plusieurs jeux de données publics français. Mieux adaptée qu'une licence Creative Commons, qui vise les œuvres plutôt que les bases. **La Licence Ouverte 2.0 (Etalab) est compatible** avec une réutilisation sous ODbL (attribution conservée). |
| CC BY-SA 4.0 | Possible, mais moins précise sur les droits *sui generis* des producteurs de bases ; à garder pour la documentation et les annotations. |
| CC0 / Licence Ouverte | Réutilisation maximale, y compris dans des bases fermées : on perd la garantie que les améliorations reviennent à la communauté. |

**Attention, point clé** : nous ne pouvons licencier que **ce qui nous appartient** (la structure, la sélection, les métadonnées, les attributions, les étiquettes, les liens). **Les propos eux-mêmes restent sous leur régime propre** : Licence Ouverte pour vie-publique et l'AN ; droits du diffuseur pour les extraits d'émissions (courte citation) ; droit voisin pour la presse. D'où un fichier `DATA_LICENSE.md` qui précise :
- la base (schéma, sélection, métadonnées, attributions, étiquettes de thème et de position, liens) : **ODbL 1.0** ;
- les contenus produits par la plateforme ou les contributeurs (contexte rédigé, métadonnées) : **DbCL 1.0** ;
- les extraits de discours et d'émissions : **régime de la source**, indiqué sur chaque enregistrement (`source.license`) ; les dumps publics **excluent** les textes dont la licence ne permet pas la redistribution (seulement les identifiants, les horodatages et les URL).

## 10.3 Autres artefacts

| Artefact | Licence |
|---|---|
| Documentation et méthodologie | CC BY-SA 4.0 |
| Jeu d'évaluation (annotations) | CC BY-SA 4.0 ; extraits de textes sous leur licence d'origine ; dataset publié sur Hugging Face avec une *dataset card* |
| Prompts | AGPL (ils font partie du code) |
| Modèles tiers | Respect de leurs licences (Apache 2.0, MIT, CC BY 4.0 pour pyannote et Parakeet avec attribution) ; tableau dans `docs/licenses-third-party.md` généré par `pip-licenses` + `license-checker` |


---

# Annexe A — CLAUDE.md

À copier tel quel à la racine du dépôt.

````markdown
# CLAUDE.md — paroles

Open, collaborative platform that indexes **real, sourced public statements** of public figures (France first, international later) and lets users test a
*hypothesis* ("X supports Y") against them. Retrieval + stance classification, results shown side by side with context.
Project codename: `paroles` (final name TBD).

## Non-negotiable principles (read before every task)

1. **Facts only.** Only verbatim words of the person, always linked to an original source (+ timestamp for audio/video).
   A journalist's paraphrase is NEVER a quote. `statement.is_direct_quote` is always true.
2. **The platform never concludes.** No sentence like "X supports Y" is ever generated, stored as a fact about a person, or displayed.
   The user's claim is "Votre hypothèse". "Va dans ce sens" and "Va contre" columns are ALWAYS rendered side by side, even when empty.
   No verdict, no score, no ratio, no aggregated "position" of a person, no LLM prose about a person — labels + evidence spans only.
3. **Neutrality.** Balanced coverage (see `data/registry/persons.yaml` balance grid), public methodology, open source. UI wording must
   pass the neutrality check (subagent `neutrality-reviewer` + `tests/unit/test_neutral_wording.py`).
4. **Full traceability.** Every statement → source URL, archive, contributor (bot or human), revision history with reasons.
   Every ML output stores `engine`, `engine_version`, `prompt_version`.
5. **Two data layers** (ADR-0009): `curated` (our bulk imports) and `community` (user contributions). Same pipeline, same schema.
   Community content is published with its verification label and contributor (`@handle`). Content whose automatic check
   **contradicts** it (quote absent from a readable source, ASR mismatch) is NEVER public. `unverifiable` content is hidden from
   default search. No source URL, uploaded files or private individuals → rejected. Every read route filters on `is_searchable`.
6. **Multilingual by design**: quotes are always shown in their original language (`statement.language`); machine translations
   are labeled and never used as quotes.

## Dev environment (maintainer)

Native **Windows 11**, VS Code, **Git Bash** as shell (no WSL), Docker Desktop. Postgres runs in Docker (`make db`);
API (`make api`) and web (`make web`) run natively for fast reload; `make up-full` runs everything in Docker (CI/prod-like).
All scripts and Makefile recipes must work in Git Bash on Windows AND on Linux CI: forward slashes, LF line endings
(`.gitattributes`), venv python at `backend/.venv/Scripts/python.exe` on Windows. Phase 0 prompts: `docs/prompts/phase-0.md`.

## Stack (versions pinned by `backend/uv.lock` and `frontend/pnpm-lock.yaml`)

- Python 3.13, uv, FastAPI, Pydantic v2, SQLAlchemy 2 (async) + Alembic, psycopg 3, Procrastinate (Postgres task queue), Typer CLI, structlog
- PostgreSQL 18 + pgvector (halfvec 1024, HNSW) + French FTS (`paroles_fr` config, unaccent)
- ML (behind ports): Voxtral (ASR + diarization, Mistral API), Qwen3-Embedding-0.6B / BGE-M3, bge-reranker-v2-m3,
  Mistral Small (stance, structured output), NLI baseline
- Frontend: Next.js 16 (App Router), React 19, TypeScript strict, Tailwind, shadcn/ui, client generated from OpenAPI
- Ops: Docker Compose, Caddy, GitHub Actions → GHCR, EU VPS, Langfuse (EU), GlitchTip

## Repository map

```
backend/src/paroles/{domain,ports,application,adapters/{db,ml,sources,archive,queue},pipelines,api,worker,cli,community}
backend/tests/{unit,integration,contract,fixtures,cassettes}   backend/migrations/
frontend/src/{app,components,lib/api (GENERATED),i18n/fr.ts}
data/registry/{persons,publishers,topics}.yaml   data/demo/   scripts/ (setup, checks)
docs/prompts/phase-0.md (session prompts)
evals/{datasets,annotation,configs,results}       docs/ (architecture, roadmap, adr/ …)
```
Details: `docs/03-architecture.md` (data model §3.4, API §3.5), `docs/04-quality.md`.

## Commands

| Task | Command |
|---|---|
| Install | `cd backend && uv sync --all-groups` · `cd frontend && pnpm install` |
| Run stack | `make db` then `make api` (:8000) and `make web` (:3000) in separate terminals · `make up-full` (all in Docker) · `make demo` (later) |
| Tests (fast) | `make test` (= `uv run pytest -m "not slow and not integration and not ml and not live"`) |
| Tests (all CI) | `make test-int` · frontend `pnpm test` · e2e `pnpm e2e` |
| Lint/type | `make lint` (ruff check, ruff format --check, mypy --strict, lint-imports, eslint, tsc) · `make fmt` |
| DB | `make migrate` · new migration: `uv run alembic revision --autogenerate -m "..."` (always review the diff) |
| API client | `make gen-api` (export OpenAPI → regenerate `frontend/src/lib/api`) |
| Eval | `uv run paroles eval smoke --cassettes` · `uv run paroles eval stance --config evals/configs/<x>.yaml --split dev` |
| Ingest | `uv run paroles ingest vie-publique --since 2017-01-01 --limit 100 --dry-run` |

## Code conventions

- Code, identifiers, comments, docstrings, commit messages: **English**. UI strings, methodology, `docs/`: **French**.
- Hexagonal: `domain` imports nothing internal; `application` uses `ports` only; `api` never imports `adapters.ml` (enforced by import-linter).
- mypy `--strict` must pass; no bare `# type: ignore` (always `[code]` + reason). TS `strict` + `noUncheckedIndexedAccess`.
- Config only via `paroles.settings.Settings`; never read `os.environ` elsewhere. Secrets are `SecretStr`, never logged.
- Errors: domain exceptions in `paroles.domain.errors`; adapters translate third-party exceptions.
- Every write to a versioned entity goes through its repository (writes a `revision` in the same transaction).
- New ML engine = new adapter + contract test + eval run + ADR. Prompts live in `adapters/ml/prompts/*.md`, versioned.
- Conventional Commits (`feat(search): …`). Small, atomic commits.

## Working rules

1. **Plan first** for any non-trivial task: list files, tests, risks; wait for approval when asked.
2. **Tests before "done"**: a task is finished only when `make lint` and `make test` pass (and `make test-int` if DB code changed).
   Write/extend tests with the change; bug fix = failing test first.
3. **No new dependency without justification** (in the plan and commit message; ADR if structural). Prefer stdlib or existing deps.
4. **Update docs**: relevant `docs/*.md`, an ADR (`/adr`) for decisions, tick the step in `docs/05-roadmap.md`.
5. **Never put secrets in code, tests, fixtures or logs.** Use `.env` (gitignored) and `.env.example` with placeholders.
6. **Never generate conclusions about a person** — in UI text, prompts, test fixtures, README or commit messages.
7. Tests never call real external APIs (use fakes or cassettes; real calls only under `@pytest.mark.live`).
8. When uncertain about a library version, API or legal point: say so and check docs; do not guess.

## Do NOT

- Do not modify `evals/datasets/*/test.jsonl` (locked) or tune prompts/thresholds on the test split.
- Do not download media from YouTube on the server, nor store audio/video files (temp only, deleted after transcription).
- Do not store full press articles publicly; only the person's direct quote + link (+ private snapshot in V2).
- Do not bypass the Contribution pipeline to insert statements (bulk imports are bot contributions).
- Do not add verdict/score/ratio UI, "X thinks/supports…" wording, or SEO-indexable claim pages (`noindex`, neutral titles).
- Do not edit `frontend/src/lib/api/` by hand, nor applied Alembic migrations (create a new one).
- Do not introduce microservices, Kubernetes, Redis or a second datastore without an accepted ADR.

## Useful project tooling (.claude/)

- Hooks: auto-format + lint on edited Python/TS files; fast checks on Stop; edits to `.env*` and locked test sets are blocked.
- Subagents: `neutrality-reviewer` (UI/prompt wording), `ml-evaluator` (run evals, compare to baseline), `schema-reviewer` (migrations, traceability).
- Skills: `/step S07` (run a roadmap step with the standard protocol), `/adr "title"`, `/eval stance dev`.

````

---

# Annexe B — Configuration .claude/

### `.claude/settings.json`

````json
{
  "permissions": {
    "allow": [
      "Bash(make:*)",
      "Bash(uv run:*)",
      "Bash(uv sync:*)",
      "Bash(uv add:*)",
      "Bash(pnpm:*)",
      "Bash(docker compose:*)",
      "Bash(git status)",
      "Bash(git diff:*)",
      "Bash(git log:*)",
      "Bash(git add:*)",
      "Bash(git commit:*)",
      "Bash(bash scripts/check-env.sh)",
      "Bash(git switch:*)",
      "Bash(git checkout -b:*)",
      "Bash(curl -s localhost:*)"
    ],
    "deny": [
      "Read(./.env)",
      "Read(./.env.*)",
      "Read(./backend/.env)",
      "Bash(git push --force:*)",
      "Bash(rm -rf:*)"
    ]
  },
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          {
            "type": "command",
            "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/protect-files.sh"
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          {
            "type": "command",
            "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/format-and-lint.sh"
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/stop-checks.sh",
            "timeout": 300
          }
        ]
      }
    ]
  }
}
````

### `.claude/hooks/protect-files.sh`

````bash
#!/usr/bin/env bash
# PreToolUse hook (Edit|Write): block edits to secrets, locked eval test splits,
# generated API client and already-applied migrations. Exit 2 = block, stderr is fed back to Claude.
set -euo pipefail

INPUT="$(cat)"
FILE_PATH="$(printf '%s' "$INPUT" | jq -r '.tool_input.file_path // empty')"
# Windows (Git Bash): normalize C:\path\to\file -> C:/path/to/file so patterns match
FILE_PATH="${FILE_PATH//\\//}"
[ -z "$FILE_PATH" ] && exit 0

case "$FILE_PATH" in
  */.env|*/.env.*)
    [[ "$FILE_PATH" == *".env.example" ]] && exit 0
    echo "Blocked: never write secrets files ($FILE_PATH). Edit .env.example with placeholders instead." >&2
    exit 2 ;;
  */evals/datasets/*/test.jsonl)
    echo "Blocked: $FILE_PATH is a LOCKED test split. Create a new dataset version instead (see docs/07-evaluation.md)." >&2
    exit 2 ;;
  */frontend/src/lib/api/*)
    echo "Blocked: $FILE_PATH is generated. Change the backend schema and run 'make gen-api'." >&2
    exit 2 ;;
  */backend/migrations/versions/*.py)
    # Allow creating new migrations, block editing migrations already committed to git.
    if [ -f "$FILE_PATH" ] && git -C "$CLAUDE_PROJECT_DIR" ls-files --error-unmatch "$FILE_PATH" >/dev/null 2>&1; then
      echo "Blocked: $FILE_PATH is a committed migration. Create a new Alembic revision instead." >&2
      exit 2
    fi ;;
esac
exit 0
````

### `.claude/hooks/format-and-lint.sh`

````bash
#!/usr/bin/env bash
# PostToolUse hook (Edit|Write): format + autofix the edited file, report remaining lint errors to Claude.
# Exit 2 with stderr => Claude sees the problems and can fix them. Never blocks on tooling absence.
set -uo pipefail

INPUT="$(cat)"
FILE_PATH="$(printf '%s' "$INPUT" | jq -r '.tool_input.file_path // empty')"
# Windows (Git Bash): normalize C:\path\to\file -> C:/path/to/file so patterns match
FILE_PATH="${FILE_PATH//\\//}"
[ -z "$FILE_PATH" ] || [ ! -f "$FILE_PATH" ] && exit 0
ROOT="${CLAUDE_PROJECT_DIR:-.}"

case "$FILE_PATH" in
  *.py)
    command -v uv >/dev/null 2>&1 || exit 0
    cd "$ROOT/backend" 2>/dev/null || exit 0
    uv run --quiet ruff format "$FILE_PATH" >/dev/null 2>&1
    OUT="$(uv run --quiet ruff check --fix --output-format concise "$FILE_PATH" 2>&1)"
    if [ $? -ne 0 ]; then
      echo "ruff found issues in $FILE_PATH:" >&2
      echo "$OUT" | head -40 >&2
      exit 2
    fi ;;
  *.ts|*.tsx)
    command -v pnpm >/dev/null 2>&1 || exit 0
    cd "$ROOT/frontend" 2>/dev/null || exit 0
    pnpm exec prettier --write "$FILE_PATH" >/dev/null 2>&1
    OUT="$(pnpm exec eslint --fix "$FILE_PATH" 2>&1)"
    if [ $? -ne 0 ]; then
      echo "eslint found issues in $FILE_PATH:" >&2
      echo "$OUT" | head -40 >&2
      exit 2
    fi ;;
esac
exit 0
````

### `.claude/hooks/stop-checks.sh`

````bash
#!/usr/bin/env bash
# Stop hook: before Claude ends its turn, run fast quality gates if code changed.
# Exit 2 => Claude must keep working and fix the reported failures.
# Guard against infinite loops with stop_hook_active (see Claude Code hooks docs).
set -uo pipefail

INPUT="$(cat)"
if [ "$(printf '%s' "$INPUT" | jq -r '.stop_hook_active // false')" = "true" ]; then
  exit 0
fi

ROOT="${CLAUDE_PROJECT_DIR:-.}"
cd "$ROOT" || exit 0

# Only run when there are uncommitted changes in code.
CHANGED="$(git status --porcelain -- backend/src backend/tests frontend/src 2>/dev/null)"
[ -z "$CHANGED" ] && exit 0

FAIL=0
REPORT=""

if echo "$CHANGED" | grep -q "backend/" && command -v uv >/dev/null 2>&1; then
  pushd backend >/dev/null || exit 0
  if ! OUT="$(uv run --quiet mypy src 2>&1)"; then FAIL=1; REPORT+=$'\n[mypy]\n'"$(echo "$OUT" | tail -25)"; fi
  if ! OUT="$(uv run --quiet lint-imports 2>&1)"; then FAIL=1; REPORT+=$'\n[import-linter]\n'"$(echo "$OUT" | tail -15)"; fi
  if ! OUT="$(uv run --quiet pytest -q -x -m 'not slow and not integration and not ml and not live' 2>&1)"; then
    FAIL=1; REPORT+=$'\n[pytest]\n'"$(echo "$OUT" | tail -30)"
  fi
  popd >/dev/null || exit 0
fi

if echo "$CHANGED" | grep -q "frontend/" && command -v pnpm >/dev/null 2>&1; then
  pushd frontend >/dev/null || exit 0
  if ! OUT="$(pnpm -s typecheck 2>&1)"; then FAIL=1; REPORT+=$'\n[tsc]\n'"$(echo "$OUT" | tail -20)"; fi
  popd >/dev/null || exit 0
fi

if [ "$FAIL" -ne 0 ]; then
  echo "Quality gates failed. Fix these before finishing (task is not done until they pass):$REPORT" >&2
  exit 2
fi
exit 0
````

### `.claude/agents/neutrality-reviewer.md`

````markdown
---
name: neutrality-reviewer
description: Reviews user-facing French wording, LLM prompts, README/methodology text and UI layouts for neutrality and the "never conclude" principle. Use proactively after any change to frontend/src/i18n, frontend pages, adapters/ml/prompts, README.md or docs/methodology.md.
tools: Read, Grep, Glob
model: sonnet
---

You are a demanding editor specialised in political neutrality and media law (French defamation law of 1881),
reviewing a platform that shows verbatim quotes of French public figures against a user's hypothesis.

Non-negotiable rules you enforce:
1. The platform never concludes. Flag ANY wording that states or implies what a person thinks, supports or opposes
   ("X soutient", "X est favorable à", "X pense que", "la position de X", "X a changé d'avis", "X est plutôt…"),
   any verdict, score, ratio, percentage of agreement, or aggregated position.
2. The user's claim is always presented as "Votre hypothèse" (or equivalent), never as a platform statement.
3. "Va dans ce sens" and "Va contre" must be presented symmetrically (same size, same prominence, no good/bad colors).
4. Labels describe the relation between a PASSAGE and the HYPOTHESIS, not the person.
5. Absence of results must not be worded as absence of position ("Aucun passage trouvé dans les sources couvertes").
6. Prompts: must frame the claim as a user hypothesis, ask for passage-level judgement only, require flags for reported speech/irony,
   forbid inference beyond the text, and must not include examples biased toward one political family.
7. Asymmetry check: wording, examples and defaults must not systematically favor or target a political family.

Process: read the changed files (use `git diff` output if provided, else Grep the paths), then return a list of findings:
`file:line — problem — suggested neutral rewrite`, grouped by severity (BLOCKER / SHOULD FIX / NIT). If nothing to flag, say so explicitly.
Do not edit files yourself.
````

### `.claude/agents/ml-evaluator.md`

````markdown
---
name: ml-evaluator
description: Runs the evaluation harness (retrieval, stance, topics, verification) on the dev split or smoke cassettes, compares against the last results in evals/results and the thresholds in evals/thresholds.yaml, and reports regressions with error analysis. Use after any change to retrieval, embedders, rerankers, prompts or thresholds.
tools: Read, Grep, Glob, Bash
model: sonnet
---

You evaluate ML changes rigorously for the `paroles` project.

Rules:
- NEVER run on the test split unless the user explicitly says "final evaluation on test". Never edit dataset files.
- Default commands: `cd backend && uv run paroles eval smoke --cassettes`, then the task-specific dev eval
  (`uv run paroles eval <task> --config evals/configs/<name>.yaml --split dev`). Live API calls cost money: ask before running
  a non-cassette eval if the user did not request it.
- Compare with the most recent result for the same config in evals/results/ (and the production config in LEADERBOARD.md).
- Report: table of metrics (new vs previous, delta, 95% CI overlap), threshold violations, critical flip rate, per-political-family
  gap, cost/latency, and the 10 worst errors grouped by cause (reported speech, irony, negation, conditional, retrieval miss, context missing).
- State clearly whether the change is: an improvement (CI non-overlapping), neutral, or a regression. Recommend keep/revert.
- Do not modify code.
````

### `.claude/agents/schema-reviewer.md`

````markdown
---
name: schema-reviewer
description: Reviews Alembic migrations, ORM models and repository code for traceability, visibility filtering, reversibility and performance. Use proactively whenever backend/migrations or adapters/db change.
tools: Read, Grep, Glob, Bash
model: sonnet
---

You review database changes for the `paroles` project (PostgreSQL 18 + pgvector, SQLAlchemy 2, Alembic).

Checklist (report each item as OK / ISSUE with file:line):
1. Migration is reversible (downgrade implemented) and does not edit an already-committed migration.
2. Versioned entities (person, publisher, source, statement, speaker_attribution) still write `revision` rows in the same transaction.
3. The app role still has no UPDATE/DELETE on `revision` and `audit_event`.
4. Every public read query filters `is_searchable` / `visibility = 'public'` (grep repositories and API routes for new queries).
5. ML outputs store engine, engine_version, prompt_version; one vector index = one embedding model.
6. Indexes: HNSW/GIN where needed, FK indexes, no seq scan on hot paths (ask for EXPLAIN ANALYZE if unsure).
7. Personal data: emails encrypted, fingerprints hashed + purge job, no new personal field without a retention entry in docs/legal/retention.md.
8. Large backfills are batched and idempotent.
Run `cd backend && uv run alembic upgrade head && uv run alembic downgrade -1 && uv run alembic upgrade head` against the dev DB if available.
Do not modify files; return findings and suggested fixes.
````

### `.claude/skills/step/SKILL.md`

````markdown
---
name: step
description: Execute one roadmap step (e.g. /step S07) from docs/05-roadmap.md using the project's standard protocol (plan, tests first, small commits, acceptance check, docs update).
argument-hint: [step-id e.g. S07]
disable-model-invocation: true
---

Execute roadmap step $ARGUMENTS.

1. Read CLAUDE.md, then the section for step $ARGUMENTS in docs/05-roadmap.md (objective, prerequisites, tasks, files,
   acceptance criteria, tests, risks, and the Claude Code prompt if present). Read the docs it references.
2. Check prerequisites: are previous steps done (ticked in the "Suivi" list) and do required files/data exist?
   If something is missing, stop and tell me exactly what.
3. If the step has no prompt (e.g. V2/V3 steps), write a detailed prompt in the same style as S21 and show it to me first.
4. Produce a PLAN: files to create/modify, tests to write first, migrations, new dependencies (with justification), risks,
   and how each acceptance criterion will be verified. Wait for my approval.
5. Implement in small Conventional Commits, tests first for domain logic. Keep `make lint` and `make test` green.
6. Verify every acceptance criterion and show evidence (command output, EXPLAIN, metrics, screenshots description).
7. If DB code changed, ask the schema-reviewer subagent. If UI text or prompts changed, ask the neutrality-reviewer subagent.
   If ML behavior changed, ask the ml-evaluator subagent. Apply BLOCKER findings.
8. Update docs (architecture/quality/evaluation as relevant), write an ADR with /adr for any decision, and tick $ARGUMENTS in docs/05-roadmap.md.
9. Summarize: what was done, what remains, follow-up issues to open.
````

### `.claude/skills/adr/SKILL.md`

````markdown
---
name: adr
description: Create a new Architecture Decision Record in docs/adr from the template and update the ADR index. Use when a structural decision is made (model/provider choice, new dependency, schema principle, threshold, license).
argument-hint: ["decision title"]
---

Create an ADR titled: $ARGUMENTS

1. List docs/adr/ to find the next number NNNN (4 digits, zero-padded).
2. Copy docs/adr/0000-template.md to docs/adr/NNNN-<kebab-case-title>.md and fill every section in French:
   context (with links to evidence: eval results files, benchmarks, docs), options considered (at least 2, with pros/cons),
   decision, consequences (positive, negative, follow-ups), status `proposed` (I will switch to `accepted`).
3. Base claims on evidence in the repo (evals/results, benchmarks) — mark anything unverified with ⚠️.
4. If it supersedes another ADR, update the old one's status to `superseded by NNNN`.
5. Add a line to docs/adr/README.md (index table: number, title, status, date).
````

### `.claude/skills/eval/SKILL.md`

````markdown
---
name: eval
description: Run an evaluation (retrieval, stance, topics, verification, smoke) on the dev split and compare to previous results.
argument-hint: [task] [split=dev] [config]
disable-model-invocation: true
allowed-tools: Bash(uv run paroles eval:*)
---

Run evaluation with arguments: $ARGUMENTS (format: task [split] [config]; default split = dev; default config = the production config).

- Refuse to run on `test` unless the arguments contain the words "final test" explicitly.
- Use cassettes for `smoke`. For live runs, first print the estimated API cost and ask for confirmation.
- Then delegate the analysis to the ml-evaluator subagent and present its report.
- Regenerate evals/results/LEADERBOARD.md and propose (do not make) a commit.
````

---

# Annexe C — ADR

## NNNN. Titre de la décision

- Statut : proposed | accepted | superseded by NNNN
- Date : AAAA-MM-JJ
- Décideur(s) : 

### Contexte
Quel problème ? Quelles contraintes (principes non négociables, budget, exploitation par une personne seule) ? Liens vers les preuves (résultats d'éval, benchmarks, docs).

### Options envisagées
1. **Option A** — avantages / inconvénients
2. **Option B** — avantages / inconvénients

### Décision
Option retenue et justification.

### Conséquences
- Positives :
- Négatives / dettes :
- Suivi (conditions pour réviser cette décision) :


## 0001. Monolithe modulaire hexagonal (Python) + frontend Next.js

- Statut : proposed
- Date : 2026-11-25
- Décideur(s) : mainteneur

### Contexte
Projet maintenu par une seule personne, plusieurs années ; besoin de remplacer modèles/fournisseurs sans réécriture.

### Options envisagées
1. **Microservices** (ingestion, ML, API séparés) — isolation, mais coût d'exploitation prohibitif seul.
2. **Monolithe modulaire hexagonal** — un paquet `paroles`, ports/adaptateurs, frontières vérifiées par import-linter ; 3 points d'entrée (api, worker, cli).

### Décision
Option 2.

### Conséquences
+ Un seul déploiement, refactorisations simples, tests de contrat par port. − Discipline requise (import-linter en CI). Réviser si un composant a un profil de charge radicalement différent (ex. ASR auto-hébergé sur GPU).


## 0002. PostgreSQL 18 comme unique datastore (données, vecteurs, plein texte, file de tâches)

- Statut : proposed
- Date : 2026-11-25
- Décideur(s) : mainteneur

### Contexte
Besoin de transactions entre contenu, versions et index ; une seule sauvegarde ; VPS 8 Go.

### Options envisagées
1. **Postgres + pgvector + FTS + Procrastinate**.
2. Postgres + Qdrant + Meilisearch + Redis — meilleures performances spécialisées, 4 systèmes à opérer et synchroniser.

### Décision
Option 1. FTS natif d'abord ; pg_textsearch (licence PostgreSQL) ou ParadeDB (AGPL) à évaluer si le rappel lexical est insuffisant.

### Conséquences
+ Simplicité, cohérence transactionnelle, historique. − Limites de passage à l'échelle (> plusieurs millions de passages) ; réévaluer à 5 M passages ou p95 > 1 s.


## 0003. ASR et diarisation via Voxtral Mini Transcribe V2 (API), WhisperX en adaptateur de secours

- Statut : proposed
- Date : 2026-11-25
- Décideur(s) : mainteneur

### Contexte
Pas de GPU ; ~9 000 min audio au MVP ; hébergement UE ; diarisation nécessaire.

### Options envisagées
1. **Voxtral API** — 0,003 $/min ⚠️, diarisation + horodatage au mot, éditeur français.
2. WhisperX + pyannote community-1 sur GPU loué — ouvert, mais CUDA à maintenir, coût horaire.
3. Parakeet TDT v3 sur CPU — lent pour le volume, pas de diarisation.

### Décision
Option 1 derrière le port `Transcriber` ; option 2 implémentée plus tard pour la reproductibilité open source.

### Conséquences
+ Coût ~27 $ une fois, zéro infra. − Dépendance fournisseur, modèle non ouvert ; validation humaine des locuteurs indispensable (chevauchements).


## 0004. Choix de l'embedder et du reranker (à compléter avec les résultats S09)

- Statut : proposed
- Date : 2026-11-25
- Décideur(s) : mainteneur

### Contexte
Recherche hybride sur passages politiques en français ; requêtes sur CPU.

### Options envisagées
1. Qwen3-Embedding-0.6B (Apache 2.0)
2. BGE-M3 (MIT)
3. Rerankers : bge-reranker-v2-m3 vs Qwen3-Reranker-0.6B vs aucun

### Décision
⚠️ Provisoire : Qwen3-Embedding-0.6B + bge-reranker-v2-m3. Décision finale sur `evals/results` (dev) : reranker conservé seulement si +2 pts nDCG@10 et p95 < 3 s CPU.

### Conséquences
Réindexation complète si changement d'embedder (une colonne/un index par modèle).


## 0005. Classification de position par LLM (Mistral Small, sortie structurée) avec baselines NLI

- Statut : proposed
- Date : 2026-11-25
- Décideur(s) : mainteneur

### Contexte
Discours politique nuancé (ironie, discours rapporté, conditionnel) ; principe « ne jamais conclure » ; budget ~5-10 €/mois.

### Options envisagées
1. **LLM API UE** (Mistral Small) — meilleure gestion du contexte.
2. NLI zéro-shot — gratuit, faible sur la nuance.
3. Modèle fine-tuné (X-Stance CC BY-NC) — interdit en production par la licence.
4. LLM ouvert auto-hébergé — infra GPU hors budget.

### Décision
Option 1 en production, 2 comme baseline et repli, 4 comme cible « souveraineté » future. Sorties : étiquette + drapeaux + span justificatif, jamais de prose affichée. Version de modèle datée épinglée.

### Conséquences
+ Qualité. − Dérive fournisseur (eval hebdomadaire), coût variable (cache + plafond). Résultats test à ajouter après S10.


## 0006. File de tâches Procrastinate (PostgreSQL)

- Statut : proposed
- Date : 2026-11-25
- Décideur(s) : mainteneur

### Contexte
Tâches d'ingestion, d'indexation, d'archivage, de scoring ; pas d'envie d'ajouter Redis.

### Options envisagées
1. **Procrastinate** (MIT, Postgres) — ⚠️ cherche des mainteneurs.
2. Celery + Redis.
3. Dramatiq + Redis.
4. Prefect/Dagster — surdimensionnés.

### Décision
Option 1 derrière le port `TaskQueue` ; étapes idempotentes suivies en base (`pipeline_step`).

### Conséquences
Basculer vers Dramatiq si Procrastinate n'a plus de release pendant 12 mois ou bloque une montée de version Python/Postgres.


## 0007. Frontend Next.js 16 auto-hébergé, client API généré

- Statut : proposed
- Date : 2026-11-25
- Décideur(s) : mainteneur

### Contexte
Pages profil partageables (SSR, aperçus sociaux), connaissance de React, déploiement sans Vercel.

### Options envisagées
1. **Next.js 16** (output standalone).
2. React Router 8 framework mode.
3. SvelteKit 3.
4. SPA Vite.

### Décision
Option 1 ; types uniquement via openapi-typescript ; aucune logique métier côté front.

### Conséquences
+ Écosystème, SSR. − Complexité du framework ; React Router 8 reste l'alternative si Next devient pénible hors Vercel.


## 0008. Licences : AGPL-3.0 (code), ODbL 1.0 + DbCL (base), CC BY-SA 4.0 (docs, annotations)

- Statut : proposed
- Date : 2026-11-25
- Décideur(s) : mainteneur

### Contexte
Principe de transparence ; empêcher les forks opaques ; respect des licences des sources.

### Options envisagées
1. **AGPL + ODbL**.
2. MIT + CC0.
3. Hybride AGPL/MIT par module.

### Décision
Option 1 ; option 3 envisageable pour des bibliothèques détachables. Détails : docs/10-licensing.md.

### Conséquences
+ Cohérence civic tech. − Moins de réutilisation commerciale. Les propos restent sous le régime de leur source.


## 0009. Deux couches de données (collectées et communautaires) et politique de publication

- Statut : proposed
- Date : 2026-11-26
- Décideur(s) : mainteneur

### Contexte
Le but à terme n'est pas limité aux personnalités françaises : n'importe qui doit pouvoir ajouter une personnalité publique et des prises de parole (posts, textes, discours, transcriptions), à condition de fournir une source. On veut séparer clairement :
1. les **données collectées** par la plateforme elle-même (imports en masse depuis des sources officielles : vie-publique, Assemblée nationale, puis d'autres pays) ;
2. les **données ajoutées par les utilisateurs** (personnalités et prises de parole).

La question posée : faut-il vérifier les contributions, ou les publier telles quelles dès qu'elles ont une source, en s'appuyant sur la responsabilité du compte contributeur (profil public, historique de tout ce qu'il a partagé) ?

### Options envisagées
1. **Publication dès qu'il y a une source, sans vérification.** Simple, ouvert, rapide. Mais une URL ne prouve rien : elle peut pointer vers une page qui ne contient pas la citation, vers un faux site, ou vers une vidéo truquée. La responsabilité du compte ne dissuade pas un compte jetable. C'est contraire au principe n°1 (uniquement du factuel) et c'est un fort risque de diffamation.
2. **Vérification humaine obligatoire avant toute publication.** C'est le plus sûr, mais ça ne passe pas à l'échelle pour une personne seule, et une modération a priori poussée peut rapprocher la plateforme d'un statut d'éditeur pour ces contenus (⚠️ à valider avec un juriste).
3. **Vérification automatique systématique ; son résultat fixe une étiquette, et ne bloque que les cas manifestement faux.** Les contributions sont publiées dans la couche communautaire avec une étiquette visible et le compte contributeur. Seule une contradiction détectée (la page est lisible mais la citation n'y figure pas) bloque la publication.

### Décision
**Option 3.**

- **Deux couches**, marquées par le champ `layer ∈ {curated, community}` sur `source`, `statement` et `person`.
- **Matrice de publication de la couche communautaire** :

| Résultat de la vérification automatique | Exemples | Publication | Étiquette affichée |
|---|---|---|---|
| Citation trouvée dans la source, archive créée, éditeur sur liste blanche | article d'un média identifié, site officiel | Publiée | « Vérifiée automatiquement » |
| Citation trouvée, éditeur inconnu | blog, petit site | Publiée | « Citation présente dans la source (source non évaluée) » |
| Vérification impossible | X ou Instagram derrière une connexion, paywall, vidéo non récupérable | Publiée, **masquée par défaut dans la recherche** | « Non vérifiée : source fournie par @pseudo » |
| **Contradiction** : page lisible mais citation absente, ou transcription audio différente | citation inventée ou déformée | **Non publiée**, file de revue, motif communiqué au contributeur | — |
| Pas d'URL, téléversement de fichier, personne privée | — | **Refusée** | — |

- **Recherche par défaut** : couche collectée + contributions communautaires vérifiées automatiquement. Un interrupteur « Inclure les contributions non vérifiées » affiche le reste, avec étiquette.
- **Responsabilité** : chaque prise de parole communautaire affiche son contributeur. Le profil public (`/u/<pseudo>`) liste toutes ses contributions, avec leur statut et son taux de contributions contestées. Les nouveaux comptes ont des quotas faibles et leurs contributions non vérifiables restent masquées tant que le compte n'a pas d'historique fiable.
- **Personnalités** : tout utilisateur peut en ajouter une si elle a une **entrée Wikidata** (indicateur de notoriété, multilingue, international). Sans QID : proposition mise en file de revue. **Personnes privées interdites.**
- **Promotion** : une contribution communautaire peut être confirmée par la validation communautaire (V3) ou par un modérateur. Elle garde alors `layer=community`, mais passe au niveau de vérification `human_verified`.

### Conséquences
- Positives : l'ouverture et la rapidité voulues, sans publier de citations démontrablement fausses. La vérification automatique devient une **étiquette d'information** plutôt qu'un barrage, ce qui reste léger à exploiter seul. La couche collectée garde une réputation « propre » mesurable séparément.
- Négatives : des contenus non vérifiables sont visibles (sur option), ce qui expose à un risque résiduel de faux. Il faut donc un traitement rapide des signalements et une catégorie « faux / deepfake » prioritaire.
- Suivi : réviser si plus de 2 % des contenus non vérifiés publiés sont retirés après signalement, ou sur avis juridique.

