# 0039. S22 sans transcription : un enregistrement écouté par un modérateur au moment donné, jamais lu par le serveur, et montré avec son moment

- Statut : proposed
- Date : 2026-12-24
- Décideur(s) : mainteneur (plan de S22 et sa liste de tests approuvés le 24 décembre 2026)

## Contexte

La fiche de S22 (`docs/05-roadmap.md`) décrit une vérification automatique de l'audio et de la vidéo : récupérer le
segment, le transcrire avec Voxtral, aligner la citation sur la transcription, avec un seuil calibré sur 40 cas.
L'ADR-0030 interdit tout service payant avant la couche LLM, et l'ADR-0031 a donc redéfini S22 : tant que la
transcription n'est pas branchée, une contribution audio ou vidéo passe en relecture et un modérateur la vérifie à
l'horodatage. Le serveur ne télécharge jamais depuis YouTube.

Une grande partie de ce chemin existait déjà avant S22 :

- S20 (ADR-0033) : un audio ou une vidéo se propose avec son moment, dans les 24 premières heures
  (`domain/contribution_entry.py`) ;
- S21 (ADR-0034 point 4) : rien n'est téléchargé ; les contrôles disent `asr_match` `needs_review`
  `transcription_not_connected`, et la proposition attend, quel que soit le compte ;
- S25 (ADR-0036) : le modérateur approuve les mots du contributeur avec deux attestations (lus ou entendus à la
  source ; ce sont les mots de la personne), au niveau `human_verified`, et la prise de parole garde son moment
  (`start_ms`, `end_ms`).

Il manquait, d'après la lecture du code au début de S22 :

1. **Un trou.** L'adresse d'une vidéo YouTube envoyée comme un article de presse était acceptée. Le worker lisait
   alors la page de YouTube depuis le serveur, ce que l'ADR-0031 interdit. Les mots n'étant pas dans ce HTML, un
   propos vrai aurait sans doute été refusé comme « contredit ». Les lots de la voie B refusaient déjà ces
   hébergeurs (S37a, `MEDIA_AND_SOCIAL_HOSTS`) ; le formulaire, non.
2. **Le moment n'était montré nulle part.** Le principe 1 de `CLAUDE.md` demande l'horodatage de toute citation
   audio ou vidéo. La page d'une prise de parole, la recherche, la chronologie d'une personne et le profil d'un
   contributeur menaient à la vidéo entière, sans son moment.
3. **Le modérateur n'avait aucun lien vers le moment** : il lisait « 1:05 – 1:30 » et devait s'y rendre à la main.
4. **La liste blanche des enregistrements** (une tâche de la fiche) : les contrôles d'un audio ou d'une vidéo ne
   disaient pas si son éditeur était au registre.

Les formats de lien à un moment ont été vérifiés le 24 décembre 2026 :

- Vimeo documente `#t=1m42s` et les secondes seules (`#t=65s`) dans son centre d'aide (« Start playback at a
  specific timecode ») ;
- YouTube produit `t=65` avec l'option « Commencer à » de son partage ;
- un fichier son ou vidéo suit les Media Fragments du W3C (`#t=65`) ;
- Dailymotion ne documente un temps de départ que pour son lecteur intégré (`startTime`), pas pour ses pages ⚠️ :
  non retenu ; SoundCloud n'a pas été vérifié ⚠️ : non retenu.

## Options envisagées

1. **Brancher une transcription locale (Whisper, par `transformers`, déjà dans l'extra `ml`)** :
   - pour : une vérification automatique, sans service payant ;
   - contre :
     - le serveur devrait télécharger le son ; YouTube, où se trouve l'essentiel des vidéos politiques, reste
       interdit, donc la relecture humaine resterait le chemin principal ;
     - il faudrait ffmpeg, un modèle de plusieurs Go, et l'évaluation sur 40 cas de la fiche ;
     - le choix d'un modèle et d'un coût relève du suivi de l'ADR-0031, pas de cette étape.
2. **Relecture humaine seule, sans rien de plus** (l'état avant S22) :
   - pour : rien à écrire ;
   - contre : le trou du point 1, le principe 1 non tenu, un modérateur sans lien vers le moment.
3. **Relecture humaine, complétée** (retenue) :
   - pour : le chemin de l'ADR-0031 est fermé de bout en bout ;
   - pour : le moment est montré partout où une citation l'est ;
   - pour : aucun service, aucune dépendance, aucune migration ;
   - contre : chaque son et chaque vidéo demande une personne ;
   - contre : la liste des hébergeurs n'est jamais complète.

## Décision

Option 3 :

1. **Un enregistrement se propose comme un enregistrement.**
   - Une adresse d'un hébergeur de vidéos ou de sons (`domain/recordings.py`, `RECORDING_HOSTS` : YouTube et ses
     autres noms, Dailymotion, Vimeo, france.tv, les vidéos de l'Assemblée et du Sénat, Twitch, Rumble, TikTok,
     SoundCloud, Spotify, Deezer, Apple Podcasts, Ausha, Acast, et leurs sous-domaines) ne se propose qu'en audio ou
     en vidéo.
   - Sinon, le formulaire la refuse sur `source.kind`, motif `recording_kind`.
   - Les lots refusent les mêmes hébergeurs, plus les réseaux sociaux (`SOCIAL_HOSTS`), comme avant.
2. **Le serveur ne lit jamais un enregistrement.**
   - Une telle adresse enregistrée comme un texte (avant la règle, ou par un autre chemin) n'est jamais lue.
   - `schema_valid` échoue avec le code `recording_address_not_a_recording`, et la contribution est refusée, comme
     une adresse de X qui n'est pas celle d'un tweet.
3. **La liste blanche des enregistrements.**
   - Les contrôles d'un audio ou d'une vidéo disent si son éditeur est au registre (`publisher_allowlist` :
     `registered`, `plain_http` ou `unknown_publisher`).
   - Un hébergeur de vidéos n'est l'éditeur de personne, quel que soit le compte qui a publié la vidéo.
   - La proposition attend un modérateur, quel que soit ce contrôle.
4. **Le moment n'est montré que pour un enregistrement.**
   - `recording_moment(kind, start_ms, end_ms)` donne le moment d'un audio ou d'une vidéo, et aucun pour un texte.
   - Un compte rendu de l'Assemblée garde en `start_ms` le moment de l'intervention dans la vidéo de la séance, mais
     sa source est le texte : ce moment ne lui est pas montré.
   - L'API donne `moment {start_ms, end_ms}` (ou `null`) sur la prise de parole, la carte d'un passage de la
     recherche (flux et résultat partagé), l'élément de chronologie et l'élément du profil d'un contributeur.
5. **Le lien au moment.**
   - Le site écrit le moment (« 1:05 – 1:30 ») et, quand l'hébergeur le permet, ajoute un lien « Ouvrir
     l'enregistrement à 1:05 » (`frontend/src/lib/recordings.ts`, `listenAt`) :
     - YouTube : `t=65` sur `/watch?v=` et `youtu.be` ;
     - Vimeo : `#t=65s` sur la page d'une vidéo ;
     - un fichier son ou vidéo : `#t=65`.
   - Ailleurs, le lien de la source reste tel quel, et le moment est écrit à côté.
   - Le lien s'ouvre au début donné par le contributeur, arrondi à la seconde inférieure, pas 20 s avant : un lecteur
     qui clique « 1:05 » attend 1:05, et le modérateur peut revenir en arrière.
   - Le même composant sert au modérateur et aux pages publiques.

## Conséquences

- Positives :
  - le chemin de l'ADR-0031 est éprouvé de bout en bout : une vidéo proposée attend, le modérateur l'ouvre au moment
    donné, l'approuve, et la page publiée montre le moment (test de bout en bout
    `frontend/tests/e2e/recording.spec.ts`) ;
  - aucune requête du serveur vers YouTube ni vers un autre hébergeur d'enregistrements, même pour une adresse mal
    déclarée ;
  - le principe 1 est tenu partout où une citation d'un enregistrement s'affiche.
- Négatives / dettes :
  - chaque son et chaque vidéo demande une personne : la file grossit avec eux ;
  - un enregistrement sur un hébergeur absent de la liste, déclaré comme un texte, est encore lu comme une page.
    De même, un lien court qui redirige vers YouTube est lu jusqu'à YouTube : le lecteur de pages ne s'arrête que
    devant X ;
  - les formats de lien au moment dépendent de YouTube et de Vimeo ; s'ils changent, le lien ouvre l'enregistrement
    à son début ;
  - le critère de la fiche (« 40 cas, WER calibré, faux positifs ≤ 2 % ») n'est pas mesurable sans transcription : il
    part avec elle.
- Suivi (conditions pour réviser cette décision) :
  - brancher la transcription quand un coût sera accepté (Voxtral) ou un modèle local choisi (suivi de
    l'ADR-0031) : alors l'alignement sur la transcription, le seuil calibré sur 40 cas, et un son ou une vidéo qui
    ne demande plus l'attestation « lu tel quel à la source » (suivi de l'ADR-0036) ;
  - arrêter le lecteur de pages devant un hébergeur d'enregistrements après une redirection, comme devant X ;
  - ajouter Dailymotion et SoundCloud au lien au moment quand leurs pages documentent un format.
