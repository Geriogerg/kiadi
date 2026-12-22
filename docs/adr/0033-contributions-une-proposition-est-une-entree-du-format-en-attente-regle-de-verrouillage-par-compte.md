# 0033. Contributions : une proposition est une entrée du format qui attend ses vérifications, une règle de verrouillage par compte (S20)

- Statut : proposed (point 3 amendé par ADR-0037 pour les lots d'import : le `payload` d'un lot est un document
  `paroles.import_batch/1` de plusieurs entrées, sous la licence que déclare l'importateur)
- Date : 2026-12-17
- Décideur(s) : mainteneur

## Contexte
S20 ouvre la contribution aux comptes de S19 (ADR-0032) : « `POST /v1/contributions` (types `add_source` et
`add_statement`) ; schémas de payload versionnés ; URL obligatoire, horodatage obligatoire pour l'audio et la vidéo,
aucun fichier téléversé ; quotas par niveau de réputation ; état visible par le contributeur ; contenus en attente
jamais publics » (`docs/05-roadmap.md`, S20). La V2 se teste d'abord en local, le mainteneur jouant un contributeur
(ADR-0031).

Ce qui existe et contraint le choix :
- **aucune vérification encore** : lire la source, retrouver la citation, l'archiver viennent avec S21 ; aucune file
  de tâches n'est installée (Procrastinate, prévu par ADR-0006, ne l'est pas) ;
- **`decide_publication`** (`backend/src/paroles/domain/contribution.py`) publie une contribution communautaire comme
  `unverifiable` (publique, hors de la recherche par défaut) dès qu'aucun contrôle de citation n'a réussi. Appelée au
  moment de la soumission, avec les seuls contrôles possibles sans lire la source (schéma, personnalité publique,
  doublon, éditeur), elle publierait **toute** proposition de texte, sans que la source ait été lue. Cela contredit
  ADR-0009 (« les contributions non vérifiables d'un nouveau compte restent masquées »), `03-architecture.md` §3.7.4,
  le critère de S24 (« contribution valide jusqu'à `awaiting_review` ») et le sens public de « Non vérifiable » (« la
  source n'a pas pu être lue », `docs/methodology.md`) ;
- **le format d'entrée est le contrat** (ADR-0011, `docs/11-format-entree.md`) : tout propos entre par une entrée
  `paroles.statement/1`, « une contribution d'utilisateur produit une entrée de ce format », et l'export relit
  `attribution` et `provenance` dans le `payload` de la contribution ;
- **les comptes** (ADR-0032) : session par cookie, origine vérifiée sur les routes qui changent un état, suppression
  par anonymisation, ordre de verrouillage « adresse, liens, compte » ;
- les tables `reputation` et `user_stats` existent sans aucune donnée ni logique (niveaux et privilèges : S27, V3).

Le plan a été relu par trois critiques indépendantes avant d'écrire le code. En écrivant le test « rien en attente
n'est public », un défaut antérieur est apparu : une entrée d'import retenue pour relecture réécrivait la source
qu'elle partage avec des propos publics (titre, éditeur), visibles aussitôt sur la frise.

## Options envisagées
**Ce que devient une proposition avant S21**
1. **Décider à la soumission** avec les contrôles disponibles : publication immédiate ; mais tout serait publié
   `unverifiable` sans lecture de la source (voir le contexte).
2. **Tout envoyer en relecture** (`awaiting_review`, par un contrôle `needs_review`) : rien de public ; mais l'état
   prétendrait qu'un contrôle a eu lieu, et aucune route de modération n'existe avant S25.
3. **Garder la proposition en `submitted`**, file d'attente de S21, sans créer de source, de propos ni de passage :
   rien de public par construction, retrait possible (la machine à états ne l'autorise que depuis `submitted`) ; mais
   S20 seul ne publie rien.

**Ce qui est gardé**
1. Un schéma propre à l'API, converti en entrée par S21 : deux formats à faire vivre, une conversion différée.
2. **L'entrée elle-même**, construite et validée à la soumission : un seul format, l'export fonctionne, S21 l'écrit
   comme un import.

**Quotas**
1. Par niveau de réputation : aucune donnée de réputation n'existe.
2. **Un quota par compte**, réglable.

**Verrouillage**
1. Un verrou consultatif par compte : sérialise les soumissions, mais n'empêche pas d'écrire pour un compte supprimé
   entre-temps (l'insertion attend la suppression, puis réussit sur la ligne anonymisée).
2. **La ligne du compte**, tenue `FOR NO KEY UPDATE`, puis relue : attend une suppression et la voit.

## Décision
Option 3, l'entrée elle-même, un quota par compte, la ligne du compte.

1. **Rien n'est publié en S20.** Une proposition est une contribution en `submitted` : la file de S21, qui la
   vérifiera, la décidera par `decide_publication` et l'écrira par le chemin de l'import. Aucune ligne `source`,
   `statement` ni `passage` n'est créée ; aucune file de tâches n'est installée (S21 choisira comment les
   vérifications tournent).
2. **Un seul type, `add_statement`, version 1** (`payload_schema_version`). `add_source` est abandonné : une source
   n'a pas de visibilité et la décision porte sur un propos ; une source entre avec les mots qu'on y cite.
3. **Le `payload` est une entrée `paroles.statement/1`** (`domain/contribution_entry.py`). Le corps envoyé :
   `{kind, version, person_id, text, language, spoken_at?, source: {url, kind}, timestamp?: {start_ms, end_ms}}`. Le
   serveur fixe le reste : licence `all-rights-reserved` (une courte citation garde les droits de sa source),
   attribution `manual`, provenance `{adapter: "contribution", adapter_version: "1", retrieved_at: <soumission>}`. La
   personne est nommée par le QID d'une personne active ; une personne inconnue, proposée ou refusée reçoit la même
   réponse. Ni titre, ni date de publication, ni `publisher_domain` : la confiance d'un éditeur vient du registre,
   au moment de la décision (S21).
4. **Règles**, vérifiées dans le domaine :
   - la source est **la page d'un site public** : http ou https ; un nom de domaine en ASCII (un nom accentué sous sa
     forme `xn--`), d'au moins deux étiquettes, la dernière en lettres ; refusés : une adresse IP sous toute forme
     (`127.1`, `0x7f.0.0.1`, `2130706433`, IPv6), un port, un nom d'utilisateur, un point final, les noms réservés ou
     locaux (`localhost`, `.local`, `.internal`, `.test`, `.example`, `.invalid`, `.onion`, `.home.arpa`…). Elle est
     gardée telle qu'un lecteur la taperait : schéma et hôte en minuscules, sans fragment, `/` pour un chemin vide,
     sans les paramètres de partage (`utm_*`, `fbclid`, `gclid`, `si`…). Ces règles ne remplacent pas la protection
     contre les requêtes forgées au moment de lire la page (S21) ;
   - l'audio et la vidéo exigent leur moment (`timestamp`, en millisecondes, dans une journée) ; un texte n'en a pas ;
   - la citation fait au plus `PAROLES_CONTRIBUTION_MAX_QUOTE_CHARS` caractères (3 000 ; ⚠️ la longueur d'une
     « courte citation » est à confirmer avec le juriste) ;
   - **aucun fichier** : un champ inconnu (`file`, `attachment`, `media`…) est refusé, un envoi multipart aussi, un
     corps trop gros reçoit 413 ;
   - un refus répond 422 sur le champ en cause, sous la forme d'une validation refusée (`FieldRefusedError`), et ne
     répète jamais la valeur envoyée (le format d'entrée ne la répète plus non plus : `hide_input_in_errors`).
5. **Quatre routes de session** : `POST /v1/contributions` (201 et `Location`), `GET /v1/contributions` (les siennes,
   les plus récentes d'abord, par pages de 20, 50 au plus, curseur opaque sur `(created_at, id)`),
   `GET /v1/contributions/{id}` (celle d'un autre compte répond le même 404 qu'un identifiant inconnu),
   `POST /v1/contributions/{id}/withdrawal`. Elles lisent la session ; celles qui changent un état vérifient
   l'origine ; aucune réponse, ni aucun refus, n'est gardée par un cache ni indexée. Les points 7 et 8 d'ADR-0032
   valent pour elles : ce sont des « routes de session », avec celles du compte.
6. **Quota** : 20 contributions par compte sur 24 heures (`PAROLES_CONTRIBUTION_LIMIT`,
   `PAROLES_CONTRIBUTION_WINDOW_S`), quel que soit leur sort : retirer n'en libère pas. Au-delà : 429 et `Retry-After`.
   Les niveaux de réputation et une limite par client attendent S21.
7. **Retrait** : seulement depuis `submitted`, par la machine à états du domaine (`apply(WITHDRAW)`), avec l'heure et
   le motif « withdrawn by its contributor » ; sinon 409, et la contribution reste comme elle est.
8. **Règle de verrouillage** : tout changement des contributions d'un compte tient d'abord la ligne du compte
   (`users.hold`, `FOR NO KEY UPDATE`), relit `deleted_at`, puis verrouille ce qu'il change. Deux changements d'un
   même compte se font l'un après l'autre (le quota compte juste) ; deux comptes ne s'attendent jamais ; ce qui ne
   fait que pointer vers le compte (une nouvelle session) s'écrit pendant ce temps. Un changement qui attendait
   derrière la suppression de son compte la voit, répond 401 et n'écrit rien. La suppression prend l'adresse, les
   liens, le compte (`FOR UPDATE`), puis **retire les contributions qui attendent** (`submitted`, dans l'ordre de
   leurs identifiants, motif « withdrawn: its account was deleted »), puis efface les sessions ; celles que les
   vérifications ont déjà prises restent, sous le pseudonyme anonyme (point 12 d'ADR-0032). Le travail de S21 suivra
   le même ordre.
9. **Ce qui a été envoyé ne change jamais** : la migration 0033 limite le droit `UPDATE` du rôle applicatif sur
   `contribution` à `status`, `decided_at` et `decision_reason` (le dépôt n'écrit plus que ces colonnes,
   `set_status`) et remplace l'index du contributeur par `(contributor_id, created_at, id)`, qui sert la liste et le
   quota.
10. **Rien en attente n'est public** : un test classe chaque route de l'API (une route nouvelle non classée le fait
    échouer), lit chaque route publique et l'export avant et après l'ajout de tout ce qui attend (entrées d'import
    retenues sur une source partagée, propos communautaire masqué, contribution soumise, personne proposée) et
    vérifie que rien n'a changé ; les formulaires répondent pour ce qui attend comme pour un identifiant inconnu. Le
    défaut trouvé est corrigé : ce qu'une entrée dit de sa source n'est écrit que par une entrée que ses
    vérifications publient, mots inchangés compris, et jamais tant que son propos attend une relecture (un propos
    masqué par un modérateur prend la correction de sa source et reste masqué, S15).
11. **Pseudonymes libérés** (question laissée ouverte par ADR-0032) : un pseudonyme libéré par une suppression est
    retiré pour toujours, gardé sous forme d'empreinte HMAC (`PAROLES_AUTH_SECRET`), jamais en clair. À construire
    avec S21, avant la première publication d'une contribution. Le profil public, `POST /v1/persons` et la nouvelle
    acceptation des CGU passent à S24.

## Conséquences
- Positives :
  - ce qui attend n'est public nulle part, par construction : aucune ligne lisible n'existe avant la décision ;
  - un seul format : une contribution s'exporte et s'écrira comme un import ; S21 n'a rien à convertir ;
  - le contributeur suit ses propositions et peut retirer ce qui attend ; ce qu'il a envoyé ne peut plus changer,
    même par un défaut du code (droits de la base) ;
  - l'ordre des verrous est éprouvé par des tests de concurrence (soumissions simultanées, retrait, suppression).
- Négatives / dettes :
  - S20 seul ne publie rien : le contributeur voit « submitted » jusqu'à S21, et pas encore de résultat de
    vérification (l'« état visible » se limite au statut) ;
  - un quota unique, sans niveau de réputation ni limite par client ;
  - une contribution ne garde que sa dernière décision, pas la trace de ses transitions (S21 l'écrira dans l'audit) ;
  - la durée de conservation des contributions retirées ou refusées reste à fixer (`docs/legal/retention.md`) ;
  - les CGU disent encore qu'on ne peut pas ajouter un propos : c'est vrai tant que l'interface ne l'ouvre pas (S24,
    qui les changera avec une nouvelle acceptation) ; ⚠️ la licence des contributions (point 16 de la checklist)
    n'est pas tranchée.
- Suivi :
  - S21 : vérifications et décision à partir de `submitted`, file de travail suivant la règle de verrouillage, niveau
    « régulier » et limite par client, trace des transitions, `verification_check` en ajout seul, retrait des
    pseudonymes ;
  - S24 : interface, profil public, contributions dans l'export du compte, CGU ; S25 : relecture de
    `awaiting_review` ;
  - revoir les chiffres du quota (20 par jour) après les essais en local.
