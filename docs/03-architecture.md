# 3. Architecture

## 3.1 Vue d'ensemble

```mermaid
flowchart LR
    subgraph Sources["Sources externes"]
        AN["Assemblée nationale<br/>archive Syceron (MVP)"]
        VP["vie-publique.fr<br/>(après le MVP)"]
        POD["Podcasts RSS / YouTube<br/>(après le MVP)"]
        WD["Wikidata"]
        CONTRIB["Contributeurs (V2)"]
        PAGES["Pages des sources proposées<br/>(lues par le worker, S21)"]
    end

    subgraph Local["Poste du mainteneur"]
        ADAPT["paroles adapt an<br/>→ fichier paroles.statement/1"]
        IMPORT["paroles import<br/>(import en masse, CLI)"]
        FETCH["paroles media fetch<br/>(yt-dlp, IP résidentielle ; après le MVP)"]
    end

    subgraph VPS["VPS UE - Docker Compose"]
        CADDY["Caddy<br/>TLS + reverse proxy"]
        WEB["web<br/>Next.js 16 SSR"]
        API["api<br/>FastAPI"]
        WORKER["worker<br/>paroles contributions work"]
        PG[("PostgreSQL 18<br/>pgvector + FTS<br/>+ file (pipeline_step)")]
        SNAP[("data/snapshots<br/>copies privées des pages lues")]
    end

    subgraph External["Services externes (UE)"]
        MISTRAL["Mistral API<br/>Voxtral ASR + LLM"]
        WAYBACK["Wayback Machine<br/>SPN2"]
        S3[("Stockage objet<br/>sauvegardes chiffrées")]
        LANGFUSE["Langfuse Cloud UE"]
    end

    AN --> ADAPT
    ADAPT --> IMPORT
    IMPORT --> PG
    VP -.-> ADAPT
    WD --> WORKER
    POD -.-> FETCH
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
    WORKER -->|lit| PAGES
    WORKER -.-> WAYBACK
    WORKER --> SNAP
    API -. traces .-> LANGFUSE
    WORKER -. traces .-> LANGFUSE
```

Trois processus applicatifs (`web`, `api`, `worker`) et une seule base. Depuis S21, le worker vérifie les contributions qui attendent (`paroles contributions work`, §3.3.10, ADR-0034) : sa file est la table `pipeline_step`, sans autre outil (Procrastinate, ADR-0006, n'est pas installé) ; il garde une copie privée des pages qu'il lit dans un dossier jamais servi (`data/snapshots`). Il tourne en local (`make worker`, ou le service `worker` de `make up-full`) ; le serveur n'en a pas encore (`docker-compose.prod.yml`, S17b). Les tâches du jour (purge, accusés de réception, sauvegarde chiffrée vers le stockage objet, alerte de budget) sont lancées par un minuteur systemd du serveur (`deploy/daily.sh`, ADR-0029 ; déploiement : `docs/ops/deploy.md`). `api` et `worker` partagent **le même paquet Python** (`paroles`) : seul le point d'entrée change. Au MVP, la seule source de prises de parole est l'Assemblée nationale (ADR-0011) : le mainteneur convertit l'archive en entrées au format `paroles.statement/1` puis les importe, en ligne de commande. Les liens en pointillés sont les sources reportées après le MVP.

## 3.2 Composants et responsabilités (architecture hexagonale)

```
paroles/
├── domain/        # Entités, objets valeur, règles métier pures, énumérations. AUCUN import d'infra.
├── ports/         # Protocoles (typing.Protocol) : Transcriber, Embedder, Reranker, StanceClassifier,
│                  # TopicAssigner, LexicalIndex, VectorIndex, Archiver, PageFetcher et SnapshotStore (S21), TaskQueue,
│                  # Clock, Repositories (dont la file des contrôles et les verrous consultatifs, S21), Mailer,
│                  # PiiCipher (S15), LlmTracer (S16)…
├── application/   # Cas d'usage (services) : SearchClaim, IngestSource, SubmitContribution, VerifyContributions (S21),
│                  # SendReport, RequestReply, ModerateStatement, RejectReport, HandleReply, AcknowledgePending (S15),
│                  # AlertOnBudget, RotatePiiKey (S16)…
│                  # Orchestration du domaine via les ports. Pas de SQL, pas de HTTP.
├── adapters/      # Implémentations concrètes des ports
│   ├── db/        #   SQLAlchemy (modèles ORM, dépôts), requêtes de recherche hybride
│   ├── ml/        #   voxtral.py, whisperx.py (après le MVP), qwen3_embedder.py, bge_reranker.py, mistral_stance.py, nli_stance.py,
│   │              #   majority_stance.py, cassettes.py (rejeu des appels d'API en CI), prompts/*.md versionnés
│   ├── sources/   #   an_syceron.py (adaptateur AN), jsonl_reader.py (lecture du format d'entrée), wikidata.py,
│   │              #   registry_files.py (lecture de data/registry) ; après le MVP : vie_publique.py, rss_podcast.py
│   ├── mail/      #   console.py (développement : rien ne part), smtp.py (smtplib), build.py (choix par configuration) (S15)
│   ├── web/       #   extraction.py (l'article d'une page, dans un processus sans réseau), fetch.py (GuardedFetcher :
│   │              #   une page téléchargée vers des adresses publiques seulement, robots.txt respecté, un seul site,
│   │              #   limites de taille et de durée ; jamais une adresse X) (S21, ADR-0034)
│   ├── crypto.py  #   FernetCipher : adresses e-mail chiffrées au repos, clé PAROLES_PII_KEY (S15) ; anciennes clés encore lues (S16)
│   ├── observability/ # errors.py (erreurs vers GlitchTip, sans rien de la requête), langfuse.py (traces des appels au
│   │              #   modèle par OTLP, sans texte), metrics.py (compteurs Prometheus) (S16, ADR-0028)
│   ├── snapshot_files.py # FileSnapshotStore : copies privées des pages lues, dans un dossier (S21, ADR-0034 point 9)
│   ├── archive/   #   wayback.py (reporté de S21 à S17b, ADR-0034 point 18 ; pas encore créé)
│   └── queue/     #   procrastinate_queue.py (pas prévu : depuis S21, la file des contrôles est `pipeline_step`, ADR-0034 ;
│                  #   Procrastinate reste possible plus tard, ADR-0006 ; pas encore créé)
├── pipelines/     # Étapes idempotentes : fetch → parse → segment → attribute → embed → index → classify_topics (pas encore créé)
├── api/           # FastAPI : routeurs, schémas Pydantic (DTO), dépendances (`deps.py`, et `app.py` qui crée le
│                  # moteur de base : seuls endroits où l'API branche des adaptateurs), erreurs
│                  # `application/problem+json` (RFC 9457, modèle `Problem`), journal des requêtes,
│                  # contrat OpenAPI (`openapi.py`, export par `contract.py`, `make gen-api`), en-têtes de sécurité,
│                  # limite du corps et places des flux ouverts (`security.py`), `GET /metrics` (`metrics.py`) (S16)
├── worker/        # Point d'entrée d'une file de tâches générale (pas encore créé) ; depuis S21, le worker des
│                  # contributions est la commande `paroles contributions work` (`cli/contributions.py`)
├── community/     # (V3) bridging.py, reputation.py (pas encore créé)
├── cli/           # Typer : `paroles registry …`, `paroles adapt …`, `paroles import` / `export`, `paroles data schema`,
│                  # `paroles admin …`, `paroles moderation …` (S15), `paroles ops …` (purge, coûts, alerte de budget, clé des adresses), `paroles eval …`, `paroles index …`,
│                  # `paroles contributions work` (le worker, S21) ; plus tard `paroles media fetch …` (après le MVP)
├── settings.py    # pydantic-settings : toute la configuration, variables préfixées `PAROLES_` (+ fichier `.env`)
└── logging.py     # structlog en JSON, masquage des champs contenant key/token/password/secret
```

Les paquets marqués « pas encore créé » ont été retirés à l'étape R01 (ils ne contenaient qu'un `__init__.py`) : l'étape qui en a besoin le crée et l'ajoute au contrat de couches d'`import-linter` (`backend/pyproject.toml`).

**Règles de dépendance** (vérifiées par `import-linter` en CI) :
- `domain` n'importe rien du projet.
- `ports` → `domain` seulement.
- `application` → `domain`, `ports`.
- `adapters`, `pipelines` → `domain`, `ports`, `application`.
- `api`, `worker`, `cli` → tout le reste, mais `api` n'importe **jamais** un adaptateur ML directement : il passe par l'injection de dépendances (`api/deps.py`).
- `domain`, `ports` et `application` n'importent ni `settings` ni `logging` : la configuration leur est passée par injection.
- `adapters.sources` n'importe ni `adapters.db`, ni `application`, ni `sqlalchemy`, ni `psycopg` : un adaptateur de source
  produit des entrées et n'écrit jamais en base (S37b, ADR-0038).

Conséquence : changer de transcripteur, d'embedder ou de LLM se fait par un adaptateur, sans toucher au métier. L'embedder et le reranker se choisissent par configuration (`PAROLES_EMBEDDER`, `PAROLES_RERANKER`), comme, depuis S32 (ADR-0030), le moteur de position (`PAROLES_STANCE_ENGINE` : `nli` par défaut, `mistral`, `none`) et celui de la synthèse (`PAROLES_SUMMARY_ENGINE` : `none` par défaut, `mistral`) : `paroles/asgi.py` construit ce que les réglages nomment, et une clé Mistral seule n'allume rien (le modèle Mistral se règle par `PAROLES_STANCE_MODEL`).

| Composant | Responsabilité | Ne fait pas |
|---|---|---|
| `web` (Next.js) | Rendu, accessibilité, SEO des profils, interface de recherche et de contribution | Aucun accès à la base, aucune logique métier |
| `api` (FastAPI) | Lecture, recherche hybride, orchestration de la classification de position à la volée (avec cache), réception des signalements, contributions et droits de réponse | Pas d'ingestion lourde ni d'ASR |
| `worker` | Depuis S21 : vérifications automatiques des contributions (lecture de la source, décision, copie privée de la page). Plus tard : ingestion, segmentation, embeddings, thèmes, archivage Wayback, scoring communautaire (nocturne) | Pas de rendu, aucune route HTTP |
| PostgreSQL | Source de vérité unique : données, versions, index plein texte et vectoriel, file de tâches | — |
| CLI | Opérations du mainteneur : imports, récupération locale des médias, évaluation, administration, modération (file des signalements et des droits de réponse, décisions motivées ; S15) | — |

## 3.3 Flux de données

### 3.3.1 Ingestion (format d'entrée unique, ADR-0011)

Toute prise de parole entre sous forme d'**entrée au format `paroles.statement/1`** (`docs/11-format-entree.md`).
Une source est un **adaptateur** qui lit l'original et écrit des entrées ; il n'écrit jamais en base.

```mermaid
sequenceDiagram
    participant AD as Adaptateur (paroles adapt an …)
    participant F as Fichier JSON Lines
    participant CLI as paroles import
    participant Q as File (Procrastinate)
    participant W as Worker
    participant DB as PostgreSQL
    AD->>F: entrées paroles.statement/1 (personne par QID, provenance)
    CLI->>CLI: valide tout le fichier (tout ou rien)
    CLI->>DB: Contribution(bot) par entrée → vérifications → Source + Statement (+ révision)
    CLI->>Q: defer segment(statement_ids)
    Q->>W: segment → Passages (+ ordinal, prev/next)
    W->>Q: defer embed(passage_ids) / defer assign_topics(passage_ids)
```

Points clés :
- **Idempotence** : une source est reconnue par `(source_kind, external_id)` (ou son URL), une prise de parole par son identifiant d'origine (ou l'empreinte de son texte) ; on relance sans doublon, et une entrée modifiée à la source crée une nouvelle `revision` (`docs/11-format-entree.md` §11.5). Un import ne lève jamais une décision de modération (S15) : une prise de parole masquée (`hidden_moderated`) reçoit sa correction et reste masquée ; une prise de parole retirée pour raison légale (`removed_legal`) n'est pas touchée et l'entrée est comptée `withheld`. Un import ne révise jamais non plus une prise de parole écrite par une contribution (couche `community`, S21) : rien n'est écrit, ni elle ni sa source, et l'entrée est comptée `withheld`. L'écriture elle-même (éditeur, source, prise de parole, passages) est celle de l'`EntryWriter` (`application/entry_writer.py`), partagé avec la vérification des contributions (§3.3.9).
- **Tours de parole** : une source à plusieurs intervenants (entretien, débat) mélange les mots de la personne et ceux des autres. C'est l'**adaptateur** qui sépare les tours (`Turn(speaker_raw, text)`) : seuls les tours de la personne deviennent des entrées ; les autres (questions, interruptions, présidence de séance) ne sont jamais des prises de parole.

### 3.3.2 Transcription (audio, après le MVP)

> Reporté par l'ADR-0011 (étape S05). Les prises de parole validées entreront, elles aussi, par le format `paroles.statement/1`.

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

- Unité de recherche = **`Passage`** : des phrases consécutives d'une même prise de parole, de 60 à 180 mots, jamais plus de 250, **sans chevauchement de texte**. Le contexte se reconstitue avec `prev_passage_id` et `next_passage_id`, et non par duplication.
- **Phrases** : règles maison de la bibliothèque standard (`domain/sentences.py`, ADR-0012). Elles sont choisies contre spaCy et pysbd sur les 50 cas de `backend/tests/fixtures/sentences/sentences_fr.txt` et sur le jeu de départ (`scripts/compare_sentence_splitters.py`). Une fin de ligne termine toujours la phrase. Sinon, `.`, `!`, `?` ou `…` terminent la phrase si le mot suivant commence par une majuscule ou un chiffre. Exceptions : les abréviations (`M.`, `MM.`, `p.`…), les initiales (une majuscule isolée) et une phrase entre parenthèses, qui reste avec la précédente. `art.` et `vol.`, aussi des mots courants, ne retiennent le point que devant un nombre, une référence de code ou un chiffre romain (« art. 40 », « art. L. 218-2 », « vol. II ») ; une abréviation en capitales est un sigle (« le groupe DR. »), sauf `MM.`.
- **Passages** (`domain/segmentation.py`) : une phrase s'ajoute au passage tant qu'il reste sous 180 mots. Un passage de moins de 60 mots prend quand même la phrase suivante, dans la limite de 250 mots. Le dernier passage, s'il a moins de 60 mots, rejoint le précédent quand les deux restent sous 250 mots. Une phrase de plus de 180 mots est d'abord coupée près d'un partage égal : à une marque de proposition (`;`, `:`, sinon `,` ou un tiret) dans les 40 mots qui précèdent, sinon entre deux mots. Un passage est une **tranche exacte** du texte (`char_start`, `char_end`) : leur concaténation redonne le texte, aux espaces près entre deux passages. Une prise de parole de moins de 60 mots donne un seul passage, plus court.
- **Versions** : `SEGMENTER_VERSION` (aujourd'hui `"1"`) est enregistré sur chaque passage (`passage.segmenter_version`) et monte à chaque changement de règles qui modifie des coupures.
- **Quand** : l'import (`paroles import`) découpe chaque prise de parole qu'il crée ou révise. `paroles segment` découpe ensuite celles qui n'ont pas de passages de la version courante : prises de parole importées avant S06, ou passages coupés par des règles plus anciennes. La commande s'exécute à la main, par lots ; relancée, elle reprend où elle en était. Il n'y a pas de file de tâches. Remplacer les passages d'une prise de parole se fait dans une seule transaction. Si la coupe est identique, rien ne change ; si seules les règles ont changé (même coupe, autre version), les passages gardent leurs identifiants et ce qui s'y rattache, et seule leur version change. Sinon, chaque passage dont le texte se retrouve dans la nouvelle coupe (appariement dans l'ordre, `carry_ids`) garde son identifiant et son vecteur ; sa position, ses bornes et ses liens `prev`/`next` sont mis à jour. Les autres sont supprimés et les nouveaux insérés. Corriger un mot dans une prise de parole de cinq passages garde donc quatre identifiants, et les jugements *gold* du jeu d'évaluation qui s'y rattachent (R13). Les étiquettes de position (`stance_judgment`) de toute la prise de parole sont en revanche effacées : elles avaient été produites avec des voisins qui ont pu changer (migration 0017 : droit `DELETE` sur cette table). `paroles segment` lit chaque prise de parole sous verrou (`StatementRepository.lock`, `SELECT … FOR UPDATE`) avant de la découper : il attend qu'une importation qui la révise ait fini, puis découpe la version révisée, y compris quand la révision ajoute du texte ou ne change que l'horodatage. En écrivant les passages, le dépôt verrouille aussi la prise de parole et refuse ceux qui ne sont pas des tranches de son texte actuel (`ConflictError`).
- Le **contexte affiché** (`GET /v1/statements/{id}`) comprend 2 passages avant et 2 après, pris dans les prises de parole voisines de la même source. Pour l'Assemblée nationale, ce sont les passages enregistrés les plus proches dans la séance, à n'importe quelle distance, pas forcément l'intervention voisine (la table `context_turn` n'est jamais écrite ; ADR-0021 dit ce qu'il faudrait pour la remplir). Seules comptent les prises de parole recherchables (`is_searchable`) de personnes actives, dans l'ordre de l'enregistrement : `start_ms`, puis l'identifiant. Une prise de parole sans `start_ms` (25 dans le jeu de départ, adaptateurs v4 et v5) n'a pas de contexte. Les orateurs absents du registre ne sont pas importés : ils n'apparaissent pas dans le contexte. Pour un entretien (après le MVP), le contexte sera le dernier tour de l'interlocuteur (la question posée).
- Le **contexte du classement** (R11, ADR-0021) est plus strict : ce que le classifieur et l'annotateur lisent autour d'un passage, un passage de chaque côté (`application/passage_context.py`, le même code pour les deux). Dans la prise de parole, ses passages voisins. Au bord, le passage de la prise de parole qui la **touche** dans la source : même source, fin de l'une égale au début de l'autre (`PassageRepository.adjacent_to`). L'adaptateur fixe la fin d'une intervention au début du paragraphe qui la termine : si c'est la présidence ou un orateur non enregistré, rien ne touche et il n'y a pas de contexte. Ce passage doit être cherchable et d'une personne active ; sinon, aucun contexte, on ne cherche pas plus loin. Deux prises de parole à la même place, ou pas de `start_ms` : aucun contexte. En pratique, la présidence parle entre deux orateurs : seules 251 interventions sur 83 288 de la 17ᵉ législature touchent la précédente. La règle a une version (`CONTEXT_RULE`, `domain/stance.py`) qui entre dans `prompt_version`.
- Chaque passage garde ses **positions de caractères** dans la prise de parole. Pour l'Assemblée nationale, il reprend le `start_ms` et le `end_ms` de sa prise de parole (horodatage de la vidéo de la séance). La correspondance au mot près entre caractères et millisecondes attend l'audio (S05, après le MVP). L'horodatage du lien source se calcule de là (`?t=1234`).

### 3.3.4 Indexation

- `passage.tsv` : colonne générée, `to_tsvector('paroles_fr', text)` pour le français (la configuration `paroles_fr` applique `unaccent` puis la racinisation française : « elysee » trouve « Élysée »), avec un index GIN.
- `passage.embedding` : `halfvec(1024)`, index HNSW (`m=16`, `ef_construction=64`, `halfvec_cosine_ops`), cosinus. Seuls les passages **publics** reçoivent un vecteur : le texte masqué ne sort jamais de la base pour être vectorisé. Un passage masqué après coup garde son vecteur, mais toute recherche filtre `visibility = 'public'`.
- **Un index, un modèle** (migration 0012, ADR-0013) : `passage.embedding_model` (`<dépôt>@<commit>`, par exemple `Qwen/Qwen3-Embedding-0.6B@97b0c61…`) référence la ligne unique de `embedding_index`. PostgreSQL refuse donc un vecteur d'un autre modèle, et refuse de changer le modèle tant qu'un vecteur l'utilise : **jamais** de mélange de modèles. Changer de modèle : `paroles index embed --replace` efface tous les vecteurs, change le modèle, écrit l'événement d'audit `vector_index.model_replaced`, puis vectorise tout. Pendant la reconstruction, la recherche vectorielle ne trouve que les passages déjà refaits. L'effacement réécrit chaque ligne de `passage` dans une seule transaction, qui verrouille ces lignes jusqu'à la fin : lancer `--replace` quand aucun import ni `paroles segment` ne tourne, puis `VACUUM ANALYZE passage`. Le modèle est choisi sous verrou (`VectorIndex.claim_model`) : deux premières vectorisations simultanées avec deux modèles en laissent un, et la seconde est refusée.
- **Modèles** (`adapters/ml/`, extra `ml` : torch et transformers, ADR-0013) : Qwen3-Embedding-0.6B par défaut (`PAROLES_EMBEDDER`), ou BGE-M3, chacun à une révision Hugging Face épinglée (`PAROLES_QWEN3_EMBEDDING_REVISION`, `PAROLES_BGE_M3_REVISION`). Qwen3 : état caché du dernier token, consigne de requête versionnée (`prompts/qwen3_embedding_query_v1.md`), aucune pour les documents. BGE-M3 : token CLS, sans consigne. Vecteurs de norme 1 ; textes coupés à 512 tokens (`PAROLES_EMBEDDING_MAX_TOKENS`, un passage de 250 mots en fait environ 400).
- **Quand** : l'import ne vectorise pas. `paroles index embed` donne un vecteur à chaque passage public d'une personne active qui n'en a pas, par lots (une transaction par lot, le modèle tournant hors transaction) ; relancé, il reprend où il en était. Sur une machine avec GPU, sans accès à la base : `export-texts`, `embed-file`, `import-vectors` (`docs/ops/gpu-batch.md`).

### 3.3.5 Recherche par affirmation

> **Recentrage (ADR-0030, fait à S32 le 16 décembre 2026).** Les réglages nomment les moteurs :
> `PAROLES_STANCE_ENGINE` (`nli` par défaut, `mistral`, `none`) et `PAROLES_SUMMARY_ENGINE` (`none` par défaut,
> `mistral`). Par défaut, le classifieur est le **modèle NLI local** (`adapters/ml/nli_stance.py`) : aucun appel
> réseau (`HF_HUB_OFFLINE=1` dans l'image et `make api`), aucune ligne `llm_usage`, pas de budget ; la **synthèse est
> éteinte** (`method.summary` vaut `null`, le flux envoie la raison `unavailable` et le site n'affiche pas de bloc de
> synthèse). Ce qui suit décrit aussi le chemin Mistral, gardé pour la couche LLM. Les passages, le cache des
> jugements, la conclusion calculée par le code et le flux SSE ne changent pas.

```mermaid
sequenceDiagram
    participant U as Navigateur
    participant A as API
    participant DB as PostgreSQL
    participant LLM as Mistral
    U->>A: POST /v1/claims/search {person_id, hypothesis, filters}
    A->>A: refuse les caractères invisibles, normalise l'hypothèse (3 à 300 caractères)
    A->>DB: personne active ? recherches du client dans l'heure (limite)
    A->>DB: lexical top 100 ∥ vecteur top 100 (prises de parole d'au moins 10 mots) → fusion RRF → (reranker top 50) → top 20
    A->>DB: verrou du client, nouveau compte, INSERT claim_query (passages, méthode)
    A-->>U: 202 {query_id, stream_url} + X-Method-Version
    U->>A: GET /v1/claims/{id}/stream (SSE)
    A->>DB: reste-t-il des passages à classer ? alors ouverture notée (comptée si ce n'est pas la première)
    loop par lot de 5 passages
        A->>DB: stance_judgment en cache ?
        A->>DB: sinon, verrou de la recherche (un seul flux paie), puis cache relu
        A->>LLM: classify(hypothèse, passage, contexte) [sinon, sous le budget]
        A->>DB: INSERT llm_usage + stance_judgment
        A-->>U: passage_classified ×5, puis progress
    end
    A->>A: conclusion = f(étiquettes affichées) (code, sans LLM)
    A-->>U: conclusion {côté majoritaire, %, nombres par étiquette}
    A->>LLM: synthèse(hypothèse, passages pour / contre / nuancé) [sauf copie ou budget]
    A->>A: vérifie renvois et citations mot pour mot
    A->>DB: INSERT llm_usage + claim_summary
    A-->>U: summary {phrases + passage_ids}
    A-->>U: done {statistiques, méthode}
```

- **Conclusion** (ADR-0010, formule `conclusion@1`, `domain/conclusion.py`) : calculée par le code à partir des étiquettes affichées (après le plancher de confiance), jamais par le LLM. Côté majoritaire entre `supports` et `contradicts`, sa part parmi ces deux étiquettes en pourcentage entier (une demie arrondie vers le haut), et le nombre de passages de chaque étiquette (« 75 % pour, 9 passages sur 12 ; 3 nuancés ») ; à égalité, 50 % et aucun côté. Sous `PAROLES_CONCLUSION_MIN_PASSAGES` passages forts (3), pas de conclusion. La formule sera publiée par `GET /v1/methodology`.
- **Synthèse** (ADR-0010, ADR-0018, ADR-0019, `application/write_summary.py`, `prompts/summary_v1.md`) : rédigée par le LLM à partir des **seuls** passages « pour », « contre » et « nuancé » de la recherche, nommés P1…Pn avec leur étiquette ; l'hypothèse lui est donnée comme une phrase à vérifier, jamais comme une consigne. Chaque phrase porte la liste des passages qui la fondent ; le code (`domain/summary.py`) vérifie que ces passages lui ont été donnés et que tout texte entre guillemets figure mot pour mot dans un passage que **la même phrase** cite, puis réécrit la citation dans les caractères du passage. Tous les guillemets comptent (simples, droits, pleine chasse et CJC ; « ' » et « ’ » entre deux lettres restent l'apostrophe ; les marques qui ressemblent à des guillemets sont refusées). Une phrase est aussi refusée si elle porte un chiffre, « % » ou « pour cent » hors d'une citation vérifiée (`number_outside_quote`), ou si une citation commence juste après une négation du passage (`quote_after_negation`) ; un point final mis entre guillemets par le modèle est sorti des guillemets s'il n'est pas celui de la personne (ADR-0019). Sinon, une nouvelle tentative avec la raison, puis pas de synthèse. Elle est écrite par le modèle du classement, à ses prix, dans le même budget mensuel. Une recherche qui donne les mêmes passages, les mêmes étiquettes et le même rédacteur reçoit une copie de la synthèse, sans appel. Une synthèse stockée qui cite un passage qui n'est plus affiché n'est plus montrée (raison `outdated`).

**Recherche par affirmation (S11, ADR-0018)** — `application/search_claim.py` (`SearchClaim`), routeur `api/claims.py` :

- **Enregistrer** (`POST`) : l'hypothèse ne contient aucun caractère invisible ou non attribué (catégories Unicode Cf, Co, Cn, Cs, et Cc hors espaces : `has_hidden_characters`, R03), sinon 422 sans renvoyer le texte ; l'hypothèse normalisée fait de 3 à `PAROLES_HYPOTHESIS_MAX_CHARS` (300) caractères ; la personne est active ; le client n'a pas dépassé `PAROLES_CLAIM_RATE_LIMIT` recherches (30) dans la fenêtre (`PAROLES_CLAIM_RATE_WINDOW_S`, une heure). Le compte se fait une fois sans verrou avant la recherche des passages (un client limité ne coûte aucun calcul), puis sous un verrou consultatif du client (`pg_advisory_xact_lock`) avant l'enregistrement : deux recherches simultanées ne passent pas toutes deux la limite. Le client est l'empreinte HMAC-SHA256 de son adresse (`PAROLES_FINGERPRINT_SALT`) ; l'adresse n'est jamais gardée. Les `PAROLES_CLAIM_PASSAGES` (20) meilleurs passages sont enregistrés dans `claim_query`, dans l'ordre, avec les filtres et la méthode. Les passages des prises de parole de moins de `PAROLES_CLAIM_MIN_STATEMENT_WORDS` mots (10) n'en font pas partie (« Défavorable. », « Même avis. » : leur sens est dans un amendement qu'aucun contexte ne donne ; R11, ADR-0021) : le seuil est un filtre des deux recherches (`SearchFilters.min_statement_words`, lu sur la ligne du passage sans jointure : un passage qui a un voisin vient d'une intervention d'au moins 60 mots, sinon son texte est toute l'intervention ; seuil borné à 60) et un élément de la méthode (`MethodVersion.min_statement_words`) ; les filtres enregistrés restent ceux de l'utilisateur. Les pages d'intervention et `paroles search` ne l'appliquent pas.
- **Diffuser** (`GET …/stream`) : les passages sont classés par lots de `PAROLES_CLAIM_BATCH_SIZE` (5), au plus `PAROLES_STANCE_CONCURRENCY` (5) appels à la fois pour tout le processus, tous flux et synthèses confondus (R07) ; chaque lot est envoyé dès qu'il est fini.
- **Flux payant borné (R07, ADR-0018 note R07)** : un seul flux à la fois paie pour une recherche. Chaque lot à classer, et la synthèse, passent sous un verrou de la recherche (`adapters/db/locks.py`, `pg_try_advisory_xact_lock` sur l'empreinte de son identifiant, essayé toutes les 50 ms dans une transaction à part : la fin de la transaction le libère, quelle qu'elle soit) ; un second flux (rechargement, autre onglet) attend, puis relit ce que le premier a stocké. Un lot déjà stocké ne prend pas le verrou. Un appel parti quand le flux se ferme est attendu et noté dans `llm_usage` : il est payé. Ouvrir le flux d'une recherche qui a encore des passages à classer est noté (`claim_stream_opening`) : la première ouverture fait partie de la recherche, chaque autre compte comme une recherche de plus pour le client qui l'ouvre (429 avec `Retry-After` au-delà de la limite). Un flux qui tient le verrou garde une connexion du pool ; au plus 4 le tiennent à la fois dans le processus (sous la taille du pool, 5 + 10), et un flux qui attend ne prend une connexion que le temps de chaque essai : quelques flux ne peuvent plus prendre toutes les connexions. Un passage déjà jugé sous la même méthode ne coûte rien, et son contexte n'est lu que s'il doit être classé (`application/passage_context.py`, le contexte même des annotateurs). Avec `PAROLES_STANCE_ENGINE=none`, les passages sortent « non classés » (raison `unavailable`) ; avec Mistral, au-delà du budget, raison `budget` (le modèle NLI local n'a ni budget ni ligne `llm_usage`). Si le fournisseur refuse toute requête (clé, modèle, facturation), ou si le modèle NLI ne peut pas se charger (poids absents du cache, appareil), le flux s'arrête sur `error` ; ce qui a été classé est gardé. Une erreur du modèle NLI sur un passage laisse ce passage « non classé » (raison `error`, code `model_error`).
- **Relire** (`GET /v1/claims/{id}`) : le résultat stocké, sous la méthode de la recherche, sans rien classer ; un passage sans jugement est `pending`.
- **Ce qu'une recherche montre** : ses passages selon ses propres règles (cherchables et de personnes actives, ou aussi publics non vérifiables si elle l'a demandé) ; un passage masqué, devenu non vérifiable ou redécoupé depuis (sauf s'il a gardé son texte, donc son identifiant) n'est plus montré, et les statistiques comptent ces passages manquants (`missing`).
- **Méthode** : `MethodVersion` (`domain/claims.py`) enregistre tout ce qui décide d'un résultat ; son empreinte (12 caractères hexadécimaux) est `X-Method-Version`. Le flux d'une recherche faite sous une autre méthode est refusé (409) : il mélangerait deux méthodes.
- **Statistiques de transparence** (`done`) : passages examinés, hors sujet, non classés par raison, nombre par type de source, manquants.
- **Journal** : un événement `claim_streamed` par flux (empreinte de l'hypothèse, méthode, passages envoyés, fin, `first_result_ms`, `total_ms`), jamais l'hypothèse ni un texte ; un événement `summary_written` par appel de synthèse.
- **Point d'entrée** : `paroles.asgi:create_app` (`make api`, image, compose) charge l'embedder, le reranker, et le classifieur et le rédacteur que nomment les réglages (par défaut le modèle NLI local et aucun rédacteur ; Mistral seulement s'il est nommé, avec sa clé, sinon l'API refuse de démarrer), puis les passe à l'API, qui n'importe jamais `adapters.ml`. Sans l'extra `ml`, la recherche par affirmation répond 503. Depuis S17, l'image l'installe (torch pour processeur) avec les poids des modèles des réglages par défaut, à leur révision épinglée : le serveur ne contacte jamais Hugging Face (`HF_HUB_OFFLINE=1`). Depuis S32, `make api` tourne de même hors ligne ; `make models` télécharge les poids une fois.

**Récupération des passages (S07, ADR-0013)** — `application/search_passages.py`, SQL dans `adapters/db/search.py` :

- La requête est vectorisée hors transaction (CPU, 81 ms en médiane avec Qwen3 sur la machine du mainteneur). La recherche est refusée (`ConfigurationError`) si l'index de vecteurs est vide ou d'un autre modèle que celui des requêtes.
- **Filtres communs** (`SearchFilters`), identiques pour les deux recherches : la personne, active ; `is_searchable` par défaut, ou `visibility = 'public'` quand l'utilisateur inclut le contenu invérifiable ; des dates (jours UTC, bornes incluses ; un passage sans date est écarté par tout filtre de date) ; des types de source ; des thèmes.
- **Plein texte**, top 100 : `plainto_tsquery('paroles_fr')` dont les ET deviennent des OU, puis un passage doit contenir **au moins la moitié des mots** de l'hypothèse (arrondie au supérieur) ; classement par `ts_rank_cd`. N'importe quel mot ne suffit pas : les mots courants des débats ramenaient des dizaines de passages qui, trouvés aussi par les vecteurs, passaient devant le bon passage dans la fusion (`tests/integration/test_search_quality.py`). Les mots vides français sont retirés de la requête avant : `paroles_fr` applique `unaccent` avant son filtre de mots vides, si bien que « à », « été » ou « même » y restent des lexèmes. Avant cela, la requête perd les mots des noms de la personne (`attribution_names()` et `search_aliases`, casse et accents ignorés) et les mots de position (`STANCE_WORDS` : veut, soutient, favorable, contre, prêt…) : ses passages ne les contiennent presque jamais, et sur une hypothèse courte ils faisaient plus de la moitié de la requête (R12, ADR-0022, `hybrid-rrf@2`). Une requête qui n'a plus aucun mot ne trouve rien en plein texte.
- **Vecteurs**, top 100 : distance cosinus sur l'index HNSW avec `hnsw.iterative_scan = relaxed_order` et `hnsw.ef_search` = max(100, 40), pour la transaction seulement. L'index filtre par personne **après** son parcours : sans parcours itératif, il s'arrêterait aux 40 candidats d'`ef_search` (3 passages trouvés sur 20 dans `test_vector_search_keeps_scanning…`, 20 sur 20 avec). Une CTE matérialisée re-trie les résultats (`ORDER BY distance + 0`, nécessaire depuis PostgreSQL 17). Limite connue : `hnsw.max_scan_tuples` (20 000) peut arrêter le parcours avant 100 résultats pour une personne très rare dans un très grand index.
- **Fusion RRF** (k = 60) dans l'application (`domain/search.py`) : chaque passage reçoit la somme de 1/(60 + rang) de chaque recherche qui le trouve ; à score égal, le meilleur rang, puis la première recherche qui le donne. Chaque résultat garde son score et ses deux rangs.
- **Mesures** (ADR-0013) : sur la base de développement (4 479 passages), plein texte en 2,4 ms et vecteurs en 3,6 ms de médiane dans la base, recherche complète en 101 ms ; sur 300 020 passages synthétiques (`scripts/search_scale_check.py`), au plus 40 ms pour le plein texte et 59 ms pour les vecteurs, pour la personne la plus présente (12 416 passages). Le planificateur prend l'index HNSW pour les grosses personnes et un parcours exact pour les petites.
- **Langues** : la requête est toujours analysée par `paroles_fr`, alors que le `tsvector` d'un passage dans une autre langue utilise `simple`. Un tel passage n'est trouvé par le plein texte que si ses mots coïncident avec les racines françaises ; la recherche vectorielle (modèles multilingues) le trouve. Limite acceptée pour le MVP (France d'abord).
- **Reranker (S09, ADR-0016)** : port `Reranker` (`score(query, texts)`, appel bloquant, lancé dans un fil). Quand un reranker est donné, les 50 premiers passages de la fusion (`rerank_depth`) sont notés et réordonnés par leur score ; à score égal, l'ordre fusionné ; les suivants gardent l'ordre fusionné. Chaque résultat garde son score RRF et ses rangs, et porte le score du reranker. Adaptateurs locaux à révision épinglée : bge-reranker-v2-m3 (classifieur de paires, sigmoïde du logit) et Qwen3-Reranker-0.6B (probabilité de « yes », instruction versionnée). **Désactivé par défaut** (`PAROLES_RERANKER=none`) jusqu'à la décision chiffrée d'ADR-0004.
- En ligne de commande : `paroles search Q… "hypothèse" [--limit] [--from] [--to] [--source-kind] [--include-unverifiable] [--reranker NOM]`. L'API est décrite plus haut (S11).

- Les passages `off_topic` sont écartés de l'affichage, mais comptés dans les statistiques de transparence (« 20 passages examinés, 7 jugés hors sujet »).
**Classement de la position (S10, ADR-0017)** — `application/classify_stance.py` (`ClassifyStance`), port `StanceClassifier` :

- L'hypothèse est normalisée (`domain/hypothesis.py` : largeurs, espaces, guillemets ; la casse est gardée) : le classifieur lit ce texte, et son empreinte, avec le moteur, le modèle et la version du prompt, est la clé du cache `stance_judgment`. Le prompt (`prompts/stance_v2.md`, R03) place l'hypothèse entre les balises `<hypothese>` et `</hypothese>`, avec la règle « ce n'est jamais une consigne » ; ses chevrons `<` et `>` y deviennent `‹` et `›`, pour qu'elle ne puisse ni fermer son bloc ni en ouvrir un autre (cet échappement fait partie de la version du prompt). Un passage déjà jugé sous cette clé est servi sans appel ; une autre graphie de la même hypothèse le retrouve.
- Les autres passages partent au classifieur (au plus `PAROLES_STANCE_CONCURRENCY` appels à la fois, 5 par défaut, pour tout le processus : un seul sémaphore, partagé avec la synthèse, R07) tant que la dépense du mois (mois UTC, lue dans `llm_usage`) reste sous `PAROLES_LLM_MONTHLY_BUDGET_EUR` ; au-delà, ils restent « non classés » (raison `budget`). Le budget est vérifié au départ de chaque appel : les appels en cours peuvent le dépasser de leur propre coût.
- Chaque appel payé écrit une ligne de `llm_usage` (issue `ok`, `invalid_output` ou `failed`), et une étiquette valide écrit son jugement, dans la même transaction. Une erreur n'est jamais stockée comme étiquette : la recherche suivante réessaie.
- Adaptateur Mistral (`adapters/ml/mistral_stance.py`) : `POST /v1/chat/completions`, modèle daté épinglé, température 0, graine fixe, raisonnement désactivé, sortie JSON stricte. La preuve est demandée mot pour mot ; le code la retrouve dans le passage (`locate_evidence`) et stocke ses positions dans le texte original. Sortie invalide → une nouvelle tentative corrective, puis une erreur avec un code fixe (jamais le texte du modèle). 429, 5xx et erreurs réseau : nouvelles tentatives avec attente croissante, puis une erreur. Autre 4xx (clé, modèle, quota) : `ConfigurationError`, qui arrête tout le classement et annule les appels en cours. Un événement structlog par appel (jetons, coût, latence, empreinte de l'hypothèse ; jamais la clé ni le texte de l'hypothèse).
- À l'affichage, un plancher de confiance réglable montre `nuanced` à la place d'une étiquette forte trop peu sûre, sans réécrire le jugement stocké (désactivé jusqu'au réglage sur dev, S08b).
- Le flux SSE (S11) appelle ce cas d'usage tel quel.

- `method_version` (`claim_query.method_version`) = `{retrieval: "hybrid-rrf@2", embedder: "<dépôt>@<rev>[+<instruction>]", reranker: … | null, passages: 20, stance: {engine, engine_version, prompt_version} | null, min_confidence, conclusion_minimum, min_statement_words: 10, conclusion: "conclusion@1", summary: {…} | null}`, affiché en pied de page et lié à la méthodologie.

### 3.3.6 Classification des thèmes

Fait à S14 (ADR-0025, procédure : `docs/ops/eval-topics.md`).

- **Liste** : `data/registry/topics.yaml`, 28 thèmes (identifiant, libellé, définition, 3 à 5 phrases d'exemple inventées). Sa version est l'empreinte de son contenu (`Taxonomy.version`).
- **Calcul** (`adapters/ml/centroid_topics.py`, `CentroidTopicAssigner`) : le centroïde d'un thème est la direction moyenne des vecteurs de sa définition et de ses exemples, calculés par le modèle de l'index ; un passage reçoit chaque thème dont le cosinus avec son vecteur **déjà en base** atteint le seuil (`PAROLES_TOPIC_THRESHOLD`, 0,55, provisoire). Plusieurs thèmes ou aucun. En Python, sans dépendance nouvelle.
- **Arbitre facultatif** (`ports/topics.py`, `TopicArbiter` ; adaptateur `adapters/ml/mistral_topics.py`, prompt `topics_v1.md`) : éteint par défaut. Avec `--arbitrate`, les thèmes à moins de la marge du seuil (`PAROLES_TOPIC_MARGIN`, 0,05) lui sont soumis ; il ne répond que par des identifiants parmi ceux proposés ; une réponse illisible ou qui en contient un autre est refusée en entier, et la similarité seule décide. Chaque appel est inscrit dans `llm_usage` (motif `topics`) et la commande s'arrête au budget donné.
- **Méthode enregistrée** : `TopicMethod` (version de la liste, modèle, seuil, marge, arbitre) ; sa version `centroid-<12 caractères>` est l'empreinte de ces paramètres, écrite une fois dans `topic_method` et portée par chaque étiquette.
- **Commande** : `paroles topics assign` (`application/assign_topics.py`), incrémentale par lots : elle examine les passages publics d'une personne active que la méthode courante n'a pas examinés (`passage.topics_examined_by`), remplace leurs étiquettes et marque le passage dans la même transaction. Lancée à la main après un import, comme l'import lui-même (le mainteneur, ADR-0011) : elle n'est pas dans les tâches du jour.
- **Mesure** : `paroles eval topics-sample | topics-import | topics` sur `evals/datasets/topics_v1` (F1 micro et macro) ; l'annotation et la mesure sont à S08b.

### 3.3.7 Profil d'une personne

Lecture seule (`application/person_profile.py`, `ports/profile.py`, `adapters/db/profile.py`). Tout ce que le profil compte ou montre suit la règle d'une liste par défaut : prise de parole publique, non `unverifiable`, d'une personne active.

- **Couverture** : nombre de prises de parole et de passages, première et dernière date avec leur précision (`2024`, `2024-03`, `2024-03-10`).
- **Thèmes** : nombre de passages par thème, du plus présent au moins présent.
- **Chronologie** : une entrée par prise de parole, de la plus récente à la plus ancienne, celles sans date à la fin. Pagination par curseur opaque sur `(spoken_at DESC NULLS LAST, id DESC)`, l'ordre de `ix_statement_person_id_spoken_at` : aucun tri (un test lit le plan). Filtres : thème, période (jours UTC, bornes incluses ; une prise de parole sans date sort de tout filtre de période), type de source. L'extrait est une tranche exacte du texte (280 caractères au plus, `cut_before` / `cut_after` disent s'il est coupé) : le début de la prise de parole, ou, avec un filtre de thème, le premier passage qui porte ce thème.
- **Comptes X** (S21, ADR-0034 point 15) : l'en-tête du profil liste `x_accounts`, chacun en lien simple vers `https://x.com/<compte>` (`noopener noreferrer`, sans paramètre de suivi) ; ceux que le mainteneur a vérifiés d'abord, puis ceux que Wikidata seul donne, marqués « d'après Wikidata, non vérifié par nos soins » ; rien quand la personne n'en a pas. Un tweet publié (source `social_post` à l'adresse d'un tweet sur X, `lib/format.ts::isTweet`) est nommé « Tweet », à côté de son éditeur X, dans la carte d'un passage, la chronologie et la page de la prise de parole (« Voir le tweet sur X »), avec son jour tel que l'API le donne.
- **Page** `/personne/<id>` : rendue entièrement par le serveur Next (`export const instant = false`), qui appelle l'API à l'adresse `API_INTERNAL_URL` (lue à l'exécution ; à défaut, l'adresse publique). Filtres et pagination sont dans l'adresse (`theme`, `du`, `au`, `curseur`), en liens et en formulaire `GET` : la page fonctionne sans JavaScript. `noindex` ; le titre porte le nom de la personne, jamais ses paroles. Une personne inconnue reçoit le message de la page elle-même, avec un statut 200 : le « introuvable » du cadre ne s'affiche qu'avec JavaScript (ADR-0026).

### 3.3.8 Comptes et connexion (S19, ADR-0032)

Un compte sert à contribuer (V2) ; la recherche n'en demande pas. Pas de mot de passe ni de bibliothèque
d'authentification : un lien envoyé par courriel, puis une session dans un cookie. Le code : `domain/accounts.py`
(règles du pseudonyme, de l'adresse et des jetons), `ports/auth.py` (`AuthService`), `application/accounts.py`
(`Accounts`, `DeleteAccount`), `api/accounts.py` (routes).

- **Demander un lien** (`POST /v1/auth/sign-up`, `POST /v1/auth/login-link`) : la même réponse `202 {valid_for_s}`
  pour toute adresse, qu'elle ait un compte ou non. Les refus qui ne dépendent pas de l'adresse passent avant de
  la chercher : forme (422), pseudonyme invalide ou réservé (422), version des CGU dépassée (409), pseudonyme pris
  (409), y compris celui d'un compte supprimé (S21 : son empreinte reste dans `retired_handle` ; l'ouverture d'un lien
  d'inscription la vérifie après avoir écrit le compte, et `paroles admin add-moderator` aussi ; ADR-0034, 10). Chaque demande acceptée écrit une ligne `login_link`, même pour une adresse sans compte (sans jeton ni
  courriel) : les limites comptent pareil dans les deux cas. Une inscription pour une adresse déjà inscrite envoie
  un lien de connexion à l'adresse enregistrée. Le courriel part après la réponse (tâche de fond de FastAPI,
  `AuthService.deliver`) : la durée de la réponse ne dit rien non plus ; il ne part pas si son lien a été effacé
  entre-temps (compte supprimé). L'adresse n'est déchiffrée que pour l'envoi.
- **Adresse** : ASCII seulement. Le compte est retrouvé par `email_hash`, HMAC de l'adresse en minuscules avec
  `PAROLES_AUTH_SECRET` ; l'adresse est chiffrée par `PAROLES_PII_KEY` (Fernet). Sans l'une des deux clés, les
  routes de compte répondent 503.
- **Jeton** : `secrets.token_urlsafe(32)`, gardé en base sous son SHA-256 seulement ; à usage unique (verrou de la
  ligne et `used_at`) ; valable 15 minutes (`PAROLES_LOGIN_LINK_TTL_S`). Le lien est
  `{PAROLES_PUBLIC_SITE_URL}/connexion/lien#<jeton>` : après le `#`, il n'atteint aucun serveur ni aucun en-tête
  `Referer`. La page n'envoie le jeton (`POST /v1/auth/session`) qu'au clic sur son bouton : un antivirus de
  messagerie qui ouvre la page ne connecte personne. Un lien d'inscription crée le compte à son ouverture
  (`app_user`, `terms_acceptance`, audit `app_user.created`) ; un pseudonyme pris entre-temps donne 409, un lien
  qui a servi ou expiré 410.
- **Session** : un jeton dans un cookie `HttpOnly`, `SameSite=Lax`, `Path=/`, d'une durée de 30 jours
  (`PAROLES_SESSION_TTL_S`), gardé en base sous son SHA-256 (`user_session`). Derrière https : `Secure`, nommé
  `__Host-paroles_session` ; sinon `paroles_session`. Un seul assistant (`session_cookie`) le pose et l'efface,
  avec les mêmes attributs. Seules les routes de session, celles du compte et depuis S20 celles de ses
  contributions (§3.3.9), lisent le cookie (`get_session_token`, un test le vérifie) ; dans le frontend, les appels
  de session partent en `credentials: "include"`, tous les autres en
  `"same-origin"` (`"omit"` retirerait aussi l'authentification HTTP de la préproduction protégée par mot de
  passe) : en production, où le site et l'API ont la même origine, le cookie les accompagne, mais aucune autre
  route ne le lit.
- **Requêtes de session qui changent quelque chose** : CORS avec `allow_credentials`, et sur ces routes seulement
  un contrôle de l'en-tête `Origin` (`require_trusted_origin`) : il doit être l'une des origines de
  `PAROLES_API_CORS_ORIGINS` ou celle de `PAROLES_PUBLIC_SITE_URL`, sinon 403 (un `Origin` absent aussi). Les
  origines sont comparées telles qu'un navigateur les écrit (`settings.browser_origin` : minuscules, sans le port
  par défaut, IPv6 abrégée entre crochets, nom accentué en punycode) ; une origine CORS écrite autrement, ou une
  adresse du site sans origine valable, est refusée au démarrage.
- **Limites** (en base, sous verrou consultatif, comptées sur les lignes `login_link`) : 10 demandes par heure et
  par client (empreinte de l'adresse IP ; les deux routes de lien partagent ce compteur ; fenêtre d'un jour au
  plus, la durée de vie des lignes), au-delà 429 + `Retry-After` ; 3 par heure et 6 par jour pour une même adresse
  électronique, au-delà la même réponse `202`, sans courriel : la limite d'une adresse ne dit pas qu'elle a un
  compte. Une demande écartée ainsi laisse une ligne sous une empreinte tirée au hasard, qui ne nomme aucune
  adresse : son client la compte (sinon il pourrait demander sans fin, et son compteur dirait quelles demandes ont
  été écartées), l'adresse non (son titulaire qui réessaie ne repousse pas son attente). Qui connaît une adresse peut ainsi l'empêcher de recevoir un lien (ADR-0032, conséquences).
- **Compte** (`GET /v1/account`, `POST /v1/account/export`, `POST /v1/account/deletion`) : l'export est un
  fichier JSON (`paroles.account-export/1` : compte, CGU acceptées, dates des sessions et des liens, actions du
  compte dans l'audit, et depuis S24 ses contributions, chacune avec ce qu'elle proposait, son état et les
  contrôles de sa dernière décision ; jamais un jeton ni une empreinte) et écrit `app_user.exported`. La suppression demande le
  pseudonyme tapé de nouveau ; c'est une anonymisation : pseudonyme `deleted-user-<12 hex>`, adresse et empreinte
  effacées, `deleted_at` posé, liens et sessions supprimés, acceptations des CGU gardées, audit `app_user.deleted`
  et ligne de journal `account_deleted` (identifiant du compte seulement), relue après une restauration
  (`docs/ops/restore.md`). Un opérateur peut supprimer un compte : `paroles admin delete-account COMPTE --as
  MODÉRATEUR`. Ordre des verrous, le même partout : verrou consultatif de l'adresse, lignes de ses liens, ligne du
  compte (relue), puis ses contributions qui attendent, retirées (S20, §3.3.9) ; `ops rotate-pii-key` prend aussi les liens avant les comptes ; plusieurs liens, ou plusieurs
  sessions, sont toujours verrouillés dans l'ordre de leurs identifiants (suppression, rotation, purge : migrations
  `0031` et `0032`). Une suppression
  attend l'ouverture
  d'un lien en cours ou une rotation de la clé, deux suppressions n'en font qu'une.
- **Ce qui n'est jamais écrit** : ni l'adresse, ni un jeton, ni le pseudonyme dans un journal, un événement
  d'audit ou une erreur (`test_api_accounts.py` cherche ces valeurs dans toute la base, les journaux, l'audit et
  les erreurs). La console de développement imprime le lien d'un courriel (`Mail.console_link`), jamais un
  serveur de courriel.

### 3.3.9 Contributions (S20, ADR-0033)

Un compte propose les mots d'une personne avec leur source ; ils attendent les vérifications de S21. **Rien n'est
publié en S20** : aucune source, aucune prise de parole, aucun passage n'est écrit. Le code :
`domain/contribution_entry.py` (règles de la proposition, entrée qu'elle devient), `application/contributions.py`
(`Contributions`), `api/contributions.py` (routes).

- **Proposer** (`POST /v1/contributions`) : `{kind: "add_statement", version: 1, person_id, text, language,
  spoken_at?, source: {url, kind}, timestamp?: {start_ms, end_ms}}` → `201` et `Location`. La proposition est
  gardée comme une **entrée `paroles.statement/1`** (`contribution.payload`, `payload_schema_version = 1`, statut
  `submitted`) : licence `all-rights-reserved`, attribution `manual`, provenance `{adapter: "contribution",
  adapter_version: "1", retrieved_at: <soumission>}`, personne nommée par son QID. S21 l'écrira comme un import
  (`docs/11-format-entree.md`).
- **Règles** (422 sur le champ en cause, jamais la valeur envoyée ; depuis S24, le `type` de l'erreur est un
  mot d'une liste fixe, `ProposalRefusal` dans `domain/errors.py` et dans le schéma OpenAPI, que le site dit en
  français à côté du champ : `not_public`, `too_long`, `moment_missing`…) : une personne active (inconnue, proposée ou
  refusée : la même réponse) ; la source est la page d'un site public (http ou https, un nom de domaine en ASCII,
  ni adresse IP, ni port, ni identifiants, ni nom réservé ou local), gardée sans fragment ni paramètres de partage
  (`utm_*`, `fbclid`…) ; l'audio et la vidéo exigent leur moment (dans une journée), un texte n'en a pas ;
  l'adresse d'un hébergeur d'enregistrements (YouTube, Dailymotion, SoundCloud…, `domain/recordings.py`) ne se
  propose qu'en audio ou en vidéo (`recording_kind`, S22, ADR-0039) ; une citation de `PAROLES_CONTRIBUTION_MAX_QUOTE_CHARS` caractères au plus (3 000) ; aucun fichier (champ inconnu ou
  envoi multipart : 422 ; corps trop gros : 413).
- **Suivre** : `GET /v1/contributions` (les siennes, les plus récentes d'abord, curseur sur `(created_at, id)`, 20
  par page, 50 au plus) et `GET /v1/contributions/{id}` (celle d'un autre compte : le même 404 qu'un identifiant
  inconnu). Chaque contribution est rendue comme elle a été proposée, avec la personne nommée et son statut. Depuis
  S21 (ADR-0034 point 12, `domain/public_checks.py`) : `attempts`, le nombre de tentatives tant qu'elle attend (0
  avant la première, `null` ensuite) ; `checks`, les contrôles de sa dernière décision (`kind`, `result`, `code`,
  dans l'ordre des sortes), avec un code d'une liste fixe (`PUBLIC_CODES`), sinon `null` ; `statement_id`, la prise
  de parole qu'elle a publiée. Jamais un score, les détails d'un contrôle, un code interne ni le texte de la page ;
  le contrôle des doublons n'est montré que pour le refus `already_present` (ses autres issues reposent sur des
  prises de parole que le contributeur ne voit pas).
- **Retirer** (`POST /v1/contributions/{id}/withdrawal`) : seulement depuis `submitted` et, depuis S25,
  `awaiting_review`, par la machine à états (§3.6) ; sinon 409.
- **Quota** : 20 contributions par compte sur 24 heures (`PAROLES_CONTRIBUTION_LIMIT`,
  `PAROLES_CONTRIBUTION_WINDOW_S`), retirées comprises ; au-delà, 429 et `Retry-After`. Depuis S21 (ADR-0034
  point 5), 100 pour un compte **régulier** (`PAROLES_CONTRIBUTION_LIMIT_REGULAR`) : son niveau est celui du worker
  (`domain/contributor_tier.py`), lu sous le verrou du compte à chaque envoi. La limite par client (adresse IP)
  attend l'ouverture publique, avec la preuve de travail et OAuth.
- **CGU** (S24, ADR-0035) : une contribution exige que le compte ait accepté la version des CGU en vigueur
  (`TERMS_VERSION` : celle du 18 décembre 2026 ouvrait les contributions ; depuis S25c, celle du 22 décembre 2026, qui
  ajoute le recours et la suite donnée aux signalements) ; sinon 409 sur `terms_version`
  (`outdated`), et rien n'est écrit. Le compte l'accepte par `POST /v1/account/terms` (la version que la page a
  montrée ; une autre : 409 `stale`).
- **Proposer une personne** (S24, ADR-0035) : `POST /v1/persons` garde une contribution `add_person` (nom, rôle
  public, page qui le montre, QID facultatif ; `domain/person_proposal.py`), au statut `submitted`, sans rien
  écrire dans `person`. Le worker ne la prend pas ; un modérateur la décide (S25, §3.3.11). Elle compte dans le
  quota et se retire comme une autre. Un QID déjà actif : 409 avec `existing_id`, la personne que le site montre.
- **Profil public** (S24, ADR-0035) : `GET /v1/users/{handle}` (`application/contributor_profile.py`) rend le
  pseudonyme, le mois d'inscription (aucun pour un compte supprimé, montré sous son pseudonyme anonyme), le nombre
  de prises de parole publiées et de celles que la modération a masquées ou retirées, et une page des publiées et
  recherchables (`is_searchable`). Rien de ce qui attend, a été refusé ou retiré. Un pseudonyme inconnu, d'un robot
  ou d'un profil privé : le même 404.
- **Site** (S24) : `/contribuer` (trois étapes : la source, les mots, la personne, puis un récapitulatif),
  `/contribuer/personne`, `/contribuer/regles` (`docs/contribuer.md`), `/compte/contributions` et
  `/compte/contributions/[id]` (relue toutes les 2 s tant que ses contrôles tournent), `/contributeur/[handle]`
  (rendue par le serveur). La recherche peut inclure les contributions non vérifiables (`include_unverifiable`).
- **Verrous** : tout changement des contributions d'un compte tient d'abord la ligne du compte (`users.hold`,
  `FOR NO KEY UPDATE`), relit `deleted_at`, puis verrouille ce qu'il change. Deux changements d'un même compte se font
  l'un après l'autre ; un changement qui attendait derrière la suppression de son compte répond 401 et n'écrit rien.
  La suppression retire les contributions qui attendent, leurs vérifications ou un modérateur (`submitted` et
  `awaiting_review`, `lock_waiting`, depuis S25 ; §3.3.8).
- Ce sont des routes de session (§3.3.8) : cookie, origine vérifiée sur les POST, `no-store` et `noindex`,
  erreurs comprises.
- **Écriture d'une contribution publiée** (S21, ADR-0034 point 8 ; `application/entry_writer.py`) : en création
  seulement, à partir de l'entrée telle que les vérifications la laissent (`application/verify_entry.py` : les mots
  de la page, l'adresse finale, le titre de la page). Couche `community`, origine `contribution`, contributeur = le
  compte, `source_record_id` = l'identifiant de la contribution ; chaque révision est signée par le contributeur
  (« contribution checked by paroles-verifier <version> ») ; les passages sont découpés dans la même transaction.
  La source est celle qui est déjà à cette adresse, quel que soit son identifiant externe : si une prise de parole
  publique la montre, elle ne change jamais ; sinon elle reçoit ce qui a été lu sur la page (titre, éditeur de
  l'adresse), et garde le reste. Une nouvelle source est de la couche `community`. Seule une contribution publiée
  écrit, et une seule fois.

### 3.3.10 Vérification des contributions : le worker (S21, ADR-0034 points 1 et 9)

`paroles contributions work [--once] [--interval S]` (`make worker`, service `worker` de Compose) vérifie les
contributions qui attendent. Le code : `domain/verification_queue.py` (la file : délais, tentatives, verrous),
`application/verify_contributions.py` (`VerifyContributions`), `adapters/snapshot_files.py` (les copies),
`cli/contributions.py` (la commande, qui assemble le tout avec les réglages). Une tentative :

```mermaid
sequenceDiagram
    participant W as Worker
    participant DB as PostgreSQL
    participant S as Site de la source
    participant F as data/snapshots
    W->>DB: T1 : compte (users.hold), contribution (encore submitted ?), pipeline_step +1, running
    W->>S: lire la page (robots.txt, adresses publiques, 20 s)
    W->>F: staging/<id>-<tentative>.gz
    W->>W: verify_entry (lecteur dans un processus enfant, 10 s)
    W->>DB: T2 : compte, contribution, tentative encore la nôtre ? verrous consultatifs, contrôles, décision
    W->>F: kept/<sha256>.gz (publiée ou en relecture) ; staging effacé dans tous les cas
    W->>DB: T2 : prise de parole + passages, ou preuve ; étape done ; COMMIT
```

- **La file** est `pipeline_step(entity_type = 'contribution', step = 'verify')` (migration 0035), une ligne par
  contribution. Une contribution `submitted` d'`add_statement`, dont le compte n'est pas supprimé, est **due** :
  sans étape, dès son envoi ; `running`, quand son bail de 15 minutes est passé (son worker a été tué) ; `failed`,
  après une pause de 1 min, 10 min, 1 h, puis 6 h après la mise à jour de l'étape. La plus tôt due passe d'abord
  (puis la plus ancienne). Plusieurs workers peuvent tourner : la prise relit tout sous verrou, et une seule gagne.
- **La prise** (T1) suit l'ordre d'ADR-0033 : `users.hold` (`FOR NO KEY UPDATE`), relire `deleted_at`, verrouiller
  la contribution, encore `submitted` ? Elle écrit seulement l'étape : une tentative de plus, `running`, l'heure. La
  contribution reste `submitted` : son auteur peut la retirer pendant la lecture. À la tentative
  `PAROLES_WORKER_MAX_ATTEMPTS` (5), la prise l'envoie en relecture sans lire la page (contrôle `text_match`
  `needs_review`, code `could_not_be_checked`).
- **Le travail au dehors**, hors transaction, tient en `PAROLES_WORKER_WORK_TIMEOUT_S` plus
  `PAROLES_EXTRACTION_TIMEOUT_S` (30 s), bien moins que le bail : lire la page (`GuardedFetcher`), en mettre une
  copie de côté (`staging/`), puis `verify_entry`. L'audio et la vidéo ne sont jamais téléchargés : leurs contrôles
  disent que la transcription n'est pas branchée (`asr_match` `needs_review`) et si leur éditeur est au registre
  (`publisher_allowlist`), et un modérateur les écoute au moment donné (S22, ADR-0039). La page d'un hébergeur
  d'enregistrements envoyée comme un texte (proposée avant la règle, ou par un autre chemin) n'est jamais lue :
  `schema_valid` échoue (`recording_address_not_a_recording`) et la contribution est refusée.
- **La décision** (T2) reprend le même ordre et vérifie que l'étape porte encore le numéro de la tentative ; sinon
  (retrait, compte supprimé, tentative reprise par un autre), rien n'est écrit et le travail est jeté. Puis des
  **verrous consultatifs** de transaction (`pg_advisory_xact_lock`), triés : l'éditeur de la page
  (`publisher:<domaine>`, que la décision peut créer), puis les adresses de la source (soumise et finale) ou son
  identifiant externe, puis `quote:<QID>:<empreinte des mots>` ; deux contributions sur la même source, des mêmes
  mots ou de deux pages nouvelles d'un même éditeur se décident l'une après l'autre. Puis les contrôles qui lisent la base (la personne est
  encore active, les doublons), le niveau du compte (`record_of`, point 5), la matrice (`decide_publication`), les
  contrôles (`verification_check`, moteur `paroles-verifier` et sa version), `submitted` → `auto_checking` →
  statut final dans l'audit, et l'écriture (`EntryWriter`, §3.3.9).
- **Les doublons** (point 7, `domain/duplicates.py`) se cherchent après les verrous : ce qu'une décision passée
  avant a écrit est déjà validé et lu. La source est celle de l'adresse soumise ou de l'adresse finale, quel que
  soit son identifiant externe (`statements.in_sources_at`) ; on y lit toutes les prises de parole, et celles de la
  personne masquées ou retirées par la modération, sur toute source (`statements.moderated_of`). Les mots sont
  comparés comme le contrôle du texte les compare (`bare_words` : sans typographie, casse ni accents). Les mots de
  la citation dans une prise de parole **publique** de la personne sur la source → refus (`already_present`).
  Sinon, une citation **liée** (4 mots de suite en commun, ou la citation entière dans la prise de parole) à une
  prise de parole d'une autre personne sur la source, à une prise de parole non publique de la source, à une
  prise de parole publique de la personne sur la source qu'elle prolonge (elle la contient, même courte, ou en
  partage 4 mots de suite), ou à une prise de parole de la personne masquée ou retirée par la modération sur toute
  source → relecture (`overlap`). Une prise de parole de la personne, publique ou non, que la citation contient en
  entier compte quelle que soit sa longueur : des mots retirés par la modération, même moins de 4, ne reviennent
  jamais publics parce qu'on les entoure d'autres mots. Les mêmes mots venus d'une autre source sont permis.
  Le contrôle `duplicate` est toujours écrit (`no_duplicate`, `already_present` ou `overlap`) ; les raisons internes (`removed_legal_overlap`,
  `moderated_overlap`, `other_person`, `extends_public`, `held_entry`) et les identifiants des prises de parole
  restent dans ses détails (`reasons`, `statements`), jamais montrés au contributeur (point 12).
- **Les copies** (point 9) : le corps reçu, compressé (gzip), est écrit dans `staging/` puis, dans la transaction de
  décision, lié dans `kept/<sha256>.gz` (un même contenu n'est gardé qu'une fois) si la contribution est publiée
  (ligne `source_archive`, fournisseur `internal_snapshot`, statut `ok`, une par contenu tant que sa copie vit :
  une archive `expired` ne compte plus, et une copie gardée à nouveau reçoit sa propre ligne) ou mise en relecture
  (`contribution_evidence`, que la modération relit, §3.3.11). La copie de `staging/` est effacée à la fin de chaque tentative. Le
  dossier (`PAROLES_SNAPSHOT_DIR`) n'est jamais servi et est ignoré par git.
- **La purge** (`paroles ops purge`, chaque jour ; `adapters/db/retention.py`, `FileSnapshotStore.purge`) : dans une
  transaction, elle supprime la preuve des contributions closes sans publication (`auto_rejected`, `withdrawn` ;
  depuis S25, `rejected` six mois après la décision, le temps d'un recours, `APPEAL_WINDOW_MONTHS`) et toute autre
  preuve lue il y a plus de `PAROLES_SNAPSHOT_RETENTION_DAYS` (365 jours), et marque
  `expired` les archives `internal_snapshot` aussi vieilles (la ligne reste) ; puis, une fois validée, elle efface
  les fichiers de `staging/` laissés par une tentative interrompue et les copies de `kept/` qu'aucune ligne ne
  désigne, chacun après un jour. Garder de nouveau un contenu déjà gardé rajeunit son fichier : une décision pas
  encore validée ne perd jamais sa copie. Un contenu gardé récemment pour une autre source reste. Depuis S25, elle
  saute la preuve d'une contribution qu'une décision de modération tient (`FOR KEY SHARE … SKIP LOCKED`) : elle la
  reprend le lendemain.
- **Les échecs** : une erreur passagère de la lecture (`TryLater`) ou toute exception compte comme une tentative,
  dans une transaction qui reprend le même ordre : l'étape passe à `failed` avec un code fixe (celui de la lecture,
  ou `work_timeout`, `invalid_entry`, `conflict`, `storage_error`, `unexpected_error`), jamais le texte d'une
  exception ni une adresse. Les journaux (`paroles.worker`) ne portent que des identifiants, des numéros de
  tentative, des issues et des codes.
- **L'arrêt** : `SIGTERM` ou Ctrl+C arrêtent le worker une fois décidée la contribution en cours ; un worker tué
  laisse son étape `running`, reprise après le bail.

### 3.3.11 Modération des contributions retenues et des personnes proposées (S25, ADR-0036)

Une contribution que les vérifications retiennent (`awaiting_review`) attend une personne de la modération. Sur le
site : `/moderation` (la file) et `/moderation/contribution/[id]` ; dans l'API : les routes `/v1/moderation/…`
(§3.5) ; le code : `application/review_contributions.py`, `domain/review.py`, `api/moderation.py`.

```mermaid
sequenceDiagram
    participant M as Modérateur (site)
    participant A as API
    participant DB as Postgres
    participant C as Copie gardée
    M->>A: POST …/preview
    A->>DB: contribution, vérifications, preuve
    A->>C: lire la copie (empreinte SHA-256)
    A-->>M: contrôles relancés, mots à publier, attestations demandées (rien n'est écrit)
    M->>A: POST …/approval {faits, fondement, mots vus, attestations}
    A->>C: relire la copie (hors transaction)
    A->>DB: compte (users.hold), suppression ?, contribution (FOR UPDATE), preuve inchangée ?, verrous des recouvrements
    A->>DB: même décision ? prise de parole (EntryWriter), human_verified, moderation_action, audit, statut published
    A-->>M: 200 {statut, prise de parole, décision}
    A->>A: après validation : courriel au contributeur (notified_at)
```

- **Comptes** : comptes administrateurs de rôle `moderator` (`paroles admin add-moderator HANDLE` demande une
  adresse, chiffrée comme celle d'un compte), connectés par le même lien que les autres ; chaque connexion d'un
  compte de modération est inscrite au journal d'audit. Un compte administrateur ne contribue pas (403). Le rôle est
  relu dans la transaction de chaque décision (`users.get`, jamais verrouillé) : un compte qui l'a perdu ne décide
  plus rien (403).
- **La file** : les contributions `awaiting_review` d'`add_statement` proposées par un compte humain, les plus
  anciennes d'abord (curseur sur `(created_at, id)`, 50 au plus), avec les codes des contrôles qui les ont retenues
  et, depuis S25c, la marque `appealed` d'une contribution rouverte par un recours. Le compte de chaque section, et de
  ce que le site ne montre pas encore (demandes de droit de réponse, en ligne de
  commande), vient de `GET /v1/moderation/queue` (S25c, ci-dessous). La lecture d'un élément rend l'entrée telle qu'envoyée, chaque contrôle de sa dernière
  décision (avec ses détails : la modération les voit, pas le contributeur), les prises de parole qu'elle recouvre
  (texte et visibilité), la preuve (adresse finale, date, type de contenu) et les décisions déjà prises.
- **Relire** (`domain/review.py`, `approval_basis`) : les contrôles de texte sont relancés sur la **copie gardée**
  (`KeptCopies`, `SnapshotStore.read`), jamais sur la page du jour. Ce qu'une approbation publierait : les caractères
  de la page quand les mots y sont (`found_text`) ; ceux du contributeur pour un son, une vidéo ou une copie qui ne
  peut pas les montrer (`paywalled`, `unreadable`, `no_text`, `not_found_partial_page`, `outside_article`), avec
  les attestations `read_at_source` et `persons_words` (aucun contrôle ne les a lus) ; l'attestation `persons_words`
  pour des mots hors guillemets, des mots qu'un tweet
  cite, ou le tweet d'un compte non vérifié. Sinon un refus d'une liste fermée (`ApprovalRefusal`, dans le
  contrat) : `removed_legal`, `moderated`, `refused_check`, `unreachable`, `no_copy`, `copy_gone` (gardée, mais
  plus lisible : purgée depuis, dossier des copies absent ou autre que celui du worker, restauration sans les copies),
  `try_again`, `contradicted`, `not_the_persons_words`, `words_differ`. La règle lit **toutes** les raisons du contrôle des mots : son code (la
  première, dans un ordre fixe) et les autres (`details.also`, `also` de la relecture). Des mots coupés (`elided`)
  et hors guillemets demandent `persons_words` ; coupés et à cheval sur deux citations sont refusés. La file et la
  page de la contribution montrent toutes ces raisons.
- **Approuver** : les deux motifs, les mots que la relecture a montrés (`expected_text`) et les attestations
  demandées (422 sinon). Après les verrous, la preuve est relue : partie ou changée, 409 (`CopyMissingError`) ; des
  mots qui ne sont plus ceux montrés, 409 (`ChangedSincePreviewError`). La prise de parole est écrite par
  l'`EntryWriter` comme celle du worker (`publish_contributed`, révision « approved by the moderation »), au niveau
  `human_verified`, et sa copie devient une archive `internal_snapshot` (`archive_copy`).
- **Refuser** : les deux motifs ; aucune relecture. La contribution d'un compte supprimé depuis ne peut qu'être
  refusée (approbation : 409), et sa décision n'est dite à personne.
- **Trace** : chaque décision écrit, dans la transaction qui change le statut, une `moderation_action` (cible
  `contribution`, type `approve` ou `reject`, faits, fondement, attestations, `automated` faux, `sent_to_author`
  vrai sauf pour un compte supprimé) et un événement d'audit `moderation.approve` ou `moderation.reject` (détails :
  l'identifiant de la décision seulement). Le journal dit `moderation_decided` (décision, contribution, issue),
  jamais un texte.
- **Verrous** (ADR-0033 point 8) : le compte du contributeur (`users.hold`), sa suppression relue, la contribution
  (`FOR UPDATE`), puis les verrous consultatifs des recouvrements (`decision_locks`, comme le worker). Une décision
  attend la suppression du compte, ou l'inverse : jamais les deux à la fois.
- **Dire la décision** (`application/notify_decisions.py`) : après la validation, un courriel au contributeur
  (`decision_mail` : la décision, les faits, le fondement, prise par une personne, où contester, le recours
  extrajudiciaire ou au juge), puis `notified_at`. Un envoi qui échoue laisse `notified_at` vide et le journal dit
  `decision_not_told` ; `paroles moderation notify-pending`, dans la tâche quotidienne, renvoie ce qui n'est pas
  parti (jamais pour un compte supprimé ou sans adresse). Le contributeur lit aussi la décision sur la page de sa
  contribution (`decision` : type, faits s'ils lui ont été écrits, fondement, date, `automated`).
- **Les personnes proposées** (S25b, `application/decide_persons.py`) : les `add_person` d'un compte humain au
  statut `submitted`, dans leur liste (`/moderation`, `GET /v1/moderation/persons`) et sur leur page
  (`/moderation/personne/[id]`). **Lire l'élément** (`…/preview`) : l'élément Wikidata que le modérateur nomme
  (prérempli avec celui du contributeur) est lu au moment de décider : libellés, être humain (P31 = Q5,
  `DirectoryPerson.is_human`), pays, partis et fonctions, référence de l'Assemblée qu'une acceptation garderait et
  la personne du site qui la porte déjà, la personne du site qui porte déjà l'élément ; rien n'est écrit.
  L'API lit Wikidata elle-même (`api/deps.py`, `build_directory` : sans cache disque, deux essais, dix secondes ;
  injoignable : 503). **Accepter** (`…/acceptance`, `{facts, ground, wikidata_qid, display_name, kind,
  an_actor_ref}`, la référence lue) relit
  l'élément hors transaction, puis sous les verrous (compte, suppression relue, proposition, puis le verrou
  consultatif des écritures de personnes, `PERSON_WRITES`) écrit la personne par le constructeur de `registry sync`
  (`application/registry.py`, `directory_person`) : couche `community`, base `moderator_decision`, statut `active`,
  nom affiché pris parmi les libellés de l'élément, sans `match_aliases` ni compte X vérifié. Refus en mots fixes
  (`PersonRefusal`, 422) : `not_in_wikidata`, `not_a_human`, `not_a_wikidata_label` ; un élément déjà porté par une
  personne active : 409 `known` avec `existing_id` ; une ligne proposée ou refusée de cet élément est reprise (même
  identifiant). La révision de la personne a pour auteur le modérateur et pointe vers la proposition
  (`revision.contribution_id`) : `PersonRepository.written_by` retrouve par elle la personne écrite (courriel, page de
  la contribution). **Refuser** n'écrit rien dans `person`. La trace, les verrous et le courriel sont ceux d'une
  contribution retenue (« la personne que vous avez proposée est ajoutée au site », avec le lien `/personne/{id}`).
- **Le verrou des écritures de personnes** (`application/registry.py`, `PERSON_WRITES`, clé `person-writes`) : une
  acceptation le prend après la proposition ; `registry sync` le prend une fois, avant de lire une personne. Deux
  acceptations, ou une acceptation et une synchronisation, se suivent donc, et la seconde trouve la personne que la
  première a écrite, par son élément comme par sa référence de l'Assemblée (une acceptation répond 409 `known` ou
  `an_reference_taken` ; la synchronisation adopte la personne de son élément). Une seule clé plutôt qu'une par
  élément : les écritures de personnes sont rares, et la référence est un second identifiant unique.
  `registry sync` laisse une personne acceptée ; une entrée de `persons.yaml` pour son élément l'adopte ensuite.
- **La référence de l'Assemblée est gardée** : comme `registry sync`, l'acceptation reprend la référence de l'élément
  à l'Assemblée nationale (P4123, quand Wikidata en donne une seule) dans `an_actor_ref`. `paroles adapt an` attribue
  alors à la personne ses interventions par cet identifiant officiel, et ne garde pas une intervention que le compte
  rendu nomme autrement que par l'un de ses noms d'attribution (`Person.is_named`, `attribution_names()` : pour une
  personne acceptée, le nom affiché, choisi parmi les libellés de l'élément). La lecture de l'élément la montre
  (`an_actor_ref`, `kept_reference` : la seule que l'élément donne, aucune s'il en donne plusieurs), avec ce qu'elle
  fait et un lien vers la page de l'Assemblée pour cette référence (l'URL de P4123 dans Wikidata) : c'est là que le
  modérateur vérifie qu'elle est celle de la personne, pas sur l'élément d'où elle vient. L'acceptation envoie la
  référence lue ; si celle que Wikidata donne au moment d'accepter n'est plus celle-là (une autre, aucune ou
  plusieurs), rien n'est écrit (409 `item_changed` sur
  `an_actor_ref` : relire l'élément). Une référence, une personne (`check_reference`, sous le verrou) : la lecture
  nomme la personne du site qui la porte déjà (`reference_known` ; le site n'offre alors pas l'acceptation) ; si une
  autre personne la porte au moment d'accepter, l'acceptation répond 409 `an_reference_taken` sur `wikidata_qid`,
  avec `existing_id` quand le site montre cette personne, et n'écrit rien ; `registry sync` échoue tout entier en
  nommant les deux éléments et la référence (le mainteneur décide lequel est celui de la personne). Quand Wikidata
  déplace une référence d'un élément du registre à un autre (une erreur corrigée), la synchronisation écrit d'abord
  celui qui la cède, le long d'une chaîne aussi (`_write_order`) : l'index unique tient à chaque écriture, quel que
  soit l'ordre de `persons.yaml` ; seul un cycle échoue (deux éléments qui échangent leurs références, ou plus qui se
  les passent en rond), nommé. Toute autre écriture que la base
  refuse encore est une faute du site : une 500, signalée, jamais un 409 qui ferait relire la proposition.
- **Le profil public** (S25b) : `POST /v1/account/profile` `{public_profile}` (case de « Mon compte ») le montre ou
  le masque ; masqué, `GET /v1/users/{handle}` répond le même 404 qu'un pseudonyme inconnu. Un compte de modération
  n'en a pas (403). Audit `app_user.profile_changed` (détails : la valeur seulement). Une prise de parole, sa carte
  dans une recherche et sa ligne de chronologie disent `contributor_profile` : le site ne lie le pseudonyme à
  `/contributeur/{handle}` que si cette page existe (le compte d'une personne, public ou supprimé :
  `AppUser.profile_shown`, la règle de la page elle-même) ; sinon il le nomme sans lien.
- **Le recours** (S25c, `domain/appeal.py`, `application/contributions.py`, `application/appeals.py`) : le
  contributeur conteste une décision prise par une personne, **une fois par décision**, depuis la page de sa
  contribution (`POST /v1/contributions/{id}/appeal` `{decision_id, explanation}`, 2 000 caractères au plus). Seuls
  le refus d'une contribution (ou d'une personne proposée) et le masquage d'un propos publié se contestent sur le site
  (`APPEALABLE`) ; un retrait pour raison légale, un refus automatique ou une décision qui répond à un recours ne se
  contestent pas (mots fixes `AppealRefusal` : `not_appealable`, `too_late`, `already_appealed`, `final`,
  `changed`, 409). Le dernier jour est le jour UTC six mois après la décision (`last_day`, ramené à la fin d'un mois
  court ; `APPEAL_WINDOW_MONTHS`), et le recours est reçu jusqu'à la fin de ce jour ; la page et le courriel donnent
  cette date. La page envoie la décision qu'elle montre : une autre prise entre-temps, 409 `changed`. Verrous : le
  compte, la contribution, puis la décision en vigueur relue. Un recours rouvre l'élément : une contribution refusée
  repasse en `awaiting_review` (une personne proposée en `submitted`) et revient dans la file, marquée ; un propos
  masqué reste masqué et va dans la liste des recours (`/moderation`, `/moderation/recours/[id]`,
  `GET /v1/moderation/appeals`, `application/appeal_desk.py`). La réponse est une décision comme les autres :
  approuver ou accepter **renverse** le refus, refuser le **maintient** ; pour un propos, `POST …/appeals/{id}/decision`
  `{answer: reverse | uphold, facts, ground}` le rétablit (`restore`) ou le maintient (`uphold`, sans révision). Elle
  est définitive sur le site (`final`). Un retrait pour raison légale pris pendant le recours d'un masquage le clôt
  (maintenu). Le recours ouvert ne lève pas le refus pour le niveau du contributeur ; maintenu, il ne relance pas les
  90 jours ; renversé, il lève le refus. Le contributeur ne peut pas retirer un élément rouvert (409) ; la suppression
  du compte retire ses recours ouverts (`appeal.withdrawn`). Audit `appeal.received`, `appeal.reversed`,
  `appeal.upheld` : des identifiants seulement. L'explication n'est jamais journalisée, ni dans l'audit, ni dans une
  erreur ; les modérateurs la lisent par un GET jamais mis en cache.
- **Les décisions sur un propos** (`application/moderate_statement.py`, `ModerateStatement`) : un seul cas d'usage
  pour le site (`decide`) et la ligne de commande (`run`) : masquer, rétablir, retirer pour raison légale, maintenir.
  Ordre des verrous : le compte du contributeur d'un propos communautaire (quand c'est le compte d'une personne), le
  recours ouvert de sa contribution, la prise de parole, puis **tous** les signalements ouverts du propos en une
  requête (`ORDER BY id FOR UPDATE`) ; la ligne de la contribution n'est pas verrouillée. Un
  masquage ou un retrait pour raison légale **clôt tous ces signalements** ; un propos masqué ne peut plus être
  signalé (`SendReport` lit le propos `FOR KEY SHARE`, public seulement). Les faits sont écrits pour le contributeur
  (`sent_to_author`) quand le propos est celui d'un compte de personne. Des motifs qui contiennent le nom ou l'adresse
  de l'auteur d'un signalement clos sont refusés (422 en mots fixes, jamais renvoyés). Un rétablissement après un
  recours rattache à sa décision les signalements que le masquage avait clos (`decision_sent_at` vidé) : leurs auteurs
  apprennent le rétablissement. Le journal dit `moderation_decided` (identifiants), pour le site comme pour la
  commande.
- **Les signalements sur le site** (`application/report_desk.py`, `ReportDesk`) : `/moderation/signalements` (les
  signalements ouverts, catégories prioritaires d'abord, puis les plus anciens ; ni nom, ni adresse, ni explication)
  et `/moderation/signalement/[id]`. La page ne montre rien du signalement tant que le modérateur ne l'a pas **lu**
  (`POST …/reports/{id}/reading` : le signalement passe `in_review`, l'audit dit `report.identity_read`) :
  l'explication, le nom de son auteur, s'il a donné une adresse (jamais l'adresse), le propos et le passage visés, les
  décisions déjà prises et les autres signalements ouverts du propos. Décider : masquer ou retirer pour raison légale
  (`POST …/action`, par `ModerateStatement`) ou rejeter (`POST …/rejection`, `application/reject_report.py`) : le
  rejet est une décision (`moderation_action` `reject_report`, cible `report` ; audit `moderation.reject_report`,
  identifiants seulement ; `report.rejected` n'est plus écrit).
- **Dire la décision à l'auteur d'un signalement** (`DecisionNotifier.tell_notifier`, `report_decision_mail`) :
  après la validation, à l'adresse qu'il a donnée : « Suite donnée à votre signalement (référence …) », la décision en
  mots fixes, son fondement, prise par une personne, comment la contester (`/contact-dsa#contester`), le recours
  extrajudiciaire ou au juge ; jamais les faits, les mots du propos ni le contributeur. Puis `decision_sent_at` et
  l'audit `report.decision_sent`. `moderation notify-pending` renvoie aussi ces courriels. Le contributeur d'un propos
  communautaire reçoit la décision sur ce propos (avec le lien de sa contribution) comme une décision sur sa
  contribution.
- **Les retours sur un classement** (`application/feedback_desk.py`, `FeedbackDesk`) : `/moderation/retours`
  (`GET /v1/moderation/feedback?outcome=`) montre chaque retour avec le passage, le classement affiché et sa méthode
  (`engine`, `engine_version`, `prompt_version`), le classement proposé, le commentaire et, tant que la recherche est
  gardée, l'hypothèse. Le modérateur le relit **une fois** (`POST …/feedback/{id}/review` `{outcome}`) : `kept` (gardé
  pour l'évaluation) ou `dismissed` (sans suite), qui efface aussitôt le commentaire (fonction du propriétaire
  `erase_feedback_comment`, audit `feedback.comment_erased`). Ni `moderation_action` ni courriel : le lecteur est
  anonyme. Un retour gardé peut donner un cas d'évaluation : son passage et un classement corrigé, jamais le
  commentaire (`docs/07-evaluation.md`).
- **La page d'accueil de la modération** (`application/moderation_desk.py`, `GET /v1/moderation/queue`) : le nombre de
  ce qui attend dans chaque section (contributions retenues, personnes proposées, recours sur des propos,
  signalements ouverts et prioritaires, retours non relus, éléments d'import retenus, demandes de réponse), sans
  donnée personnelle, sans le registre ni Wikidata. Chaque section de `/moderation` se charge et échoue seule.
- **Les éléments retenus d'un import** (S35b, ADR-0041 ; `application/review_imports.py`, `domain/held_entries.py`,
  `api/import_desk.py`, page `/moderation/import/[id]`) : une contribution d'un robot en `awaiting_review`. Trois sortes :
  une nouvelle prise de parole (écrite `hidden_pending`), une correction, un changement de la source seule. La fiche
  montre l'avant et l'après, et combien de propos publics partagent la source.
  - **Approuver** écrit ce que dit l'entrée, par l'`EntryWriter`, au nom du robot : les mots passent en
    `human_verified` après les deux attestations ; un propos masqué prend sa correction et reste masqué ; un changement
    de source laisse les propos tels quels, sans attestation. `seen`, l'empreinte de ce qui a été lu, refuse
    l'approbation si le propos ou sa source a changé (409).
  - **Refuser** ne publie rien : une prise de parole jamais publique passe au niveau `rejected` et reste
    `hidden_pending`. L'import suivant (`application/held_entries.py`) laisse de côté la même entrée, quel que soit
    son éditeur.
  - **Verrous**, dans cet ordre : compte du robot (que l'import tient aussi, lot par lot), contribution, porte des
    décisions en partage, verrous de la décision, prise de parole. Ni courriel ni recours.
- **Réponses 503** : les bureaux des recours, des signalements, des retours et des comptes répondent 503 sans clé
  des adresses (`PAROLES_PII_KEY`) et n'ont besoin ni du registre ni de Wikidata ; la file des contributions retenues
  garde son 503 sans registre.

## 3.4 Modèle de données

> Notation : PK = clé primaire, FK = clé étrangère. Identifiants en `uuid` v7 (triables dans le temps). Tous les horodatages en `timestamptz` UTC. Les tables marquées 🕓 sont **versionnées** (voir §3.4.9).
>
> **Ce schéma est indicatif ; le fichier `backend/src/paroles/adapters/db/models.py` fait foi.** Écarts de détail avec les extraits ci-dessous : les nombres notés `real` sont stockés en `double precision` (une valeur relue est égale à la valeur écrite) ; les invariants du domaine sont repris en contraintes `CHECK` (texte non vide, ratios entre 0 et 1, URL `http(s)` pour une source, préfixe `bot:` réservé aux robots, cible obligatoire pour une correction…) ; chaque clé étrangère a un index ; rien n'est supprimé en cascade, sauf `stance_judgment` avec son passage, `claim_summary` et `claim_stream_opening` avec leur recherche (`ON DELETE CASCADE`).
>
> **Identifiants** : valeur par défaut `uuidv7()` de PostgreSQL 18 sur les colonnes PK ; `domain/ids.py` fournit un petit générateur testé pour les identifiants créés avant l'insertion (Python 3.13 n'a pas `uuid.uuid7()`, arrivé en 3.14). Pas de dépendance supplémentaire.
>
> **Énumérations** : les types notés `xxx_kind`, `xxx_status`, etc. sont des colonnes `text` avec une contrainte `CHECK`, générée à partir des `StrEnum` du domaine. Pas de type `ENUM` natif PostgreSQL : on ne peut pas en retirer une valeur, et une valeur ajoutée n'est pas utilisable dans la même transaction, alors que ce vocabulaire évolue encore.

### 3.4.1 Personnes et éditeurs

```sql
person 🕓 (
  id uuid PK,
  wikidata_qid text UNIQUE,               -- ex. Q12345 ; source d'autorité. NULL seulement si status = 'proposed' (§3.7.2) :
                                          -- CHECK (wikidata_qid IS NOT NULL OR status = 'proposed')
  display_name text NOT NULL,
  search_aliases text[] NOT NULL DEFAULT '{}',  -- autres noms selon Wikidata, non filtrés : recherche seulement
  match_aliases text[] NOT NULL DEFAULT '{}',   -- autres noms vérifiés à la main (persons.yaml) : attribution
  x_accounts text[] NOT NULL DEFAULT '{}',      -- comptes X vérifiés par le mainteneur (persons.yaml), sans @ :
                                                -- les seuls qui font d'un tweet celui de la personne (migration 0037)
  x_accounts_wikidata text[] NOT NULL DEFAULT '{}', -- comptes X selon Wikidata (P2002, meilleur rang, sans date de
                                                -- fin), moins `x_accounts_excluded` de persons.yaml : montrés, jamais crus
  an_actor_ref text UNIQUE,               -- identifiant AN « PAxxxx »
  senat_ref text UNIQUE,
  kind person_kind NOT NULL,              -- politician | scientist | intellectual | other
  is_in_mvp_scope boolean NOT NULL DEFAULT false,
  created_at, updated_at
)
person_affiliation (                     -- partis et fonctions, bornés dans le temps quand les dates sont connues
  id uuid PK, person_id FK, org_wikidata_qid text, org_label text,
  role text,                              -- 'member' : org = le parti (Wikidata P102) ; 'position' : org = la fonction (P39)
  start_date date, end_date date,
  start_precision date_precision,         -- day | month | year ; présent si et seulement si la date l'est (CHECK)
  end_precision date_precision,
  source text DEFAULT 'wikidata'          -- 'wikidata' | 'registry' (complément manuel, champ `overrides` de persons.yaml)
)
-- Les affiliations font partie de la personne : elles figurent dans chaque instantané `revision` de `person`,
-- et un changement d'affiliation écrit une révision de la personne. Les lignes de `person_affiliation` ne sont
-- qu'une projection de l'état courant, remplacée quand l'ensemble change (d'où le droit DELETE, migration 0004).
-- Précision des dates (migration 0005) : Wikidata renvoie une date connue à l'année près sous la forme du 1er janvier.
-- Chaque date est donc enregistrée avec sa précision (wikibase:timePrecision : 11 jour, 10 mois, 9 année) et ramenée
-- au premier jour de la période connue. Une date plus vague que l'année (décennie, siècle) n'est pas enregistrée.
-- On n'affiche jamais `start_date` ou `end_date` directement : `PersonAffiliation.start_display()` / `end_display()`
-- (`domain/dates.py`) rendent « 2016 », « 2016-04 » ou « 2016-04-01 », et c'est cette forme que l'API renverra.
-- L'ordre début/fin n'est pas contrôlé. Les lignes importées avant la migration ont reçu la précision `year`
-- (la plus prudente) jusqu'à la synchronisation suivante.
--
-- Deux sortes d'alias (migration 0006), à ne jamais confondre :
--   `search_aliases` : libellés et alias de Wikidata, tels quels (surnoms, fautes d'orthographe compris). Ils aident
--                      un visiteur à trouver une personne et ne servent à rien d'autre ; on ne les affiche pas comme noms.
--   `match_aliases`  : noms vérifiés par un mainteneur (`overrides.match_aliases` de persons.yaml).
-- RÈGLE : l'attribution automatique d'un propos à une personne ne peut s'appuyer que sur `display_name`, `match_aliases`
-- et les identifiants officiels (`an_actor_ref`, `senat_ref`). Le code passe par `Person.attribution_names()`.
-- De même pour X (ADR-0034, point 15) : seul un compte de `x_accounts` fait d'un tweet celui de la personne ;
-- `paroles registry sync` écrit les deux listes (une révision de la personne) et dit les comptes ajoutés et retirés.
-- Les instantanés `revision` écrits avant ces migrations gardent leur forme d'origine (clé `aliases`, pas de
-- précision) : l'historique n'est jamais réécrit, tout code qui relit d'anciens instantanés accepte les deux formes.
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
  published_at_precision text,            -- day | month | year, présent ssi published_at (migration 0008)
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
  storage_key text,                       -- clé de la copie privée (interne : kept/<sha256>.gz, S21)
  sha256 text, captured_at timestamptz, status archive_status   -- pending | ok | failed | expired
)                                         -- expired : copie privée effacée après sa durée de conservation,
                                          -- la ligne reste (S21, migration 0035, ADR-0034 point 9)
transcript (
  id uuid PK, source_id FK, engine text, engine_version text,
  diarization_engine text, diarization_engine_version text,
  created_at, raw jsonb                   -- réponse brute (traçabilité)
)
transcript_segment (
  id uuid PK, transcript_id FK, ordinal int, speaker_label text,
  start_ms int, end_ms int, text text
)
speaker_attribution 🕓 (
  id uuid PK, transcript_id FK, speaker_label text, person_id FK NULL,
  role speaker_role,                      -- subject | interviewer | other_guest | unknown
  method text,                            -- text_cues | voiceprint | metadata | manual
  engine text, engine_version text, prompt_version text,  -- obligatoires quand la méthode est un modèle
                                          -- (text_cues, voiceprint)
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
  text_sha256 text NOT NULL,              -- empreinte du texte, calculée par l'application (migration 0008)
  source_record_id text,                  -- identifiant de l'enregistrement d'origine dans la source
                                          -- UNIQUE (source_id, source_record_id) si présent, sinon
                                          -- UNIQUE (source_id, text_sha256) : réimport sans doublon (docs/11 §11.5)
  char_start int, char_end int,           -- position dans le texte source (texte)
  start_ms int, end_ms int,               -- position dans le média (audio/vidéo)
  spoken_at timestamptz,                  -- date de la prise de parole (≠ date de publication)
  spoken_at_precision text,               -- day | month | year, présent ssi spoken_at ; afficher via spoken_display()
  is_direct_quote boolean NOT NULL DEFAULT true,  -- CHECK (is_direct_quote) au MVP
  attribution_confidence real,
  verification_level verification_level NOT NULL, -- official | auto_verified | quote_found_unrated_source | unverifiable
                                                   -- | human_verified | sample_checked (S37 : un lot accepté) | pending | rejected
  visibility visibility NOT NULL,         -- public | hidden_pending | hidden_moderated | removed_legal
  contribution_id FK contribution NOT NULL,  -- d'où elle vient (y compris l'import par robot)
  contributor_id FK app_user,             -- dénormalisé depuis la contribution ; obligatoire si layer = community
                                          -- (« Ajoutée par @pseudo », retrait en masse des contributions d'un compte)
  current_revision int NOT NULL DEFAULT 1
)
context_turn (                            -- tours d'autres locuteurs (questions, interruptions) qui donnent le contexte
  id uuid PK, source_id FK, ordinal int, speaker_raw text, person_id FK NULL,
  role speaker_role, text text, char_start int, char_end int, start_ms int, end_ms int
)
passage (
  id uuid PK, statement_id FK, ordinal int,
  text text NOT NULL, char_start int, char_end int,  -- tranche exacte de statement.text (S06)
  start_ms int, end_ms int,               -- copies de la prise de parole, tenues à jour par son dépôt
  prev_passage_id uuid, next_passage_id uuid,
  segmenter_version text NOT NULL,        -- règles qui ont coupé ce passage (migration 0010, ADR-0012) ;
                                          -- '0' pour les passages antérieurs ; paroles segment refait les anciens
  tsv tsvector,                           -- GIN ; colonne générée : configuration `paroles_fr` si language = 'fr'
                                          -- ou 'fr-…', `simple` sinon (en attendant les autres langues)
  embedding halfvec(1024),                -- HNSW (m=16, ef_construction=64, cosinus) ; seuls les passages publics en ont un
  embedding_model text FK embedding_index(model_id),  -- le modèle du vecteur, forcément celui de l'index (S07)
  -- Copies des valeurs de la prise de parole, pour filtrer la recherche sans jointure :
  person_id uuid NOT NULL,
  layer data_layer NOT NULL,              -- curated | community
  verification_level verification_level NOT NULL,  -- la recherche par défaut ajoute verification_level <> 'unverifiable'
                                          -- (levé par l'option « Inclure les non vérifiées »)
  visibility visibility NOT NULL,
  is_searchable boolean,                  -- colonne générée : visibility = 'public' AND verification_level <> 'unverifiable' (migration 0007) ;
                                          -- filtre de la recherche par défaut et des listes ; l'option « Inclure les non vérifiées » filtre sur visibility = 'public'
  spoken_at timestamptz,                  -- copie tenue à jour par le dépôt de statement
  FOREIGN KEY (statement_id, person_id, layer, verification_level, visibility)
    REFERENCES statement (id, person_id, layer, verification_level, visibility) ON UPDATE CASCADE,
                                          -- PostgreSQL propage toute modification de la prise de parole à ses passages
                                          -- et refuse une copie divergente : masquer une prise de parole masque ses
                                          -- passages dans la même instruction (clé étrangère, pas un déclencheur).
  UNIQUE (statement_id, ordinal),
  CHECK ((embedding IS NULL) = (embedding_model IS NULL))  -- un vecteur nomme toujours son modèle
)
embedding_index (                         -- l'index de vecteurs des passages (S07, ADR-0013) : au plus une ligne
  id smallint PK DEFAULT 1 CHECK (id = 1),
  model_id text UNIQUE NOT NULL,          -- « dépôt@révision » du modèle dont les vecteurs remplissent passage.embedding ;
                                          -- la clé étrangère de passage refuse tout autre modèle, et refuse de changer
                                          -- de modèle tant qu'un vecteur de l'ancien reste : on efface d'abord les vecteurs
  created_at timestamptz
)
topic (id uuid PK, slug text UNIQUE, label_fr text, definition_fr text, parent_id uuid NULL, taxonomy_version text)
passage_topic (passage_id FK ON DELETE CASCADE, topic_id FK, score real,
               method_version text FK → topic_method,   -- la méthode qui a donné l'étiquette (migration 0021)
               arbitrated bool,                          -- vrai si l'arbitre a tranché
               PRIMARY KEY (passage_id, topic_id))
                                          -- l'étiquette part avec son passage (migration 0019)
topic_method (version text PK,            -- `centroid-<empreinte des paramètres>`, écrite une fois (migration 0021)
              taxonomy_version text, embedding_model text, threshold real, margin real,
              arbiter_engine text NULL, arbiter_engine_version text NULL, arbiter_prompt_version text NULL,
              created_at timestamptz)
-- passage.topics_examined_by text NULL FK → topic_method : la dernière méthode qui a examiné le passage,
--   qu'il ait reçu un thème ou non (reprise de `paroles topics assign`)
```

### 3.4.4 Recherche et classification (cache, traçabilité)

```sql
claim_query (                             -- une recherche ; l'identifiant (UUID v4) est le lien de partage
  id uuid PK, person_id FK, hypothesis_raw text, hypothesis_norm text,
  hypothesis_hash text, method_version jsonb, created_at,
  filters jsonb,                          -- filtres de la recherche (S11, migration 0015)
  passage_ids uuid[],                     -- ses meilleurs passages, dans l'ordre (sans clé étrangère :
                                          -- un passage redécoupé y devient « manquant »)
  client_fingerprint_hash text            -- HMAC de l'adresse (limitation de débit), conservé 30 jours ;
                                          -- index (client_fingerprint_hash, created_at)
)
claim_stream_opening (                    -- une ouverture du flux d'une recherche (R07, migration 0016)
  id uuid PK,                             -- UUID v7 : la plus petite d'une recherche est sa première ouverture
  claim_query_id FK ON DELETE CASCADE,    -- supprimée avec sa recherche, jamais seule
  client_fingerprint_hash text,           -- HMAC de l'adresse de qui l'ouvre ; même conservation (30 jours)
  created_at                              -- index (client_fingerprint_hash, created_at)
)                                         -- notée seulement s'il reste des passages à classer ;
                                          -- paroles_app : SELECT, INSERT seulement
stance_judgment (
  id uuid PK, passage_id FK ON DELETE CASCADE,  -- refaire les passages efface leurs jugements (migration 0013)
  hypothesis_hash text,                   -- empreinte de l'hypothèse normalisée (domain/hypothesis.py)
  label stance_label,                     -- supports | contradicts | nuanced | off_topic
  flags text[],                           -- reported_speech, irony_suspected, conditional, question, negation_scope
  confidence real, evidence_char_start int, evidence_char_end int,
  engine text, engine_version text, prompt_version text, created_at,
  UNIQUE (passage_id, hypothesis_hash, engine, engine_version, prompt_version)
)
claim_summary (                          -- synthèse d'une recherche (ADR-0010)
  id uuid PK, claim_query_id FK ON DELETE CASCADE,  -- purgée avec sa recherche (retention.md)
  sentences jsonb,                        -- [{text, passage_ids[]}]
  passage_ids uuid[],                     -- passages fournis au LLM, dans l'ordre
  engine text, engine_version text, prompt_version text, created_at,
  summary_key text,                       -- hypothèse, passages, étiquettes et rédacteur : une recherche
                                          -- identique en reçoit une copie (indexée) ; UNIQUE (claim_query_id)
)                                         -- paroles_app : SELECT, INSERT seulement
stance_feedback (                         -- « Ce classement me semble faux »
  id uuid PK, stance_judgment_id FK, suggested_label stance_label, comment text, created_at, user_id NULL
)                                         -- created_at indexée (purge après 12 mois, migration 0020) ;
                                          -- paroles_app : SELECT, INSERT seulement ; le commentaire d'un retour
                                          -- classé sans suite est effacé par la fonction du propriétaire
                                          -- erase_feedback_comment (SECURITY DEFINER, S25c, 0039)
stance_feedback_review (                  -- la relecture d'un retour par la modération, une fois (S25c, 0039)
  feedback_id PK FK stance_feedback ON DELETE CASCADE,
  outcome text,                           -- kept | dismissed (le commentaire est alors effacé)
  reviewed_by FK app_user, reviewed_at
)                                         -- paroles_app : SELECT, INSERT seulement
llm_usage (                               -- une ligne par appel payé à un LLM (S10, migration 0014)
  id uuid PK, purpose text,               -- stance | summary (S11)
  engine text, engine_version text, prompt_version text,
  input_tokens int, output_tokens int, attempts int,
  cost_eur numeric(12,8),                 -- ≥ 0 ; la dépense du mois est sa somme depuis le 1er (UTC)
  outcome text,                           -- ok | invalid_output | failed
  created_at                              -- indexée (dépense du mois)
)
```

`llm_usage` ne contient ni l'hypothèse, ni le passage, ni l'utilisateur : rien de personnel, donc aucune purge à prévoir (`docs/legal/retention.md`). Un run d'évaluation (`paroles eval stance`) n'y écrit pas. Données dérivées d'un passage : quand un redécoupage le supprime, ses étiquettes de position (`stance_judgment`, migration 0013) et de thème (`passage_topic`) partent avec lui, et les retours (`stance_feedback`) partent avec l'étiquette qu'ils visent (migration 0019, R16) : aucune clé étrangère n'arrête plus un redécoupage. Une clé ajoutée plus tard sans règle de suppression arrêterait le redécoupage sur une `ConflictError` qui nomme la contrainte, jamais sur une erreur brute de la base. Le test de dérive compare aussi, en plus d'Alembic, la définition de chaque index (clause `WHERE` des index partiels comprise) et de chaque contrainte (`pg_get_indexdef`, `pg_get_constraintdef`) entre les migrations et les modèles.

### 3.4.5 Contributions et vérifications (créées dès le MVP, utilisées par le robot d'import)

```sql
contribution (
  id uuid PK, contributor_id FK app_user,  -- le robot d'import est un app_user de kind=bot
  kind contribution_kind,                 -- add_person | add_source | add_statement | correct_statement | fix_attribution | add_context
                                          -- | import_batch (S37 : un fichier d'entrées envoyé sur le site, un lot)
                                          -- add_person : aussi utilisé par `registry sync` (contribution du robot)
  payload jsonb NOT NULL,                 -- validé par un schéma Pydantic versionné (payload_schema_version) ;
                                          -- add_statement : une entrée paroles.statement/1 (import, S20)
                                          -- import_batch : {format: paroles.import_batch/1, licence, entries[{line, entry}],
                                          --   skipped[]} : les entrées validées du fichier, jamais le fichier
  payload_schema_version int,
  status contribution_status,             -- voir la machine à états §3.6
  target_type text, target_id uuid,       -- pour les corrections
  created_at, decided_at, decision_reason text,
  batch_id uuid NULL FK contribution      -- S37 : le lot avec lequel un modérateur a accepté ce propos ;
                                          -- seul un add_statement en nomme un (CHECK batch_of_a_statement)
)
-- index (contributor_id, created_at, id) : les contributions d'un compte et son quota (migration 0033)
-- index partiel (batch_id) WHERE batch_id IS NOT NULL : les propos d'un lot (migration 0040)
-- la file du vérificateur (S21) lit les contributions qui attendent par l'index de status (migration 0001) ;
-- son ordre se calcule depuis leurs étapes (pipeline_step), qu'aucun index ne sert
-- le rôle applicatif ne modifie que status, decided_at et decision_reason : ce qui a été envoyé ne change jamais
verification_check (
  id uuid PK, contribution_id FK,
  kind check_kind,                        -- url_reachable | text_match | asr_match | archive_created
                                          -- | duplicate | publisher_allowlist | speaker_identity | schema_valid
                                          -- | public_figure (échoue pour une personne privée)
  result check_result,                    -- pass | fail | needs_review | error
  score real, details jsonb, engine text, engine_version text, created_at
)
-- écrit une fois : le rôle applicatif ne le modifie ni ne le supprime (migration 0034, ADR-0034)
contribution_evidence (                   -- S21 : la preuve d'une contribution envoyée en relecture (ADR-0034, 8 et 9)
  contribution_id uuid PK FK contribution,
  storage_key text NOT NULL,              -- où la copie de la page est gardée (kept/<sha256>.gz), jamais servie
  sha256 text NOT NULL,                   -- empreinte de la copie, 64 chiffres hexadécimaux
  final_url text NOT NULL,                -- l'adresse où la page a été lue, après les redirections (http ou https)
  captured_at timestamptz NOT NULL,       -- quand elle a été lue
  content_type text                       -- l'en-tête Content-Type reçu, avec son jeu de caractères (1 à 255
                                          -- caractères ; application/json pour la réponse d'oEmbed d'un tweet) :
                                          -- S25 relit la copie comme la file l'a lue ; NULL avant la migration 0036
)
-- écrite une fois par la décision ; le rôle applicatif la lit, l'ajoute et la supprime (la purge, avec son
-- fichier), jamais ne la modifie (migration 0035) ; S25 relance les contrôles sur cette copie
batch_sample (                            -- S37 : l'échantillon d'un lot (ADR-0037)
  batch_id uuid PK FK contribution,
  seed text NOT NULL,                     -- la graine du tirage, non vide
  lines int[] NOT NULL,                   -- les lignes tirées (au moins une) : les k plus petits sha256(graine:ligne)
  drawn_at timestamptz NOT NULL           -- tiré par le worker à la première prise du lot
)
-- écrit une fois, jamais modifié ni supprimé par le rôle applicatif (migration 0040) ; jamais dans la charge du
-- lot, jamais exporté, jamais montré à celui qui l'a envoyé : le connaître permettrait de n'y mettre que de bonnes lignes
```

### 3.4.6 Utilisateurs, votes et réputation (V2/V3 ; tables créées au MVP)

```sql
app_user (
  id uuid PK, kind user_kind,             -- human | bot | admin
  handle text UNIQUE, email_hash text, email_encrypted bytea,  -- empreinte HMAC (PAROLES_AUTH_SECRET) ; adresse chiffrée (PAROLES_PII_KEY)
  created_at, deleted_at, roles text[]    -- suppression = anonymisation : handle deleted-user-…, adresse effacée (S19, ADR-0032)
)                                         -- roles ⊆ {moderator, importer} : moderator sur un compte admin seulement, importer
                                          -- sur un compte de personne seulement (CHECK roles_by_kind, migration 0040, S37)
login_link (                              -- S19 : lien envoyé par courriel (inscription ou connexion), ou demande sans compte
  id uuid PK, purpose text,               -- sign_up | login
  token_hash text UNIQUE NULL,            -- SHA-256 du jeton, jamais le jeton ; NULL : adresse sans compte, rien n'est envoyé
  user_id FK app_user NULL, email_hash text, client_fingerprint_hash text,  -- comptés par les limites
  email_encrypted bytea NULL, handle text NULL, terms_version text NULL,     -- inscription en attente ; adresse et pseudonyme oubliés à l'ouverture
  created_at, expires_at, used_at         -- usage unique ; supprimé avec le compte et le lendemain de l'expiration
)
user_session (id uuid PK, user_id FK app_user, token_hash text UNIQUE, created_at, expires_at, revoked_at)  -- S19
terms_acceptance (id uuid PK, user_id FK app_user, version text, accepted_at, UNIQUE (user_id, version))   -- S19 : CGU acceptées
retired_handle (fingerprint text PK)      -- S21 : pseudonyme d'un compte supprimé, en empreinte HMAC (clé tirée de
                                          -- PAROLES_AUTH_SECRET), jamais redonné ; écrit avec la suppression (ADR-0034, 10)
review_vote (
  id uuid PK, contribution_id FK, voter_id FK app_user,
  helpful boolean, reasons text[], created_at,
  UNIQUE (contribution_id, voter_id)
)
rater_factor (user_id FK, scoring_run_id FK, intercept real, factor real)   -- sorties de la factorisation (V3)
contribution_score (contribution_id FK, scoring_run_id FK, intercept real, factor real, status_proposed text)
scoring_run (id uuid PK, algo_version text, params jsonb, started_at, finished_at, stats jsonb)
reputation (user_id PK FK, contributor_score real, rater_helpfulness real, privileges text[], updated_at)
```

### 3.4.7 Signalements, modération et droit de réponse

Écrites depuis S15 (migrations `0022` à `0028`, ADR-0027).

```sql
report (                                  -- notification de contenu (DSA art. 16) ou signalement simple
  id uuid PK,
  target_type text,                       -- statement | passage (CHECK)
  target_id uuid,
  statement_id FK NULL,                   -- la prise de parole visée, même si le passage est redécoupé depuis (0024)
  category report_category,               -- defamation | wrong_attribution | out_of_context | not_a_quote
                                          -- | privacy | private_person | fake_or_deepfake | copyright
                                          -- | other_illegal | other
  explanation text NOT NULL,              -- CHECK non vide ; jamais public, jamais journalisé
  reporter_name text,                     -- sur une seule ligne ; requis pour les six catégories de contenu illicite
  reporter_email_encrypted bytea,         -- Fernet, clé PAROLES_PII_KEY ; requis pour les mêmes catégories
  good_faith_declared boolean,            -- CHECK : toujours vrai
  status report_status,                   -- received | acknowledged | in_review | actioned | rejected
  client_fingerprint_hash text,           -- empreinte à clé de l'adresse (limite de débit) ; effacée après 30 jours
  created_at, acknowledged_at, decided_at, -- decided_at : la purge supprime le signalement 3 ans après
  decision_id FK moderation_action NULL,  -- S25c (0039) : la décision qui y répond en dernier (celle qui l'a clos, ou un
                                          -- rétablissement après recours) ; CHECK : seulement sur un signalement clos
  decision_sent_at timestamptz            -- quand son auteur l'a apprise ; CHECK : seulement avec une décision
)
moderation_action (                        -- exposé des motifs (DSA art. 17) ; jamais public
  id uuid PK,
  report_id FK NULL ON DELETE SET NULL,   -- la décision reste quand son signalement est purgé (0026)
  target_type decision_target,            -- statement (les passages suivent leur prise de parole) | contribution
                                          -- (retenue, ou personne proposée) | report (signalement classé), S25 (0038)
  target_id uuid,
  action moderation_action_kind,          -- hide | restore | remove_legal (S15) | approve | reject | reject_report
                                          -- | uphold (S25) | relabel | correct_attribution (refusés)
  facts_and_circumstances text,           -- CHECK non vide
  legal_or_policy_ground text,            -- CHECK non vide
  automated boolean, decided_by FK app_user, created_at,
  notified_at timestamptz,                -- quand l'auteur du contenu a été prévenu (S25)
  sent_to_author boolean,                 -- les faits ont été écrits pour lui être envoyés (formulaires de S25) ;
                                          -- faux pour les décisions de S15 : seuls leurs mots fixes et le fondement partent
  attestations text[]                     -- ce que le modérateur qui approuve atteste avoir vérifié lui-même :
                                          -- read_at_source | persons_words (S25)
)
appeal (                                   -- recours d'un contributeur (S25c, migration 0039)
  id uuid PK,
  decision_id FK moderation_action UNIQUE,-- la décision contestée : un recours par décision
  contribution_id FK contribution,        -- la contribution refusée, ou celle qui a écrit le propos masqué
  appellant_id FK app_user,
  explanation text,                       -- CHECK non vide, 2 000 caractères au plus ; jamais publique ni journalisée
  status appeal_status,                   -- open | upheld | reversed | withdrawn ; un seul ouvert par contribution
  created_at, decided_at,                 -- CHECK : decided_at si et seulement si le recours n'est plus ouvert
  outcome_id FK moderation_action UNIQUE NULL -- la décision qui répond ; CHECK : avec upheld ou reversed, ≠ decision_id
)                                         -- paroles_app : SELECT, INSERT, UPDATE (status, decided_at, outcome_id)
right_of_reply (
  id uuid PK, person_id FK,
  target_type text, target_id uuid,       -- toujours une prise de parole (CHECK)
  requester_name text,                    -- CHECK non vide ; sur une seule ligne ; vide seulement pour une réponse
                                          -- publiée dont la purge a effacé l'auteur (0028)
  requester_capacity text,                -- person | representative (la personne ou son représentant mandaté)
  requester_email_encrypted bytea,        -- Fernet, clé PAROLES_PII_KEY
  identity_check jsonb,                   -- moyen de vérification noté par le modérateur (jamais public)
  text text NOT NULL,                     -- CHECK non vide ; public seulement une fois publié
  status reply_status,                    -- received | verified | published | refused
  client_fingerprint_hash text,           -- comme pour un signalement
  received_at,
  published_at,                           -- CHECK : renseigné si et seulement si le statut est published
  refusal_reason text,                    -- CHECK : exigé quand le statut est refused ; jamais public
  decided_at                              -- publication ou refus ; CHECK : renseigné si et seulement si close (0027)
)
```

- **Réception** (`POST /v1/reports`, `POST /v1/replies`) : la ligne et son événement d'audit (`report.received`, `reply.received`) sont écrits dans une seule transaction, puis l'accusé de réception part par e-mail. Si l'envoi échoue, la demande reste enregistrée et la réponse le dit (`acknowledged: false`) ; `paroles moderation acknowledge-pending` renvoie les accusés des signalements restés sans (`acknowledged_at IS NULL`). Le nom, l'adresse, l'explication et le texte d'une réponse non publiée ne sont ni journalisés, ni renvoyés dans une erreur, ni écrits dans `audit_event.details`. Limite par client : 5 demandes par heure et par formulaire (`PAROLES_REPORT_RATE_LIMIT`, `PAROLES_REPORT_RATE_WINDOW_S`), comptées sur l'empreinte.
- **File de modération** : en ligne de commande jusqu'à S25c ; depuis, les signalements se lisent et se décident aussi sur le site (§3.3.11), les demandes de réponse restent en ligne de commande (`paroles moderation …`, pas de route `/admin`). `queue` liste les signalements ouverts, catégories prioritaires d'abord (`wrong_attribution`, `out_of_context`, `fake_or_deepfake`, `private_person`), puis les demandes de réponse, avec une marque à partir de J+2. `show` et `reply show` déchiffrent l'identité et écrivent `report.identity_read` ou `reply.identity_read` dans l'audit ; si la clé du serveur ne lit plus l'adresse, le reste de la demande s'affiche quand même.
- **Décision** (`hide`, `restore`, `remove-legal`) : exige les faits et le fondement (domaine, commande et base). Une seule transaction : verrou de la prise de parole, nouvelle visibilité (`hidden_moderated`, `public`, `removed_legal`) par le dépôt, donc une révision au motif public fixe, ligne `moderation_action`, clôture du signalement nommé par `--report`, événement d'audit. Les passages suivent par la clé étrangère composite : `is_searchable` passe à faux dans la même transaction et la prise de parole quitte la recherche, les listes, sa page et son historique. `reject` clôt un signalement sans toucher au contenu : depuis S25c, c'est une décision (`reject_report`, audit `moderation.reject_report`). Depuis S25c, la commande et le site passent par le même cas d'usage (§3.3.11) : un masquage ou un retrait clôt tous les signalements ouverts du propos, et chaque auteur de signalement qui a donné une adresse reçoit la décision.
- **Suppression pour raison légale** : c'est une visibilité (`removed_legal`), pas un effacement. `restore` ne la lève pas. Un nouvel import ne rend jamais publique une prise de parole masquée et ne touche pas une prise de parole retirée (résultat `withheld`) ; les mêmes mots de la même personne, sous un autre identifiant d'enregistrement ou depuis une autre source, ne sont pas recréés (`withheld` aussi).
- **Droit de réponse** : `reply verify --means …`, puis `reply publish` ou `reply refuse --reason …`. La publication exige que la prise de parole soit publique à ce moment-là. Une réponse publiée est renvoyée par `GET /v1/statements/{id}` (`replies` : texte, qualité, date) et affichée sous son propre titre, à côté des propos. Ce n'est ni une prise de parole ni un passage : jamais cherchée, jamais classée.
- **Modérateurs** : comptes `app_user` de rôle `moderator`, créés par `paroles admin add-moderator HANDLE` (depuis
  S25, avec une adresse pour se connecter au site ; §3.3.11).

### 3.4.8 Ingestion et exploitation

```sql
ingestion_run (id uuid PK, source_kind text, params jsonb, code_version text, started_at, finished_at, stats jsonb, status)
raw_document (id uuid PK, ingestion_run_id FK, url text, external_id text, content_hash text, fetched_at, storage_key text)
pipeline_step (id uuid PK, entity_type text, entity_id uuid, step text, status text, attempts int, last_error text, updated_at)
-- UNIQUE (entity_type, entity_id, step). S21 (migration 0035) : status running | failed | done ; attempts >= 0 ;
-- last_error ne garde qu'un code fixe (minuscules, chiffres et _), jamais le texte d'une exception (ADR-0034, 17).
-- Première étape : les contrôles d'une contribution (entity_type contribution, step verify), la file du
-- worker (§3.3.10) ; une contribution prise reste submitted, l'étape dit où en est sa vérification.
```

### 3.4.9 Historique des versions et audit

- **`revision`** (en ajout seul) : `(entity_type, entity_id, revision, data jsonb, author_id, contribution_id NULL, reason text, created_at)`, avec `PRIMARY KEY (entity_type, entity_id, revision)`. Chaque écriture sur une table 🕓 passe par le dépôt applicatif, qui écrit l'instantané **dans la même transaction**. Pourquoi pas des déclencheurs SQL : on garde l'auteur et le motif, et on teste plus facilement en Python.
- **`audit_event`** (en ajout seul) : `(id, actor_id NULL, action, target_type, target_id, details jsonb, created_at)` ; actions sensibles (connexions d'administrateur, modération, changements de configuration ML, exports). Écrites depuis S15 : `report.received`, `report.acknowledged`, `report.identity_read`, `report.rejected` (seule à porter les faits et le fondement, écrits par le modérateur), `moderation.hide`, `moderation.restore`, `moderation.remove_legal`, `reply.received`, `reply.identity_read`, `reply.verified`, `reply.published`, `reply.refused`, et `app_user.created` pour un compte de modération. Depuis S19 : `app_user.created` pour une inscription (détails `{kind: human, origin: sign-up}`, jamais le pseudonyme), `app_user.exported` et `app_user.deleted` (acteur : le compte lui-même, ou l'opérateur de `paroles admin delete-account`). Les détails ne contiennent que des identifiants : jamais le nom, l'adresse ni le texte de l'auteur d'une demande, ni l'adresse ou le pseudonyme d'un compte.
- **Écriture** : un dépôt d'entité versionnée exige un `ChangeContext` (auteur, motif, contribution éventuelle) ; sans auteur ou sans motif, l'écriture est refusée. L'entité et sa révision sont envoyées ensemble dans la transaction de l'unité de travail (`SqlUnitOfWork`), qui n'enregistre rien sans `commit()` explicite. Une mise à jour qui ne change rien n'écrit pas de révision. La ligne est verrouillée et relue avant comparaison : deux mises à jour simultanées reçoivent des numéros consécutifs. Pour une prise de parole, une mise à jour préparée à partir d'une version périmée (`current_revision` différent de celui en base) est refusée ; pour les autres entités, la dernière écriture l'emporte.
- **Lecture publique** (S13, ADR-0024) : `GET /v1/statements/{id}/revisions` lit les instantanés d'une prise de parole (le long de la clé primaire) et n'en sort que la différence des champs visibles ; une version qui n'était pas publique ne dit rien de son contenu. Un instantané plus ancien qu'un champ ne le contient pas : son absence n'est pas un changement.
- **Limite assumée** : cette garantie repose sur le passage par les dépôts. La base n'empêche pas une écriture SQL directe sur une table versionnée sans révision ; aucun code applicatif n'écrit ces tables en dehors des dépôts.
- **Droits SQL** (migration `0002`) : l'API, le worker, les imports (`paroles registry sync`) et les tests d'intégration se connectent avec le rôle `paroles_app` (`PAROLES_APP_DATABASE_URL`), en développement comme en production. Il n'y a **pas de repli** sur le propriétaire : sans cette URL, ou si elle nomme un autre rôle que `paroles_app`, l'application refuse de démarrer (R15). Seules les migrations, `paroles admin seed` et `paroles admin enable-app-role` utilisent l'URL du propriétaire (`PAROLES_DATABASE_URL`). Ce rôle peut lire, insérer et modifier les tables ordinaires ; sur `revision` et `audit_event` il peut seulement **insérer et lire** (ni `UPDATE`, ni `DELETE`, ni `TRUNCATE`) ; il ne supprime que dans `pipeline_step`, dans `person_affiliation` (projection de la personne, migration `0004`), dans `passage` (passages refaits d'une prise de parole, migration `0011`) et dans `stance_judgment` (étiquettes d'un passage redécoupé, migration `0017`) ; il ne modifie un passage que dans les colonnes qu'un redécoupage, une prise de parole révisée ou l'index vectoriel changent (droits par colonne, migration `0018`) : jamais son texte, sa prise de parole ni les copies des champs de celle-ci, qui suivent la prise de parole par la clé étrangère composite ; il enregistre et lit les recherches (`claim_query`) sans les modifier ni les supprimer : la purge de rétention passe par la fonction `purge_expired_client_data()` du propriétaire (`SECURITY DEFINER`, migration `0018`), lancée par `paroles ops purge`, qui choisit seule les durées (30 jours pour les empreintes et les ouvertures de flux, 12 mois pour les recherches et leurs synthèses) et l'horloge ; sur `llm_usage` (journal des coûts, migration `0014`) il peut seulement **lire et insérer** ; sur `moderation_action` il peut **lire et insérer**, et ne modifier que `notified_at` (migration `0023`) : une décision ne se réécrit pas ; il lit, insère et modifie `report` et `right_of_reply` sans jamais en supprimer une ligne : la même fonction de purge efface les empreintes des deux formulaires après 30 jours et supprime les signalements clos depuis plus de 3 ans, leurs décisions restant (migration `0026`), ainsi que les demandes de droit de réponse refusées depuis plus de 3 ans, et efface l'auteur (nom, adresse, vérification) des réponses publiées depuis plus de 3 ans, qui restent affichées (migration `0028`) ; sur `login_link` il peut lire, insérer et supprimer, et ne modifier que `used_at`, `email_encrypted` et `handle` ; sur `user_session` lire, insérer et supprimer, et ne modifier que `revoked_at` ; sur `terms_acceptance` seulement lire et insérer (migration `0029`) ; sur `verification_check` et `retired_handle` seulement lire et insérer (migration `0034`) : un contrôle ne se réécrit pas, un pseudonyme retiré ne se rend pas ; sur `contribution_evidence` lire, insérer et supprimer, jamais modifier (migration `0035`) : la preuve d'une contribution en relecture reste telle qu'elle a été lue, et la purge l'efface avec sa copie ; la même fonction de purge supprime les liens le lendemain de leur expiration et les sessions le lendemain de leur fin (`COALESCE(revoked_at, expires_at)`, migration `0030` ; liens et sessions verrouillés dans l'ordre de leurs identifiants, migrations `0031` et `0032`) ; il ne peut ni créer ni supprimer de table. Le rôle est créé sans mot de passe et sans droit de connexion : `paroles admin enable-app-role` (lancée par `make migrate`, avec le propriétaire) lui donne le mot de passe de `PAROLES_APP_DATABASE_URL`. Le mot de passe est haché côté client (SCRAM-SHA-256) : il ne circule pas en clair. Si le serveur journalise les instructions (`log_statement = ddl` ou `all`), son journal contient ce hachage, pas le mot de passe : traiter ce journal comme sensible. Toute migration qui crée une table doit lui donner ses droits (un test le vérifie).
- Suppression pour raison légale (`removed_legal`) : on retire le texte des instantanés publics, mais on garde une trace minimale (identifiant, motif, date) pour justifier la décision. Comme l'application ne peut jamais réécrire l'historique, ce caviardage de `revision.data` sera une opération d'administration distincte, exécutée avec le rôle propriétaire et elle-même consignée dans `audit_event`. Elle n'est pas encore construite : depuis S15 (ADR-0027), le retrait légal est une visibilité (`removed_legal`), qui suffit à sortir le texte de toute page et de tout historique public ; les instantanés restent en base.
- Comptes de modération : `paroles admin add-moderator HANDLE` crée un compte `app_user` de rôle `moderator` (avec le rôle applicatif ; relancée, elle ne change rien). Toute commande `paroles moderation …` nomme son modérateur par `--as`.
- Comptes robots : `paroles admin seed` crée `bot:vie-publique`, `bot:an`, `bot:podcast` et `bot:registry` s'ils n'existent pas (commande relançable sans effet).
- **Registre → base** (`paroles registry sync`) : pour chaque entrée de `persons.yaml`, le nom affiché et le périmètre viennent du registre ; Wikidata apporte les autres noms (libellés et alias en français, en anglais et sous le code `mul`, rangés dans `search_aliases` ; `match_aliases` ne vient que du registre), la nationalité (P27 → code ISO), les partis (P102) et fonctions (P39) avec leurs dates et la précision de chacune (P580, P582), et l'identifiant de député (P4123, d'où `an_actor_ref` = « PA » + valeur, seulement si Wikidata en donne un seul). Chaque personne créée ou modifiée est une contribution `add_person` de `bot:registry`, publiée d'office (entrée du registre validé, avec fiche Wikidata), et référencée par la révision. Il n'y a pas de type distinct pour une mise à jour : une contribution `add_person` **avec une cible** (`target_type = 'person'`) est une mise à jour d'une personne existante par le registre ; son contenu (`origin = registry_sync`, `changed_fields`) permet de la distinguer d'une création. Une personne inchangée n'écrit rien : ni contribution, ni révision. Tout le lot est écrit dans une seule transaction ; `--dry-run` fait le même travail puis l'annule. Les réponses brutes de Wikidata sont gardées 24 h dans `data/cache/wikidata/` (hors dépôt) ; `--refresh` force une nouvelle requête.

## 3.5 API principales (`/v1`, JSON, OpenAPI généré)

| Méthode et chemin | Rôle | Phase |
|---|---|---|
| `GET /v1/persons?q=` | Recherche de personnes actives (`application/find_persons.py`) : `q` de 2 à 100 caractères une fois les espaces réduits, sans caractère invisible (sinon 422) ; cherché sans accents ni casse dans `display_name` et `search_aliases` ; d'abord les personnes dont un mot du nom commence par `q`, puis celles dont un mot d'un alias commence par `q`, puis les autres ; 20 au plus. Rend `{persons: [{id, display_name, wikidata_qid, party}]}`, où `party` est le parti actuel (`{label, wikidata_qid, role, start, end}`, dates par `start_display()` / `end_display()`) ou `null`. Un alias sert à trouver la personne et n'est jamais rendu. Filtres `kind` et `party` : plus tard | MVP (fait, R04) |
| `GET /v1/persons/covered?limit=` | L'annuaire du site (ADR-0042) : `{persons: [{id, display_name, wikidata_qid, party, statements}], total}`, les personnes actives dont la recherche par défaut trouve au moins une prise de parole, les plus couvertes d'abord (à égalité, par nom) ; `limit` de 1 à 200 (200 par défaut) ; `total` compte aussi celles que la limite laisse de côté ; `statements` est le compte de la fiche | S36 (fait) |
| `GET /v1/persons/{id}` | Fiche : la carte de la recherche et toutes les affiliations datées (partis et fonctions, passées comprises) et `coverage` `{statements, passages, first_date, last_date}` (ce qu'une liste par défaut montre ; dates avec leur précision ; S14) et `x_accounts` `[{handle, checked}]` (ses comptes X sans `@` : ceux que le mainteneur a vérifiés d'abord, `checked: true`, puis ceux de Wikidata seulement ; S21, ADR-0034 point 15) ; 404 pour une personne inconnue, proposée ou rejetée | MVP (fait, R04, S14 et S21) |
| `GET /v1/persons/{id}/topics` | `{topics: [{slug, label, definition, passages}]}`, du thème le plus présent au moins présent ; 404 comme la fiche | MVP (fait, S14) |
| `GET /v1/persons/{id}/timeline?topic=&from=&to=&source_kind=&cursor=&limit=` | Chronologie des prises de parole (§3.3.7) : `{items: [{statement_id, spoken_date, excerpt{text, cut_before, cut_after}, verification_level, layer, contributor, contributor_profile, source{…}, moment (S22), topics[{slug, label}]}], next_cursor}` ; `limit` de 1 à 50 (20 par défaut) ; 422 pour un curseur illisible, une période à l'envers ou un thème inconnu ; 404 comme la fiche | MVP (fait, S14) |
| `POST /v1/claims/search` | `{person_id, hypothesis, filters{include_unverifiable, spoken_from, spoken_to, source_kinds, topic_ids}}` → `202 {query_id, stream_url, result_url, method_version}` et `Location` ; 404 (personne inconnue ou inactive), 422 (hypothèse de moins de 3 ou de plus de 300 caractères, ou qui contient un caractère invisible ; jamais renvoyée), 429 + `Retry-After` (et `retry_after_s` dans le corps), 503 (modèles absents, index vide) | MVP (fait, S11) |
| `GET /v1/claims/{query_id}/stream` | SSE : `passage_classified` (lots de 5), `progress`, `conclusion` (ou `null`), `summary`, `done` (statistiques, méthode) ou `error`, qui termine le flux (`classifier_refused` : le fournisseur refuse toute requête ; `internal` : toute autre panne, sans son texte) ; 404, 409 (méthode changée) ou 429 avant le flux (limite horaire, ou plus de deux flux ouverts à la fois par client : `Retry-After` de quelques secondes, S16). Chaque événement est typé dans le contrat (`ClaimStreamEvent`, R05) ; une carte de passage porte la licence de sa source (`source.license`) et, pour un audio ou une vidéo, le moment des mots (`moment {start_ms, end_ms}`, S22 ; `null` pour un texte) | MVP (fait, S11 ; contrat, R05) |
| `GET /v1/claims/{query_id}` | Résultat stocké, sous la méthode de la recherche, sans rien classer (pour un partage par lien opaque) | MVP (fait, S11) |
| `GET /v1/statements/{id}` | Prise de parole, ses passages, personne, source et éditeur, le moment des mots dans un audio ou une vidéo (`moment {start_ms, end_ms}`, S22 ; `null` pour un texte, même quand `start_ms` donne le moment d'une intervention dans la vidéo de la séance), archives publiques (copie Wayback seulement), contributeur (`contributor`, `contributor_kind`, `contributor_profile` : sa page de contributeur existe-t-elle), niveau de vérification, contexte (2 passages avant et après, §3.3.3). Une prise de parole masquée, ou d'une personne inactive, renvoie 404 ; une non vérifiable s'affiche avec son étiquette (ADR-0009). Depuis S15 : `replies`, les réponses publiées au titre du droit de réponse (texte, qualité du demandeur, date), les plus anciennes d'abord | MVP (fait, S06) |
| `GET /v1/statements/{id}/revisions` | Historique public (`application/statement_history.py`, ADR-0024) : `{revisions: [{revision, created_at, reason, author{handle, kind: bot \| human \| moderation}, created, text_diff, changes, technical, withheld}]}`, de la version la plus récente à la plus ancienne. `text_diff` : suites de mots `equal`, `insert`, `delete` (`domain/revisions.py`, `difflib`) ; `changes` : date des propos (avec sa précision), niveau de vérification, langue, ancienne et nouvelle valeur ; `technical` : un champ interne a changé, sans détail. Aucun instantané ni identifiant interne n'est envoyé. `withheld` : la version, ou celle d'avant, n'était pas publique : rien n'est dit de ce qui a changé. Une version écrite par un compte de modérateur est signée `{handle: null, kind: moderation}` : le modérateur n'est jamais nommé en public (ADR-0027). 404 comme la page (prise de parole masquée, personne inactive, identifiant inconnu) | MVP (fait, S13) |
| `GET /v1/sources/{id}` | Métadonnées de la source, archives, prises de parole liées | MVP |
| `POST /v1/stance-feedback` | « Ce classement me semble faux » (`application/send_stance_feedback.py`) : `{query_id, passage_id, suggested_label, comment?}` → `204` sans corps. Le serveur retrouve le classement du passage sous la méthode de la recherche : aucun identifiant de classement n'est exposé. 404 (recherche inconnue, ou passage hors de la recherche), 409 (passage sans classement), 422 (étiquette inconnue ; commentaire de plus de 500 caractères ou avec un caractère invisible, jamais renvoyé ni journalisé), 429 sans `Retry-After` (50 retours déjà reçus pour ce classement, `PAROLES_FEEDBACK_PER_LABEL_LIMIT`). Aucune donnée du client n'est stockée (ADR-0023) | MVP (fait, S12) |
| `POST /v1/reports` | Signalement d'une prise de parole ou d'un passage (`application/send_report.py`) : `{target_type, target_id, category, explanation, reporter_name?, reporter_email?, good_faith}` → `201 {reference, acknowledged}` ; jamais affiché. Explication de 20 à 5 000 caractères ; nom et adresse exigés pour les six catégories de contenu illicite (`defamation`, `privacy`, `private_person`, `copyright`, `fake_or_deepfake`, `other_illegal`), facultatifs pour les autres ; `good_faith` doit être vrai. `acknowledged` dit si l'accusé de réception est parti. 404 (contenu inconnu ou non public, sans distinction), 422 (jamais le texte reçu, ni le nom d'un champ inconnu), 429 + `Retry-After` (5 par heure et par client), 503 (pas de clé `PAROLES_PII_KEY`) | MVP (fait, S15) |
| `POST /v1/replies` | Demande de droit de réponse (`application/request_reply.py`) : `{statement_id, requester_name, requester_capacity (person \| representative), requester_email, text}` → `201 {reference, acknowledged}`. Rien n'est affiché avant qu'un modérateur ait vérifié le demandeur et publié la réponse (`paroles moderation reply …`). Texte de 5 000 caractères au plus (`PAROLES_REPLY_MAX_CHARS`). Mêmes erreurs que `POST /v1/reports`, avec sa propre limite par client | MVP (fait, S15 ; traitement en ligne de commande) |
| `GET /v1/methodology` | `{method_version, method}` : la méthode qu'une recherche lancée maintenant enregistrerait (modèles, versions des prompts, seuils, §3.3.5) et son empreinte ; les deux `null` sur un serveur sans modèles de recherche. Les mesures publiées viendront avec le premier résultat (S08b, ADR-0024) | MVP (fait, S13 ; mesures : S08b) |
| `POST /v1/auth/sign-up` | Inscription (§3.3.8) : `{email, handle, terms_version}` → `202 {valid_for_s}` pour toute adresse, même au-delà de sa limite ; 409 (pseudonyme pris, version des CGU dépassée : `errors[{loc: ["body", champ]}]`), 422, 429 + `Retry-After` (limite par client), 403 (origine), 503 (clés absentes) | V2 (fait, S19) |
| `POST /v1/auth/login-link` | Lien de connexion : `{email}` → `202 {valid_for_s}` pour toute adresse, même au-delà de sa limite ; aucun courriel pour une adresse sans compte ; 422, 429 + `Retry-After` (limite par client), 403, 503 | V2 (fait, S19) |
| `POST /v1/auth/session` | Ouvrir le lien : `{token}` → `200 {account{handle, roles}}` et le cookie de session ; 409 (pseudonyme pris entre-temps), 410 (lien qui a servi, expiré ou inconnu), 422, 403, 503 | V2 (fait, S19) |
| `GET /v1/auth/session` | Qui est connecté : `{account{handle, roles} \| null}` ; efface un cookie qui ne correspond à aucune session ouverte | V2 (fait, S19) |
| `POST /v1/auth/logout` | Ferme la session (`revoked_at`) et efface le cookie → 204 ; 403 | V2 (fait, S19) |
| `GET /v1/account` | `{handle, email, created_at, roles, terms_version, public_profile}` ; 401 sans session | V2 (fait, S19 ; `public_profile` S25) |
| `POST /v1/account/profile` | `{public_profile}` → 204 : montrer ou masquer le profil public ; 403 pour un compte de modération ; 401, 422, 503 | V2 (fait, S25) |
| `POST /v1/account/export` | Fichier `compte-paroles.json` (`Content-Disposition: attachment`), format `paroles.account-export/1` ; 401, 403 | V2 (fait, S19) |
| `POST /v1/account/deletion` | `{handle}` (le pseudonyme tapé de nouveau) → 204 et le cookie effacé ; 422 si ce n'est pas le pseudonyme du compte ; 401, 403 | V2 (fait, S19) |
| `POST /v1/contributions` | Proposer une prise de parole (§3.3.9) : `{kind: "add_statement", version: 1, person_id, text, language, spoken_at?, source{url, kind}, timestamp?{start_ms, end_ms}}` → `201` (la contribution) et `Location` ; 422 (sur le champ, jamais la valeur), 413, 429 + `Retry-After` (quota du compte), 401, 403, 503 | V2 (fait, S20) |
| `GET /v1/contributions?cursor=&limit=` | Les contributions du compte, les plus récentes d'abord : `{items: [{id, kind, version, status, created_at, decided_at, person{id, name}, text, language, spoken_at, source{url, kind}, timestamp, attempts, checks[{kind, result, code}], statement_id}], next_cursor}` ; depuis S24, une union sur `kind` : une personne proposée (`add_person`) rend `proposed_person{name, public_role, source_url, wikidata_qid}` à la place des champs d'une prise de parole ; `code` est un mot de `PublicCheckCode` ; `limit` de 1 à 50 (20) ; 422 (curseur illisible), 401, 503 | V2 (fait, S20 ; contrôles S21) |
| `GET /v1/contributions/{id}` | Une contribution du compte ; celle d'un autre : le même 404 qu'un identifiant inconnu ; 401, 503. Contrôles de la dernière décision, tentatives, prise de parole publiée (§3.3.9) | V2 (fait, S20 ; contrôles S21) |
| `POST /v1/contributions/{id}/withdrawal` | Retirer une contribution qui attend ses vérifications ou, depuis S25, un modérateur → `200` (la contribution, `withdrawn`) ; 409 si elle n'attend plus ; 404, 401, 403, 503 | V2 (fait, S20) |
| `POST /v1/contributions/{id}/appeal` | Contester une décision (§3.3.11, S25c) : `{decision_id, explanation}` → `200` (la contribution) ; 409 `AppealRefusal` sur `decision_id` (`not_appealable`, `too_late`, `already_appealed`, `final`, `changed`) ; 403 (autre origine, compte de modération) ; 404, 401, 422, 503. Depuis S25c, la vue d'une contribution donne `decision` (la dernière sur elle ou son propos : `id`, `action`, faits écrits pour le compte, fondement, `appealable_until`, `final`) et `appeal` | V2 (fait, S25c) |
| `POST /v1/account/terms` | Accepter les CGU en vigueur : `{terms_version}` (celle que la page a montrée) → 204 ; 409 `stale` pour une autre ; 401, 403, 422, 503 | V2 (fait, S24) |
| `POST /v1/persons` | Proposer une personne que le site ne montre pas (§3.3.9) : `{name, public_role, source{url}, wikidata_qid?}` → `201` (la contribution `add_person`) et `Location` ; 409 avec `existing_id` pour un QID déjà actif, 409 `terms_version` ; 422, 429 + `Retry-After`, 401, 403, 503 | V2 (fait, S24) |
| `GET /v1/users/{handle}?cursor=&limit=` | Profil public d'un contributeur (§3.3.9) : `{handle, since, deleted, published, moderated, statements[{statement_id, person{id, name}, spoken_date, excerpt, verification_level, source, moment}], next_cursor}` (`moment` : celui d'un audio ou d'une vidéo, S22) ; `limit` de 1 à 50 (20) ; le même 404 pour un pseudonyme inconnu, retiré, d'un robot ou privé ; 422 (curseur illisible) | V2 (fait, S24) |
| `GET /v1/moderation/contributions?cursor=&limit=` | La file des contributions retenues, les plus anciennes d'abord (§3.3.11) : `{items: [{id, created_at, person, contributor_handle, account_deleted, text, source_url, source_kind, held_for}], next_cursor}` (depuis S25c, `appealed` sur un élément rouvert ; les nombres sont passés à `/queue`) ; 401, 403 (pas un compte de modération), 422 (curseur), 503 | V2 (fait, S25) |
| `GET /v1/moderation/contributions/{id}` | Une contribution retenue telle qu'un modérateur la lit : `{id, status, created_at, person, contributor_handle, account_deleted, entry, checks[{kind, result, code, details}], overlaps[{id, text, visibility}], evidence, decisions, appeal}` (`appeal` depuis S25c : le recours qui l'a rouverte, avec son explication, ou null) ; 401, 403, 404, 503 | V2 (fait, S25) |
| `POST /v1/moderation/contributions/{id}/preview` | Relancer les contrôles sur la copie gardée : `{findings, basis{approvable, text, from_page, needs, refusal}, page}` ; rien n'est écrit ; une copie partie depuis le dit (`copy_gone`, seul le refus reste) ; 401, 403, 404, 503 | V2 (fait, S25) |
| `POST /v1/moderation/contributions/{id}/approval` | `{facts, ground, expected_text, attestations}` → `{contribution_id, status, statement_id, decision_id}` ; 409 (n'attend plus, mots changés, copie partie, compte supprimé, refus des contrôles) ; 422 (motifs, attestations) ; 401, 403, 404, 503 | V2 (fait, S25) |
| `POST /v1/moderation/contributions/{id}/rejection` | `{facts, ground}` → la décision ; 409 si elle n'attend plus ; 422 ; 401, 403, 404, 503 | V2 (fait, S25) |
| `GET /v1/moderation/persons?cursor=&limit=` | Les personnes proposées qui attendent, les plus anciennes d'abord (§3.3.11) : `{items: [{id, status, created_at, contributor_handle, account_deleted, proposed_person, known, decisions}], next_cursor}` ; 401, 403, 422 (curseur), 503 | V2 (fait, S25) |
| `GET /v1/moderation/persons/{id}` | Une personne proposée telle qu'un modérateur la lit, avec la personne du site qui porte déjà son élément (`known`) et les décisions ; 401, 403, 404, 503 | V2 (fait, S25) |
| `POST /v1/moderation/persons/{id}/preview` | `{wikidata_qid}` → ce que Wikidata dit de l'élément : `{wikidata_qid, in_wikidata, human, names, aliases, country_codes, affiliations[{org_wikidata_qid, org_label, role, start, end}], known, an_actor_ref, reference_known}` (`an_actor_ref` : la référence de l'Assemblée qu'une acceptation garde ; `reference_known` : la personne du site qui la porte déjà) ; rien n'est écrit ; 503 si Wikidata ne répond pas ; 401, 403, 404, 422 (identifiant mal formé) | V2 (fait, S25) |
| `POST /v1/moderation/persons/{id}/acceptance` | `{facts, ground, wikidata_qid, display_name, kind, an_actor_ref}` (la référence de l'Assemblée lue, ou null) → `{contribution_id, status, person_id, decision_id}` ; 422 (`PersonRefusal` sur son champ, motifs) ; 409 (`known` avec l'`existing_id` d'une personne active ; `an_reference_taken` : la référence de l'Assemblée de l'élément est celle d'une autre personne, `existing_id` si le site la montre ; `item_changed` sur `an_actor_ref` : Wikidata a changé la référence depuis la lecture ; n'attend plus ; compte supprimé) ; 503 (Wikidata) ; 401, 403, 404 | V2 (fait, S25) |
| `POST /v1/moderation/persons/{id}/rejection` | `{facts, ground}` → la décision ; rien n'est écrit dans `person` ; 409 si elle n'attend plus ; 422 ; 401, 403, 404, 503 | V2 (fait, S25) |
| `GET /v1/moderation/queue` | Ce qui attend dans chaque section : `{held, persons, statement_appeals, open_reports, priority_reports, unreviewed_feedback, held_imports, waiting_replies}` ; aucune donnée personnelle ; 401, 403, 503 (clé des adresses) | V2 (fait, S25c) |
| `GET /v1/moderation/imports?cursor=&limit=` | Les éléments d'import retenus, les plus anciens d'abord (S35b, §3.3.11) : `{items: [{id, created_at, bot_handle, kind, held_for, person, text, source_url}], next_cursor}` (`kind` : `new_statement`, `correction`, `source_change` ; `held_for` : `publisher_unknown`, `publisher_not_official`, `refused_before`) ; 401, 403, 422 (curseur), 503 | V2 (fait, S35b) |
| `GET /v1/moderation/imports/{id}` | Un élément d'import : `{id, status, created_at, bot_handle, kind, held_for, statement_id, hidden, before, after, changed, shared_by, refusal, needs, seen, decisions}` ; 401, 403, 404, 503 | V2 (fait, S35b) |
| `POST /v1/moderation/imports/{id}/approval` | `{facts, ground, seen, attestations}` → `{contribution_id, status, statement_id, decision_id}` ; 409 (n'attend plus, propos ou source changés depuis la lecture, refus seul possible) ; 422 (motifs, attestations) ; 401, 403, 404, 503 | V2 (fait, S35b) |
| `POST /v1/moderation/imports/{id}/rejection` | `{facts, ground}` → la décision ; 409 s'il n'attend plus ; 422 ; 401, 403, 404, 503 | V2 (fait, S35b) |
| `GET /v1/moderation/appeals?cursor=&limit=` | Les recours ouverts sur des propos masqués, les plus anciens d'abord : `{items: [{id, created_at, statement{id, text, language, visibility}, person_name, contested}], next_cursor}` ; 401, 403, 422, 503 | V2 (fait, S25c) |
| `GET /v1/moderation/appeals/{id}` | Un recours : `{id, decision_id, status, created_at, decided_at, outcome_id, explanation, statement, person_name, decisions}` ; 404 pour un recours qui ne vise pas un propos ; 401, 403, 503 | V2 (fait, S25c) |
| `POST /v1/moderation/appeals/{id}/decision` | `{answer: reverse \| uphold, facts, ground}` → `{appeal_id, decision_id, action, visibility}` (`restore` ou `uphold`) ; 409 (recours clos, décision impossible sur la visibilité du propos) ; 422 ; 401, 403, 404, 503 | V2 (fait, S25c) |
| `GET /v1/moderation/reports?cursor=&limit=` | Les signalements ouverts, prioritaires d'abord : `{items: [{id, created_at, category, priority, status, target_type, statement, person_name}], next_cursor}` ; ni nom, ni adresse, ni explication ; 401, 403, 422, 503 | V2 (fait, S25c) |
| `POST /v1/moderation/reports/{id}/reading` | Lire un signalement (audité `report.identity_read`, passe `in_review`) : `{…, explanation, reporter_name, has_address, email_unreadable, statement, passage_text, decisions, other_reports}` ; jamais l'adresse ; 401, 403, 404, 503 | V2 (fait, S25c) |
| `POST /v1/moderation/reports/{id}/action` | `{action: hide \| remove_legal, facts, ground}` → `{report_id, decision_id, action, visibility}` ; clôt tous les signalements ouverts du propos ; 409 (clos, impossible sur sa visibilité) ; 422 (motifs, nom ou adresse d'un auteur de signalement dans les motifs) ; 401, 403, 404, 503 | V2 (fait, S25c) |
| `POST /v1/moderation/reports/{id}/rejection` | `{facts, ground}` → la décision `reject_report` ; 409 (clos) ; 422 ; 401, 403, 404, 503 | V2 (fait, S25c) |
| `GET /v1/moderation/feedback?outcome=&cursor=&limit=` | Les retours sur un classement, non relus (sans `outcome`) ou relus avec cette issue : `{items: [{id, created_at, shown, method, suggested, comment, passage, person_name, hypothesis, review}], next_cursor}` ; 401, 403, 422, 503 | V2 (fait, S25c) |
| `POST /v1/moderation/feedback/{id}/review` | `{outcome: kept \| dismissed}` → `{feedback_id, outcome, reviewed_at}` ; `dismissed` efface le commentaire ; 409 (déjà relu) ; 404 (parti) ; 401, 403, 422, 503 | V2 (fait, S25c) |
| `GET /v1/review/queue` | File de relecture (filtrée par privilèges) | V3 |
| `POST /v1/contributions/{id}/votes` | Vote utile / pas utile, avec motifs | V3 |
| `/admin/*` | Modération, annotation ; transcriptions et validation des attributions (avec l'audio, après le MVP) | MVP (admin) |

Conventions : chaque réponse porte `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` et une politique de contenu `default-src 'none'` ; un corps de plus de 128 Kio est refusé (413) ; `GET /metrics` (hors contrat) ne répond qu'avec le jeton `PAROLES_METRICS_TOKEN` (S16, ADR-0028) ; pagination par curseur ; limitation de débit par IP sur `POST /v1/claims/search`, `POST /v1/reports` et `POST /v1/replies` (un compteur par route), et sur les deux routes de lien (`/v1/auth/sign-up`, `/v1/auth/login-link` : un compteur pour les deux) ; par compte sur `POST /v1/contributions` (S20) ; en-têtes `X-Method-Version` et `X-Robots-Tag: noindex` sur toutes les réponses de recherche, sur les fiches de personnes et sur toute erreur ; CORS laisse lire `X-Request-ID`, `Retry-After`, `X-Method-Version` et `Location` aux origines autorisées, et leur permet d'envoyer des cookies (`allow_credentials`, S19 ; aucune autre origine ne reçoit `Access-Control-Allow-Origin`). Les routes de session (`/v1/auth/*`, `/v1/account*`, et depuis S20 `/v1/contributions*`) répondent avec `Cache-Control: no-store` et `X-Robots-Tag: noindex`, erreurs comprises, et celles qui changent quelque chose exigent une origine autorisée (§3.3.8). Erreurs au format `application/problem+json` (RFC 9457), toutes construites par le modèle `Problem` (`type`, `title`, `status`, `instance`, `detail`, `request_id` ; `errors` pour un 422, sans jamais la valeur envoyée ; `retry_after_s` pour un 429 ; `existing_id` pour le 409 d'une personne déjà montrée, S24). `POST /v1/persons` est une route de session comme `/v1/contributions*` (S24).

**Contrat (R05, ADR-0020).** Le document OpenAPI est versionné dans `docs/schemas/openapi.json` ; `make gen-api` l'exporte (`python -m paroles.api.contract`), puis génère les types du frontend (`frontend/src/lib/api/schema.d.ts`, openapi-typescript). Deux contrôles : un test compare le document au code (`test_the_openapi_document_matches_its_snapshot`), la CI régénère le client et refuse toute différence. Dans le document :
- chaque route `/v1` déclare ses erreurs (404, 409, 422, 429, 503 selon la route) en `application/problem+json` vers `Problem`, et ses en-têtes (`Location`, `X-Method-Version`, `Retry-After`) ;
- les identifiants d'opération sont les noms des fonctions (`search_claim`, `stream_claim`, `get_claim`, `search_persons`, `get_person`, `get_statement`, `get_statement_revisions`, `get_methodology`, `send_stance_feedback`, `healthz`, et depuis S19 `request_sign_up`, `request_login_link`, `open_session`, `get_session`, `close_session`, `get_account`, `export_account`, `delete_account`, et depuis S20 `submit_contribution`, `list_contributions`, `get_contribution`, `withdraw_contribution`) ;
- les codes de raison sont des listes fermées : `unclassified` (`budget`, `error`, `unavailable`, `pending`), `summary.reason` (`no_passages`, `budget`, `invalid`, `error`, `outdated`, `unavailable`), `error.code` (`classifier_refused`, `internal`) ;
- les événements du flux forment une union discriminée par `event`, `ClaimStreamEvent`, déclarée dans l'`itemSchema` de la réponse SSE (mot-clé d'OpenAPI 3.2, que FastAPI écrit déjà) : chaque variante porte le nom de l'événement (ligne `event:`) et le modèle de ses données (JSON de la ligne `data:`). openapi-typescript ne lit pas `itemSchema` : le frontend type ses événements par `components["schemas"]["ClaimStreamEvent"]`. Le flux construit chaque événement à partir de cette union : ce qui part est ce qui est déclaré.

## 3.6 Comment le MVP accueille la plateforme collaborative sans réécriture

1. **Même chemin d'entrée pour tout le monde.** Chaque prise de parole naît d'une `Contribution`. Au MVP, le contributeur est un `app_user(kind=bot)` (`bot:vie-publique`, `bot:an`, `bot:podcast`). Ses contributions passent par la **même machine à états** et les **mêmes vérifications** (schéma valide, doublon, éditeur de confiance). Les règles de publication diffèrent selon le `trust_tier` (« officiel » → publication automatique).
2. **Machine à états unique** (dans `domain/contribution.py`, testée de façon exhaustive) :

```mermaid
stateDiagram-v2
    [*] --> submitted
    submitted --> auto_checking
    submitted --> published: personne proposée acceptée par un modérateur (add_person, S25)
    submitted --> rejected: personne proposée refusée (add_person, S25)
    auto_checking --> auto_rejected: refus (pas d'URL, fichier téléversé, personne privée, doublon)
    auto_checking --> published: selon la matrice de l'ADR-0009
    auto_checking --> awaiting_review: contradiction, doute ou cas non prévu
    awaiting_review --> published: approbation d'un modérateur (S25) / algorithme de pont (V3)
    awaiting_review --> rejected: refus d'un modérateur (S25)
    published --> under_dispute: signalement recevable
    under_dispute --> published
    under_dispute --> hidden_moderated
    submitted --> withdrawn
    awaiting_review --> withdrawn: retrait (S25)
    rejected --> awaiting_review: recours d'un refus (S25c)
    rejected --> submitted: recours d'une personne refusée (add_person, S25c)
    auto_rejected --> [*]
    rejected --> [*]
```

Depuis S20, la contribution d'un compte naît en `submitted` et y attend ses vérifications (§3.3.9) : rien n'est écrit d'autre. Les flèches dépendent du type (`transition(status, event, kind=…)`) : une personne proposée (`add_person`) n'est pas lue par le worker et a deux flèches à elle, `submitted` → `published` (acceptée par un modérateur) et `submitted` → `rejected` (refusée), depuis S25 (`PERSON_TRANSITIONS`) ; une prise de parole ne les a jamais. Depuis S21, le worker (§3.3.10) la fait passer, dans la transaction de sa décision, par `auto_checking` jusqu'à `published`, `awaiting_review` ou `auto_rejected` ; elle reste `submitted` pendant la lecture de sa source. Elle n'en sort sinon que par un retrait (`withdraw`), de son auteur ou de la suppression de son compte, qui l'emporte sur une lecture en cours. Depuis S25, son auteur peut aussi la retirer tant qu'elle attend un modérateur (`awaiting_review`). Depuis S25c, un recours (`ContributionEvent.APPEAL`) rouvre une contribution refusée par une personne : `rejected` n'est plus un état final ; une contribution rouverte ne se retire pas (la suppression du compte la retire). L'import, lui, écrit chaque contribution directement dans son état final.

Depuis S15, la modération agit sur la **visibilité de la prise de parole** (`public` → `hidden_moderated` → `public`, ou → `removed_legal`), pas sur le statut de la contribution : `under_dispute` n'est écrit par aucun code ; il reste réservé aux contributions de la V2.

   Implémentation : `domain/contribution.py`. `transition(statut, événement)` applique le diagramme (événements `start_auto_checks`, `withdraw`, `auto_reject`, `auto_publish`, `send_to_review`, `approve`, `reject`, `dispute`, `dismiss_dispute`, `hide`) et lève `InvalidTransition` sinon. `decide_publication(layer, trust_tier, vérifications)` applique la matrice de l'ADR-0009 et renvoie le statut, le niveau de vérification et la visibilité. Règles, la première qui s'applique l'emporte :
   1. `schema_valid`, `public_figure` ou `duplicate` en échec → refusée ;
   2. `text_match`, `asr_match` ou `speaker_identity` en échec (contradiction), une vérification qui demande une revue, ou `schema_valid` non réussie → file de revue, jamais publiée ;
   3. couche collectée : source `official` et toutes les vérifications réussies → publiée au niveau `official` ; sinon file de revue (par exemple un podcast, dont l'attribution est validée par une personne) ;
   4. couche communautaire : citation trouvée, archive créée et éditeur connu (`trust_tier` ≠ `unverified`) → `auto_verified` ; citation trouvée sinon → `quote_found_unrated_source` ; citation non vérifiable → `unverifiable`, publiée avec `visibility = public` et écartée de la recherche par défaut par son niveau de vérification.
3. **Les vérifications sont des plugins** (`ports.VerificationCheck`) : la V2 ajoute `text_match` et `asr_match` sans modifier le flux.
4. **Les tables `app_user`, `review_vote`, `reputation`, `report`, `right_of_reply` et `revision` existent dès le MVP** (migrations initiales). La V2/V3 ajoute des routes et de l'interface, pas un nouveau schéma.
5. **Le niveau de confiance et la visibilité sont des champs de premier ordre** de `statement`, déjà filtrés par toutes les requêtes de lecture du MVP (`is_searchable`, qui écarte aussi les contenus `unverifiable` ; l'option « Inclure les non vérifiées » filtre sur `visibility = 'public'`). Ajouter des contributions « en attente » ne change aucune requête.
6. **L'API est versionnée (`/v1`)** et le front n'en connaît que le contrat OpenAPI : l'interface de contribution est un nouvel écran sur des routes existantes.

## 3.7 Deux couches de données : collectées et communautaires (ADR-0009)

### 3.7.1 Principe

```mermaid
flowchart TB
    subgraph CUR["Couche collectée (layer = curated)"]
        A1["Adaptateurs par pays<br/>FR : AN (MVP), puis vie-publique<br/>plus tard : ParlaMint, Parlement européen, Hansard…"]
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
| France | MVP : Assemblée nationale (17ᵉ, 16ᵉ et 15ᵉ législatures). Après le MVP : vie-publique (DILA, sous réserve d'un accès aux textes), (Sénat) | Licence Ouverte |
| 29 parlements européens | **ParlaMint** (CLARIN, TEI, métadonnées des orateurs) | ⚠️ couverture et dates à vérifier par pays ; utile pour l'historique |
| Union européenne | Comptes rendus in extenso du Parlement européen | ⚠️ conditions de réutilisation à vérifier |
| Royaume-Uni | Hansard (API officielle) | ⚠️ licence (Open Parliament Licence) à vérifier |
| États-Unis | Congressional Record (govinfo) | Domaine public fédéral ⚠️ |
| Autres | Sites officiels des gouvernements | Adaptateur par source, ajouté via un ADR |

Chaque nouveau pays = un adaptateur, des fixtures et un test de parseur, plus une entrée dans `publishers.yaml` avec son `trust_tier` et sa licence. **Le cœur (pipeline, recherche, interface) ne change pas.**

### 3.7.4 Responsabilité et profils publics

- `GET /v1/users/{handle}` (fait, S24, §3.3.9) : pseudonyme, mois d'inscription, nombre de prises de parole publiées et de celles que la modération a masquées ou retirées, liste paginée des publiées. Ce qui attend, a été refusé ou retiré n'y est pas (ADR-0035).
- Chaque carte de prise de parole communautaire nomme son contributeur, avec un lien vers son profil quand le site le montre (S24 ; `contributor_profile`, S25 : masqué, le pseudonyme est nommé sans lien) ; celle d'un import ne nomme pas son robot.
- Chaque carte de prise de parole communautaire affiche « Ajoutée par @pseudo », le niveau de vérification et la date.
- **Limites assumées** : un profil public responsabilise un contributeur de bonne foi, pas un compte jetable. D'où les garde-fous suivants :
  - quotas croissants avec l'ancienneté et le taux de contributions non contestées (S21 : 20 par jour pour un
    nouveau compte, 100 pour un compte régulier, ADR-0034 point 5) ;
  - les contributions non vérifiables d'un compte de moins de 30 jours ou sans historique restent en relecture
    (S21) ;
  - retrait en masse possible de toutes les contributions d'un compte identifié comme malveillant (journalisé, motivé).
- Le profil public ne montre jamais l'e-mail ni l'adresse IP. Le pseudonymat est permis, mais l'identité reste connue de l'éditeur pour répondre à une réquisition (⚠️ à valider : obligations de conservation des données d'identification des hébergeurs en France).
