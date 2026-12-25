# 2. Étude des technologies

> Vérifié sur le web le 25/11/2026. Les numéros de version bougent vite : **le `uv.lock` et le `pnpm-lock.yaml` font foi**. La marque ⚠️ signale une information à revérifier au moment de l'implémentation (prix, disponibilité, licence de modèle).
> **Décisions prises après cette étude** (les ADR font foi là où l'étude diverge) : ADR-0010 (résultat avec synthèse et conclusion chiffrée, neutralité reportée, TDD) et ADR-0011 (un seul format d'entrée ; au MVP, une seule source : les comptes rendus de l'Assemblée nationale ; l'audio, §2.1, et vie-publique sont reportés après le MVP).
> Critères notés de 1 à 5 : **FR** = qualité en français, **€** = coût (5 = le moins cher), **Mat** = maturité et maintenance, **Lic** = licence (5 = permissive), **Ops** = facilité d'exploitation par une personne seule.

---

## 2.1 Transcription (ASR), diarisation et identification du locuteur

> Reporté après le MVP (ADR-0011, étape S05).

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
| NLI zéro-shot (mDeBERTa-v3 XNLI : poids MIT, données d'entraînement CC BY-NC, donc évaluation seulement) | 3 | 5 | Baseline utile ; faible sur l'ironie, le discours rapporté et le conditionnel |
| Fine-tune sur **X-Stance** | 3 | 4 | 67 000 commentaires de candidats suisses sur plus de 150 questions politiques, en allemand, français et italien. Mais le jeu de données est sous CC BY-NC 4.0 (© smartvote.ch) : réservé à la **recherche et l'évaluation**, pas à un modèle déployé |
| **LLM API UE (Mistral Small) en sortie structurée** | 5 | 4 | Gère la nuance et le contexte ; ~0,002 $ par recherche (20 passages × ~800 tokens). Mistral Small 4 est affiché à 0,10 $ par million de tokens en entrée et 0,30 $ en sortie (⚠️ les grilles relevées varient entre 0,10 et 0,15 $ selon les sources) |
| LLM ouvert auto-hébergé (Mistral Small 3.2, Apache 2.0) | 5 | 2 | 24B paramètres : impossible sur le VPS. C'est l'option « souveraineté » pour plus tard |

**Recommandation : LLM via l'API Mistral (Mistral Small) pour la production**, avec une **baseline NLI** et une **baseline LLM ouvert** dans l'évaluation. Ce qui compte pour la portfolio, c'est le harnais d'évaluation et les erreurs analysées, pas le modèle.

Règles de conception (non négociables, reprises dans `CLAUDE.md`) :
- Le prompt traite l'affirmation comme **« l'hypothèse de l'utilisateur »** et classe la relation entre **ce passage** et cette hypothèse, jamais « ce que pense X ».
- Étiquettes : `supports` | `contradicts` | `nuanced` | `off_topic`, plus des drapeaux : `reported_speech` (la personne cite un adversaire), `irony_suspected`, `conditional`, `question`, `negation_scope`.
- Sortie : étiquette, confiance et **span justificatif** (positions de caractères dans le passage). Le classement ne produit pas de justification en prose ; la synthèse d'un résultat est un composant distinct (ADR-0010, S11).
- Température 0, `prompt_version` stockée, cache sur `(passage_id, hypothesis_hash, engine, engine_version, prompt_version)`.
- Plafond de dépense mensuel côté application (`PAROLES_LLM_MONTHLY_BUDGET_EUR`), avec repli « résultats non classés » en cas de dépassement.

**Mise à jour S10 (7 décembre 2026, ADR-0017)** :
- `mistral-small-2506` est retiré : la production épingle **Mistral Small 4** (`mistral-small-2603`, Apache 2.0), raisonnement désactivé (`reasoning_effort: "none"`), température 0, graine fixe, sortie JSON stricte, sur `api.eu.mistral.ai` (inférence garantie dans l'UE, +10 %). Prix catalogue : 0,15 $ et 0,60 $ par million de jetons en entrée et en sortie, soit environ 0,0003 € par passage et 0,006 € par recherche de 20 passages. ⚠️ À confirmer sur la facture.
- Le plafond de qualité de l'évaluation est **Mistral Large 4** (`mistral-large-4-0`, 0,70 $ et 2,10 $), qui raisonne toujours.
- La licence du checkpoint NLI est vérifiée : poids sous MIT, mais tous les modèles NLI multilingues à 3 classes examinés sont entraînés sur XNLI ou ANLI (CC BY-NC). La baseline NLI (`MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7`) sert donc à l'**évaluation seulement**, jamais de repli en production.
- Le span justificatif est demandé comme une citation mot pour mot ; le code la retrouve dans le passage et stocke ses positions dans le texte original.
- Traces : `stance_judgment` (versions), table `llm_usage` (coût de chaque appel) et journaux structlog ; Langfuse est reporté à S16.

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

**Recommandation : Procrastinate derrière un port `TaskQueue`**, avec des **étapes de pipeline idempotentes** dont l'état est suivi en base (`ingestion_run`, `pipeline_step`). Si Procrastinate n'est plus maintenu, on bascule vers Dramatiq + Redis en ne touchant qu'un adaptateur. Les imports en masse restent exécutables en CLI synchrone (`paroles import <fichier> --as bot:an`, ADR-0011).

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
| Erreurs | **GlitchTip** auto-hébergé (compatible avec le SDK Sentry, léger) ou Sentry SaaS (région UE ⚠️). Depuis S16 : `sentry-sdk` en simple client, sans collecte (ADR-0028) | — |
| Traces LLM, coûts, versions de prompts | **Langfuse** : le cloud Langfuse a une région UE en Irlande (AWS eu-west-1), et le même code sous licence MIT peut être auto-hébergé | L'auto-hébergement exige ClickHouse : trop lourd pour un VPS de 8 Go, donc **cloud UE, offre gratuite** au MVP. Depuis S16 : traces envoyées par OTLP/HTTP, sans le SDK et sans texte (ADR-0028) |
| Disponibilité | **Uptime Kuma** (ou un service gratuit externe) | — |
| Métriques | Endpoint `/metrics` (prometheus-client), derrière un jeton (fait, S16) ; branché à un collecteur plus tard | — |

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
| **Collection des discours publics (vie-publique.fr / DILA)** | Données | Licence Ouverte Etalab 2.0 | **Reportée après le MVP (ADR-0011)** : le fichier `vp_discours.json` ne contient que des métadonnées, et le site bloque les clients automatisés ; il faut un accès aux textes accordé par la DILA. Prévue à l'origine comme source principale du MVP. Plus de 100 000 textes émanant des principaux acteurs de la vie politique (Président de la République, Gouvernement, responsables politiques et syndicaux) selon la page data.gouv. La DILA publie un fichier JSON unique (`vp_discours.json`) et des spécifications datées de novembre 2025 ⚠️. **Attention : les entretiens contiennent les questions des journalistes**, qu'il faut segmenter (voir `05-roadmap.md` S31) |
| **Comptes rendus de l'Assemblée nationale** | Données | Licence Ouverte | **Seule source du MVP (ADR-0011)** : archives Syceron de la 17ᵉ législature, puis de la 16ᵉ et de la 15ᵉ (S35, ADR-0040), adaptateur `an-syceron` (S04). L'Assemblée nationale indique que son site d'open data, data.assemblee-nationale.fr, est la source principale, et que les données sur data.gouv.fr en sont un miroir rarement mis à jour. Le XML de la DILA (comptes rendus intégraux) est documenté par un schéma XSD. Les orateurs ont des identifiants `PAxxxx` |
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
