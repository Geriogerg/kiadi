# 11. Format d'entrée des données (v1)

> Décision : [ADR-0011](adr/0011-format-entree-unique-jeu-assemblee.md). Ce document est le **contrat** : toute prise de
> parole entre dans la base sous ce format, qu'elle vienne d'un adaptateur de source, d'un jeu de données préparé
> ailleurs ou, à partir de la V2, de la contribution d'un utilisateur. Les modèles Pydantic du code et le JSON Schema
> généré à partir d'eux font foi en cas d'écart ; ce document doit alors être corrigé.

## 11.1 Principe

```mermaid
flowchart LR
    A[Grande base externe] -->|adaptateur| F
    B[Jeu de données au format] --> F
    C[Contribution d'un utilisateur, V2] --> F
    F[Fichier JSON Lines<br/>paroles.statement/1] --> V[paroles import :<br/>validation complète]
    V --> P[Contribution → Vérification → Publication]
    P --> DB[(source, statement, revision)]
```

- **Un seul chemin d'entrée.** Rien n'écrit une prise de parole en base sans passer par ce format et par
  `paroles import` (ou, en V2, par l'API de contribution, qui produit la même entrée).
- **Une ligne = une prise de parole** : les mots d'**une** personne, dans **une** source, mot pour mot.
  Les questions d'un journaliste, les interruptions et les propos rapportés ne sont jamais des entrées.
- **Le fichier décrit, le pipeline décide.** Une entrée ne fixe jamais `verification_level`, `layer` ni `visibility` :
  ils viennent du contributeur (robot ou personne), du registre des éditeurs et des vérifications automatiques (ADR-0009).

## 11.2 Le fichier

- Encodage **UTF-8** sans BOM ; une entrée JSON par ligne (JSON Lines) ; les lignes vides sont ignorées.
- Limites (réglables, `PAROLES_IMPORT_MAX_LINE_BYTES`, `…_TEXT_CHARS`, `…_DEPTH`, `…_FILE_BYTES`) : 1 Mo par ligne,
  100 000 caractères pour `text`, profondeur JSON de 5, 2 Go par fichier. Le fichier est lu en flux, jamais chargé
  en entier ; au plus 1 000 erreurs sont rapportées.
- **Tout ou rien à la validation** : `paroles import` valide toutes les lignes, puis vérifie que chaque personne
  existe et est active, avant d'écrire quoi que ce soit. Une seule erreur, et rien n'est importé ; le rapport donne
  pour chaque erreur le numéro de ligne, le champ et la raison. `--dry-run` s'arrête après ces vérifications.
- L'écriture se fait ensuite par lots validés un à un ; une importation interrompue se relance sans créer de doublon
  (voir 11.5).
- **Une importation à la fois.** Deux importations simultanées des mêmes sources peuvent se heurter aux index
  uniques : le lot concerné est annulé et la commande s'arrête, sans doublon ; il suffit de la relancer.

## 11.3 Une entrée

Exemple **fictif** (personne, texte et adresses inventés) :

```json
{
  "format": "paroles.statement/1",
  "person": {"wikidata_qid": "Q123456789"},
  "text": "Texte d'exemple : ces mots sont inventés pour illustrer le format.",
  "language": "fr",
  "spoken_at": "2026-11-26",
  "source": {
    "url": "https://exemple.example/compte-rendu/42",
    "kind": "parliament_record",
    "external_id": "CR-42",
    "title": "Compte rendu de la séance n° 42",
    "published_at": "2026-11-28",
    "publisher_domain": "exemple.example",
    "license": "etalab-2.0"
  },
  "locator": {"char_start": 1200, "char_end": 1266, "start_ms": 959100, "end_ms": 991400},
  "attribution": {"method": "metadata", "evidence": "id_acteur=PA000000"},
  "provenance": {
    "adapter": "an-syceron",
    "adapter_version": "1",
    "source_record_id": "4239899",
    "retrieved_at": "2026-12-02T10:00:00+00:00"
  }
}
```

| Champ | Obligatoire | Règle |
|---|---|---|
| `format` | oui | Exactement `paroles.statement/1`. |
| `person.wikidata_qid` | oui | `Q` suivi de chiffres. La personne doit déjà exister et être active (registre). **Jamais un nom** : la résolution d'un nom appartient à l'adaptateur. |
| `text` | oui | Les mots exacts de la personne, non vides, normalisés en Unicode NFC (voir 11.6). |
| `language` | oui | Étiquette BCP-47 (`fr`, `en`, `fr-BE`…) : la langue dans laquelle les mots ont été prononcés ou écrits. |
| `spoken_at` | non | `AAAA`, `AAAA-MM` ou `AAAA-MM-JJ`. La forme donne la **précision** (année, mois, jour) : on n'écrit jamais un jour ou un mois que la source n'indique pas. Absent si la date est inconnue. |
| `source.url` | oui | URL absolue `http(s)` de l'original. |
| `source.kind` | oui | Une valeur de `SourceKind` : `speech_text`, `parliament_record`, `audio`, `video`, `press_article`, `social_post`. |
| `source.external_id` | non | Identifiant de la source chez son producteur. Sert à reconnaître la source (voir 11.5). |
| `source.title` | non | Titre de l'original. |
| `source.published_at` | non | Même forme que `spoken_at`. |
| `source.publisher_domain` | non | Domaine de l'éditeur. Le niveau de confiance vient **uniquement** du registre `publishers.yaml` ; un éditeur absent du registre est traité comme non vérifié. |
| `source.license` | oui | Une des valeurs connues : `etalab-2.0`, `cc-by-4.0`, `cc-by-sa-4.0`, `cc0-1.0`, `all-rights-reserved`. Sans licence, on ne sait pas ce qu'on peut republier : l'entrée est refusée. Avec `all-rights-reserved`, seule la citation est conservée (jamais le reste de l'original). |
| `locator` | non | Où se trouvent les mots dans la source. `char_start`/`char_end` : position dans le texte de la source ; `start_ms`/`end_ms` : position dans l'audio ou la vidéo. Chaque paire est complète ou absente, avec `0 ≤ début < fin`. |
| `attribution.method` | oui | Comment la personne a été identifiée : `metadata` (identifiant officiel de la source), `manual` (vérifiée par une personne), `text_cues`, `voiceprint` (proposées par un modèle). |
| `attribution.evidence` | non | Ce qui fonde l'attribution (par exemple l'identifiant officiel de l'orateur). |
| `provenance.adapter` | oui | Nom de l'adaptateur ou de l'outil qui a produit l'entrée (`an-syceron`, `manual`…). |
| `provenance.adapter_version` | oui | Version de cet adaptateur. |
| `provenance.source_record_id` | non | Identifiant de l'enregistrement d'origine (paragraphe, ligne…). Obligatoire pour un import en masse. |
| `provenance.retrieved_at` | oui | Date et heure de récupération, avec fuseau (RFC 3339). |

Tout autre champ est refusé (un champ mal orthographié ne doit pas être ignoré en silence).

## 11.4 Ce que fait le pipeline

1. Valide la ligne (11.3, 11.6) et vérifie que la personne existe et est active.
2. Crée ou met à jour l'éditeur à partir du registre (s'il y figure), puis crée ou retrouve la `source` (11.5).
3. Si la prise de parole existe déjà à l'identique : rien. Sinon, crée une `Contribution` `add_statement` (nouvelle
   entrée) ou `correct_statement` (entrée modifiée à la source), dont le contenu (`payload`) est l'entrée telle que
   reçue. Contributeur : le compte robot de l'adaptateur (`bot:an`…) pour un import en masse ; l'utilisateur en V2.
4. Enregistre ses vérifications automatiques (`verification_check`, moteur `paroles-import`) : `schema_valid`,
   `public_figure` (personne active du registre), `publisher_allowlist` (éditeur présent dans le registre),
   `duplicate`.
5. Décide du niveau de vérification et de la visibilité selon l'ADR-0009 : un éditeur officiel du registre donne
   `official` et public ; un éditeur absent du registre met l'entrée en attente de revue, masquée.
6. Crée la `statement`, ou la révise si la correction est publiée ; chaque écriture laisse une révision (auteur,
   motif, contribution). Une importation s'écrit par lots, une transaction par lot.

## 11.5 Réimporter

- Une source est reconnue par `(source.kind, source.external_id)`, ou par son `url` normalisée sans `external_id`.
- Une entrée est reconnue par `(source, provenance.source_record_id)`, ou par `(source, empreinte SHA-256 du texte
  normalisé)` sans `source_record_id`. Deux index uniques partiels de la table `statement` garantissent cette règle
  (migration 0008). Sans `source_record_id`, un texte modifié à la source ne peut pas être reconnu : il donne une
  nouvelle prise de parole.
- Réimporter une entrée identique ne change rien. Une entrée reconnue dont le contenu a changé (correction à la source)
  crée une **révision** de la prise de parole existante, jamais un doublon.
- Une entrée que ses vérifications retiennent attend un modérateur, qui la décide sur le site (S35b, ADR-0041) :
  - elle n'attend **qu'une fois** : la réimporter ne l'ajoute pas de nouveau, même téléchargée un autre jour ou produite
    par une autre version de l'adaptateur (`retrieved_at` et `adapter_version` ne comptent pas) ;
  - une entrée plus récente de la même prise de parole **remplace** celle qui attendait ;
  - si seule la source change, ce changement attend une fois pour toutes les prises de parole de la source ;
  - une entrée **refusée** ne revient pas et n'est jamais publiée par un import, même si son éditeur devient officiel :
    elle est comptée `withheld`. D'autres mots de la même prise de parole reviennent devant un modérateur ;
  - une entrée qui attendait seulement que son éditeur soit officiel est publiée par l'import suivant, une fois l'éditeur
    au registre.
- Une prise de parole écrite par une contribution (couche `community`, S21) a pour `source_record_id` l'identifiant
  de sa contribution. Un import ne la révise jamais : l'entrée qui la rencontre est comptée `withheld`, et rien n'est
  écrit, ni la prise de parole ni sa source.
- La même citation venue de deux sources différentes donne deux prises de parole, chacune liée à sa source.
  Les regrouper à l'affichage est une question d'interface, pas de données.

## 11.6 Sécurité du contenu

| Risque | Règle (chacune a son test) |
|---|---|
| Script ou HTML dans un texte | Le texte est du texte brut, stocké tel quel et **toujours échappé** à l'affichage ; aucun rendu HTML d'un contenu importé. |
| Caractères invisibles qui changent ce qu'une citation paraît dire | Normalisation NFC ; refus, dans **tous** les champs texte, des caractères de contrôle (U+0000 à U+001F sauf saut de ligne et tabulation, U+007F à U+009F ; un saut de ligne s'écrit U+000A seul), des marques et contrôles de direction (U+061C, U+200E, U+200F, U+202A à U+202E, U+2066 à U+2069) et des caractères de largeur nulle (U+200B à U+200D, U+FEFF). Les espaces insécables de la typographie française (U+00A0, U+202F) sont acceptées. ⚠️ U+200C et U+200D sont légitimes en persan et dans les écritures indiennes : à revoir avant d'ouvrir ces langues (nouvelle version du format). |
| Instructions cachées dans une citation (injection de prompt) | Les citations sont transmises aux modèles comme des données, jamais comme des instructions ; sorties structurées ; la vérification mot pour mot de la synthèse (ADR-0010) s'applique. |
| Fichiers énormes ou malveillants | Limites de 11.2, lecture en flux. Les adaptateurs lisent le XML sans entités externes. |
| Adresse interne dans une URL de source | Quand la page d'une source est lue (vérification d'une contribution, S21), seules les adresses publiques sont jointes, à chaque redirection aussi, avec des limites de taille et de durée : voir ci-dessous. |
| Un fichier qui se déclare « officiel » | Impossible : les champs de confiance n'existent pas dans le format (11.1). |

**Comment la page d'une source est lue** (S21, ADR-0034 points 13, 16 et 17 ; `adapters/web/fetch.py`). Pour
vérifier une contribution, le site télécharge la page de sa source, avec ces règles :
- **des adresses publiques seulement** : le nom du site est cherché une fois, et la page n'est demandée que si toutes
  les adresses trouvées sont publiques (ni réseau privé ou local, ni adresse réservée ; une IPv4 cachée dans une IPv6,
  NAT64 compris, est vérifiée elle aussi ; les tunnels 6to4 et Teredo sont refusés). La connexion part vers l'adresse
  vérifiée, et le chiffrement (TLS) se fait au nom du site. Aucun proxy ; seulement http et https sur leurs ports
  habituels, sans nom ni mot de passe dans l'adresse ;
- **robots.txt est respecté** (RFC 9309) : il est lu pour chaque site sous le nom `paroles-verifier` et gardé une
  heure ; une page qu'il interdit n'est pas demandée ; seuls ses 500 premiers Kio sont lus (la RFC le permet) ;
- **un seul site** : 5 redirections au plus, suivies une à une, sans quitter le site (avec ou sans `www.`, de http
  vers https) ; chacune repasse par toutes les règles ;
- **des limites** : 20 secondes pour tout, 5 Mo au plus (reçus, et une fois décompressés), des pages HTML seulement,
  2 secondes entre deux demandes au même site ; le robot dit qui il est (`paroles-verifier/<version> (+<adresse de
  contact>)`). Réglages `PAROLES_FETCH_*` et `PAROLES_ROBOTS_CACHE_S` ;
- **le texte est lu comme un navigateur le lit** (norme WHATWG des encodages), puisque la citation a été copiée
  depuis un navigateur : une page annoncée en « iso-8859-1 » est lue en windows-1252 (ses apostrophes courbes, ses
  « œ » et ses « € » restent ce qu'ils sont), une marque d'ordre des octets (BOM) passe avant tout ; un encodage
  qu'aucune page n'utilise est ignoré, et la page est lue en UTF-8 ;
- **une adresse X** (x.com, twitter.com, t.co et les noms en dessous) n'est jamais lue comme une page, ni au départ
  ni après une redirection : un tweet est lu par oEmbed (ADR-0034, point 14 ; voir « Un tweet » en 11.10) ;
- **la page n'est jamais servie** : elle sert à vérifier les mots ; sa copie, quand elle est gardée, reste privée
  (ADR-0034, point 9).

Un échec ne garde qu'un code fixe (`private_address`, `robots_disallow`, `too_large`…), jamais l'adresse ni le texte
d'une erreur.

## 11.7 Exporter

`paroles export --out FICHIER` écrit les prises de parole publiques (y compris celles étiquetées invérifiables, qui
sont publiques) au même format, champs dans l'ordre de
l'exemple de 11.3. Importer un fichier puis l'exporter redonne le même fichier, octet pour octet (test de bout en
bout) : c'est le test d'aller-retour du format, et la base de la portabilité des données (ODbL). L'attribution et la
provenance viennent de la contribution qui a écrit l'état actuel de la prise de parole.

## 11.8 Versions

- La version est dans `format` (`paroles.statement/1`). Tout changement du format crée une nouvelle version ;
  une version publiée ne change plus et reste lisible par `paroles import`.
- Le JSON Schema de la v1 est publié dans `docs/schemas/statement-1.json`, généré par
  `cd backend && uv run paroles data schema > ../docs/schemas/statement-1.json` ; un test vérifie qu'il est identique
  aux modèles du code.
- Ajouter une source qui ne rentre pas dans la v1 se discute d'abord : adapter l'adaptateur, sinon une nouvelle
  version du format, avec un ADR.

## 11.9 Qui peut importer

- **Import en masse** (`paroles import`) : réservé au mainteneur, en ligne de commande (ADR-0011) ; la communauté
  passe par un fichier déposé (ci-dessous) ou par un adaptateur proposé par *pull request* (11.10, ADR-0031).
- **Contribution unitaire** d'un utilisateur : V2 seulement, avec les comptes, la modération et la vérification
  automatique (S19 à S25). Depuis S20 (ADR-0033), `POST /v1/contributions` construit et valide l'entrée au moment
  de la soumission (`domain/contribution_entry.py`) et la garde dans la contribution ; depuis S21, le worker la
  vérifie et l'écrit (ADR-0034) ; voir l'adaptateur `contribution` ci-dessous.
- **Fichier déposé par un importateur** (S37a, voie B d'ADR-0031, ADR-0037) : un compte de personne qui a le rôle
  `importer` (`paroles admin add-importer HANDLE`) envoie un fichier de ce format depuis `/importer`
  (`POST /v1/imports?licence=…`, les octets tels quels, `application/x-ndjson`). Le serveur le lit avec le même code
  que `paroles import` (11.2 et 11.6 : marque d'ordre des octets et UTF-8 invalide refusés), sous des plafonds plus
  bas : 4 Mio (`PAROLES_IMPORT_UPLOAD_MAX_BYTES`), 5 000 lignes (`PAROLES_IMPORT_UPLOAD_MAX_ENTRIES`). Chaque ligne
  suit aussi les règles d'une contribution (ADR-0033 point 4) : une page publique, jamais une adresse de X ni un
  `social_post`, jamais `audio` ni `video`, ni l'adresse d'un hébergeur connu de vidéos, de sons ou de réseaux
  sociaux quelle que soit la nature déclarée (`MEDIA_AND_SOCIAL_HOSTS`, `kind_not_in_batch`) ; `source.license` égale à la licence déclarée pour le fichier ;
  `publisher_domain` absent ou celui du registre pour l'adresse ; ni `source.title` ni `source.published_at`
  (`field_not_in_batch` : un lecteur les verrait, et l'échantillon ne relit que les mots), ni `locator.start_ms` ni
  `locator.end_ms` (`field_not_in_batch` : un lot ne porte que des textes) ; au plus 3 000 caractères sous
  `all-rights-reserved` ; pas deux fois les mêmes mots sur la même page, ni un même `external_id` à deux adresses
  (`source_elsewhere_in_file`) ; une page que le site montre déjà comme une source d'une autre nature est refusée
  (`source_kind_differs`). Une erreur refuse tout le fichier, avec un
  rapport (ligne, champ, code d'une liste fermée `EntryErrorCode`). Les entrées validées forment un **lot** : une
  contribution `import_batch` dont le `payload` est un document `paroles.import_batch/1`
  (`{format, licence, entries: [{line, entry}], skipped: [line…]}`, `domain/import_batch.py`) ; le fichier n'est pas
  gardé. Le travailleur vérifie un échantillon ; une personne de la modération accepte ou refuse le lot entier ; les
  lignes publiées le sont au niveau `sample_checked`, chacune par une contribution `add_statement` qui nomme son lot
  (`batch_id`).
- **Adaptateur proposé par une _pull request_** (S37b, voie A d'ADR-0031, ADR-0038) : relu, puis lancé par le
  mainteneur sous le compte robot de sa source (`paroles admin add-bot bot:<source>`, puis
  `paroles import FICHIER --as bot:<source>`) ; voir « Proposer un adaptateur » en 11.10.

## 11.10 Adaptateurs

Un adaptateur lit une source et écrit des entrées ; il n'écrit jamais en base (il peut seulement lire quelles
personnes existent). Chacun a sa commande `paroles adapt <source>`, ses tests sur des fixtures synthétiques, et un
test `slow` sur les données réelles locales quand elles existent. Depuis S37b, un contrat d'`import-linter` interdit
à `paroles.adapters.sources` d'importer `paroles.adapters.db`, `paroles.application`, `sqlalchemy` ou `psycopg` :
seule la commande (`cli/adapt.py`) lit la base, pour savoir quelles personnes sont actives.

### Proposer un adaptateur (voie A, S37b, ADR-0031 et ADR-0038)

Un membre de la communauté qui sait programmer propose par une *pull request* l'adaptateur d'une source (les débats
du Sénat, du Parlement européen…). Le modèle à copier est l'adaptateur `exemple` (ci-dessous) : un module, une
commande, une fixture, des tests. La *pull request* contient :

- `backend/src/paroles/adapters/sources/<source>.py` : le module, avec ses constantes `ADAPTER` (le nom écrit dans
  `provenance.adapter`) et `ADAPTER_VERSION` (changée à chaque changement de ce qu'il écrit), et un rapport de ce
  qu'il laisse de côté ;
- sa commande `paroles adapt <source>` dans `backend/src/paroles/cli/adapt.py`, qui affiche ce rapport ;
- `backend/tests/fixtures/<source>/` : un court extrait (quelques prises de parole), avec un `README.md` qui dit d'où
  il vient, sous quelle licence, et ce qui y est inventé ;
- ses tests unitaires (`backend/tests/unit/test_<source>_adapter.py`) et un test d'intégration de bout en bout
  (`adapt`, puis `import` deux fois sous `bot:<source>`, comme `test_adapt_exemple_then_import_as_its_bot_twice`) ;
- si la personne doit être retrouvée par un identifiant que le registre n'a pas encore (celui du Sénat…), un nouveau
  champ du registre se discute d'abord dans une issue : il demande une migration et une relecture du schéma ;
- les lignes de cette section et de `DATA_LICENSE.md` qui décrivent la source ; chaque commit signé
  (`git commit -s`, `CONTRIBUTING.md`).

**Liste de contrôle de la relecture** (le mainteneur la suit ; la *pull request* la recopie, voir
`.github/pull_request_template.md`) :

1. **Licence** : la source se republie (Licence Ouverte, CC BY, CC BY-SA, CC0) et `source.license` est la sienne ;
   une source tous droits réservés se discute d'abord dans une issue (droit de courte citation, point 16 de la
   checklist juridique).
2. **Aucune écriture en base** : le module n'importe ni la base ni le code d'application (`make lint` le vérifie),
   n'appelle aucun service, ne lit que le fichier que le mainteneur a téléchargé.
3. **Personne** : trouvée par un identifiant que la source donne (QID, identifiant officiel), jamais par un nom
   seul, et jamais par les `search_aliases` ; le nom de la source vérifié par `Person.is_named` (les noms
   d'attribution) ; une personne inactive ou inconnue ne reçoit aucun mot, et elle est comptée.
4. **Mots** : tels que la source les donne (seuls les espaces autour d'une cellule ou les blancs de mise en page
   partent) ; une didascalie, une interruption ou les mots d'un autre ne restent jamais dans une prise de parole ;
   aucune traduction.
5. **Dates et métadonnées** : aucune date, aucun titre ni aucun moment que la source ne donne pas ; une date connue
   à l'année ou au mois garde sa précision.
6. **Adresse** : chaque entrée pointe vers la page d'origine de la source, publique ; `publisher_domain` est le
   domaine de cette page, et l'éditeur entre dans `data/registry/publishers.yaml` dans la même *pull request*.
7. **Fixture** : courte, avec son README ; aucun texte complet d'un article ou d'une émission, aucune donnée
   personnelle, des orateurs fictifs si les tests prêteraient sinon les mots d'une personne réelle à un identifiant
   inventé.
8. **Tests** : chaque cas du rapport a son test ; le test de bout en bout passe ; `make lint`, `make test` et
   `make test-int` passent.

**Ce que fait le mainteneur ensuite**, avec les données réelles téléchargées dans `data/raw/` :

```bash
cd backend
uv run paroles admin add-bot bot:<source>      # une fois : le compte robot de la source
uv run paroles registry sync                   # les personnes de persons.yaml (l'import lit publishers.yaml)
uv run paroles adapt <source> … --out ../data/seed/<source>.jsonl
uv run paroles import ../data/seed/<source>.jsonl --as bot:<source> --dry-run
uv run paroles import ../data/seed/<source>.jsonl --as bot:<source>
uv run paroles index embed && uv run paroles topics assign
```

Les prises de parole d'un adaptateur entrent dans la couche `curated`, sous son compte robot, avec les contrôles et
la décision de publication de tout import (11.4) ; une source qui ne se prête pas à un adaptateur passe par un
fichier déposé (11.9, voie B).

### `exemple` : le modèle à copier (S37b)

Une source **inventée** : l'« Assemblée d'Exemple » publierait ses débats en un tableau CSV, une ligne par prise de
parole, sous la Licence Ouverte, à `exemple.example` (un domaine réservé aux exemples). Elle ne sert qu'aux tests et
au modèle : ses QID n'existent pas dans le registre, un import de ses entrées sur une vraie base s'arrête avant
d'écrire quoi que ce soit.

```bash
uv run paroles adapt exemple --csv tests/fixtures/exemple/debats.csv --out /tmp/exemple.jsonl \
  [--retrieved-at 2026-12-23T09:00:00+00:00]
```

- Colonnes : `seance`, `intervention`, `date` (`AAAA-MM-JJ`), `qid`, `orateur`, `texte`, `url`. Un fichier qui n'est
  pas en UTF-8, qui n'est pas un CSV lisible ou qui n'a pas toutes ces colonnes arrête la conversion.
- L'orateur est la personne **active** du registre de ce QID ; le nom de la colonne `orateur` doit être l'un de ses
  noms d'attribution, sinon la ligne est laissée de côté et comptée.
- `text` : la cellule `texte`, sans les espaces qui l'entourent ; `spoken_at` : `date` ; `source` : `url`, nature
  `parliament_record`, `external_id` = `seance`, éditeur `exemple.example`, licence `etalab-2.0` ;
  `attribution` : `metadata` (`qid=…`) ; `provenance.source_record_id` = `intervention`.
- Le rapport : lignes lues, prises de parole par personne, orateurs hors du registre, noms qui ne sont pas ceux du
  registre, textes vides, lignes qui ne font pas une entrée valide (avec leur numéro de ligne).

### `an-syceron` : comptes rendus de séance de l'Assemblée nationale (S04)

`paroles adapt an --zip syseron.xml.zip --out ../data/seed/an-17.jsonl [--retrieved-at DATE]`, depuis `backend/`
(archive par législature sur `data.assemblee-nationale.fr`, Licence Ouverte).

- **Législatures lues** (version 7, S35) : la 17ᵉ, la 16ᵉ et la 15ᵉ, une archive chacune, le même XML. La 15ᵉ ne donne
  presque jamais l'heure d'un paragraphe (`stime` sur 2 % d'entre eux, contre environ 90 % ensuite) : ses prises de
  parole n'ont le plus souvent pas de repère. Il n'y a pas d'archive de ce format pour la 14ᵉ.
- **Séance mal rangée** : une séance datée hors des dates de sa législature (15ᵉ : du 21 juin 2017 au 21 juin 2022 ;
  16ᵉ : du 22 juin 2022 au 9 juin 2024 ; 17ᵉ : depuis le 18 juillet 2024) ne donne aucune entrée ; `paroles adapt an`
  la compte et la nomme. L'archive de la 16ᵉ en contient une, `CRSANR5L16S2021O1N144` : une séance du 1er février 2021,
  dont la page n'existe pas sous ce numéro, et que l'archive de la 15ᵉ contient sous le sien (`CRSANR5L15S2021O1N144`,
  les mêmes 224 paragraphes à un mot et cinq espaces près ; aucune autre dans les trois archives).
  Sans cette règle, les mêmes mots entreraient deux fois, sous deux sources. **À la prochaine législature**, ajouter ses
  dates à `_TERMS` (`adapters/sources/an_syceron.py`) : d'ici là, toutes ses séances sont comptées comme mal rangées.
- **Une prise de parole** = les paragraphes consécutifs d'un même orateur, sur un même point de l'ordre du jour
  (`valeur_ptsodj`), **quel que soit leur code** (version 6, R09) : discours (`PAROLE_GENERIQUE`), défense d'un
  amendement et réponse du rapporteur (`DISC_ARTICLES_*`), question orale (`QOSD_*`), rappel au règlement
  (`RAP_REGLEMENT_*`), discussion générale, motion… Un paragraphe est d'un orateur s'il porte un `id_acteur` **et**
  nomme son orateur (`orateurs/orateur/nom`). Les interruptions des autres députés et les paragraphes qui ne
  contiennent qu'une didascalie ne la coupent pas ; tout autre paragraphe la termine.
- **Jamais une prise de parole** : les interruptions (`INTERRUPTION_*`), y compris celles d'une personne du registre ;
  la présidence de séance, sous tous les codes ; un paragraphe qui ne nomme aucun orateur, même avec un `id_acteur` :
  c'est une note du compte rendu (« La séance, suspendue à…, est reprise », changement de présidence, vote).
- **Mesure sur la 17ᵉ législature** (688 séances, 8 décembre 2026, tous orateurs comptés) : la version 5, qui ne
  gardait que `PAROLE_GENERIQUE`, donnait 64 456 prises de parole et 14,03 M de mots ; la version 6 en donne 83 959
  et 16,96 M de mots (+2,93 M, surtout des défenses d'amendement ; constat M-04 de `docs/reviews/2026-12-backend.md`).
  Aucune didascalie ne reste (test `slow` sur l'archive réelle). Le compte rendu ouvre parfois l'italique dans le
  premier mot d'une didascalie, après une espace qu'il ajoute (« (A<italique> pplaudissements… ») : la lettre est
  remise dans le mot.
- **Présidence de séance** : reconnue par `roledebat="president"` **ou** par le titre de l'orateur
  (« Mme la présidente », « M. le président ») ; sur la 17ᵉ législature, environ 55 000 paragraphes de présidence n'ont
  pas l'attribut `roledebat`.
- **Didascalies** (réactions de la salle) : retirées, jamais prises pour des mots de l'orateur. Le compte rendu les
  écrit entre parenthèses en italique, mais souvent de travers : italique coupée en plusieurs morceaux, parenthèses
  hors de l'italique, italique qui déborde sur le mot suivant, parenthèse oubliée. Règles (adaptateur v7) :
  - une parenthèse est une didascalie où que soit l'italique si elle commence par une réaction de la salle
    (« Applaudissements », « Exclamations », « Rires », « Dénégations », « Le temps de parole »…) ;
  - elle l'est aussi, dans une italique ou si elle contient de l'italique, si elle suit l'une des formules du compte
    rendu : une interjection « sur les bancs » (« (« Oh ! » sur les bancs du groupe…) »), des députés nommés qui
    applaudissent, s'exclament, protestent, se lèvent ou montrent un objet (« (M. X applaudit.) »), ou un geste de l'orateur
    (« (L'orateur montre le magazine.) »). Entièrement en romain, une telle parenthèse est à l'orateur
    (« (M. X, qui proteste toujours, a tort) ») ;
  - elle l'est enfin, même entièrement en romain, dans trois formes de la 15ᵉ législature (version 7) : elle contient la
    réaction d'un groupe (« (… applaudissements sur les bancs du groupe X.) »), elle commence par une interjection venue
    d'un groupe (« (« Ah ! » sur les bancs du groupe X) »), ou toute sa phrase dit que des députés nommés applaudissent
    (« (Mme X applaudit.) », point compris ; un rapporteur peut y être nommé comme tel) ;
  - une réaction, ou une formule tout en italique (version 7), dont le compte rendu a oublié la parenthèse fermante
    finit avec son italique ; une réaction dont il a oublié la parenthèse ouvrante est retirée quand son italique, en
    un ou plusieurs morceaux qui se suivent (version 7), ne contient qu'elle (après d'autres didascalies, des espaces
    des tirets ou des points) et se termine par « ) » ; « (Mêmes mouvements. », sans parenthèse fermante et même en romain, finit
    à son point (version 7) ;
  - une parenthèse ne se ferme jamais sur une autre ligne : un « a) » de l'orateur plus loin reste à l'orateur ;
  - sinon, la parenthèse ouvrante doit commencer une italique (seuls des espaces, de la ponctuation ou une autre
    didascalie peuvent la précéder dans l'italique), et la fermante être dans l'italique ou juste après ;
  - si les deux parenthèses sont hors de l'italique, le contenu doit commencer comme une didascalie (réaction,
    civilité, y compris « Madame » et « Monsieur », geste de l'orateur).

  Les mots de l'orateur en italique restent, même entre parenthèses (« (*European Currency Unit*) », « (*« Un
  titre »*) »). Les espaces des deux côtés d'une didascalie retirée n'en font plus qu'une : la dernière, celle du
  compte rendu devant le mot suivant (un saut de ligne s'il y en a un). La ponctuation `, . … )` qui suit une
  didascalie se recolle au mot précédent.

  Mesures sur l'archive de la 17ᵉ législature, tous orateurs confondus (5 décembre 2026) :
  - avant ces corrections (versions 2 à 5 de l'adaptateur), 7 460 didascalies restaient dans les prises de
    parole ; il n'en reste aucune que le test `slow` sache reconnaître (réaction, formule, geste de l'orateur,
    civilité, parenthèse non fermée ou non ouverte). La v5 retire les 4 dernières que la seconde revue avait
    trouvées et ne change aucune autre des 64 456 prises de parole de l'archive ; le texte du jeu de départ est
    celui de la v4 ;
  - sur les 66 757 parenthèses des prises de parole, 56 753 sont retirées et 10 004 gardées ;
  - deux parenthèses de l'orateur entièrement en italique sont retirées à tort : des développements de sigles en
    anglais (« (*Aerodrome Flight Information Service*) »). Rien ne les distingue d'une didascalie comme
    « (*Vacarme.*) » ; c'est une limite connue ;
  - un titre en italique entre parenthèses qui commencerait par une civilité (« M. », « Mme », « Madame »…) ou par
    « L'orateur » serait retiré aussi (aucun cas dans l'archive).

  Mesures de la version 7, tous orateurs confondus (25 décembre 2026) : sur les 83 959 prises de parole de la 17ᵉ et
  les 71 468 de la 16ᵉ, le texte est exactement celui de la version 6 ; sur les 1 562 séances de la 15ᵉ
  (210 372 prises de parole), seize didascalies de plus sont retirées, et il n'en reste aucune que le test sache
  reconnaître.

  Dans le jeu de départ, par rapport à la v1 : 477 des 1 948 prises de parole perdent une didascalie, 54 autres ne
  changent que d'espaces, et 8 changent d'horodatage. Un paragraphe fait seulement de didascalies ne termine plus
  une prise de parole.
- **Texte** : les italiques qui ne sont pas des didascalies sont gardées ; `<br/>`
  donne un saut de ligne ; les exposants restent du texte (« 1er ») ; les espaces de mise en page du XML disparaissent,
  les espaces insécables restent ; les caractères invisibles sont retirés et comptés.
- **Personne** : uniquement par `id_acteur`, égal à `person.an_actor_ref` (`PA` + identifiant Wikidata P4123) ; les
  autres orateurs sont comptés et ignorés. **Recoupement du nom** (version 6, R09, constat m-07) : le nom que le
  compte rendu donne à l'orateur doit être l'un des noms d'attribution de la personne (`display_name` et
  `match_aliases`, jamais `search_aliases`), sans la civilité (« M. », « Mme »), sans le groupe entre parenthèses ni
  la fonction après une virgule, casse, accents, espaces et apostrophes ignorés (`Person.is_named`). Sinon la prise de
  parole ne donne pas d'entrée : `paroles adapt an` compte et affiche chaque écart (`PA… named '…'`). Un écart veut
  dire qu'un identifiant est faux quelque part, ou qu'un nom manque dans `match_aliases` : le mainteneur vérifie,
  puis corrige `persons.yaml`. Une personne avec deux identifiants dans Wikidata n'en a aucun en base :
  elle n'a pas d'entrée (ambiguïté laissée au mainteneur).
- **Source** : `https://www.assemblee-nationale.fr/dyn/<législature>/comptes-rendus/seance/<uid>` (vérifié : la page
  du compte rendu s'ouvre) ; chaque intervention y a une ancre `#<id_syceron>`, qui est le `source_record_id` de
  l'entrée. Date : le jour de la séance (précision jour). Repère : `start_ms` du premier paragraphe à `end_ms` du
  paragraphe suivant (attribut `stime`, en secondes depuis le début de la vidéo de la séance).
- **Aucune longueur minimale** : les interventions de moins de 10 mots sont gardées et comptées dans le rapport.

### `contribution` : la proposition d'un compte (S20, ADR-0033)

Pas une commande : l'API de contribution produit l'entrée. Le contributeur donne la personne (une personne active,
nommée dans l'entrée par son QID), le texte, sa langue, sa date (avec sa précision) s'il la connaît, l'adresse de la
source et sa nature, et pour l'audio ou la vidéo le moment des mots (`locator.start_ms` / `end_ms`, obligatoire, dans
une journée ; refusé pour un texte). Le reste est fixé, jamais choisi :

- `source.license` : `all-rights-reserved` (une courte citation garde les droits de sa source) ;
- `attribution.method` : `manual` ;
- `provenance` : `{adapter: "contribution", adapter_version: "1", retrieved_at: <heure de la soumission>}` ;
- ni `title`, ni `published_at`, ni `publisher_domain` : la confiance d'un éditeur vient du registre au moment de la
  décision, jamais du contributeur.

Plus strict que le format : l'adresse est celle d'une page d'un site public (ni adresse IP, ni port, ni identifiants,
ni nom réservé ou local), gardée sans fragment ni paramètres de partage (`utm_*`, `fbclid`, `gclid`, `si`…) ; la
citation fait au plus `PAROLES_CONTRIBUTION_MAX_QUOTE_CHARS` caractères (3 000). Une erreur du format ne répète jamais
la valeur envoyée.

**Une adresse de X** (S21, ADR-0030, ADR-0034 points 13 et 14). Seule l'adresse d'un tweet est acceptée :
`https://x.com/<compte>/status/<numéro>`, ou la même sur twitter.com (avec ou sans `www.` ou `mobile.`),
`/i/web/status/<numéro>`, ou la photo d'un tweet. Elle est gardée sans paramètres ni fragment. Un tweet est de nature
`social_post` et n'a **pas de date** : son jour vient du tweet lui-même. Une autre adresse de X (un compte, une
recherche, un lien t.co) est refusée, comme une copie de X (l'archive d'une adresse de X, un site qui montre les pages
de X sous son nom, du genre Nitter) : le message demande l'adresse du tweet sur x.com. Le compte écrit dans l'adresse
ne compte pas : X montre un tweet sous n'importe quel nom de compte.

**Ce que devient l'entrée** (S21, ADR-0034 ; `docs/03-architecture.md` §3.3.10). Elle attend en `submitted` que le
worker (`paroles contributions work`) la prenne. Il lit la page de la source (jamais un audio, une vidéo ni une page
de X ; un tweet est lu autrement, voir plus bas), en garde une copie privée, et fait les contrôles :

- `schema_valid` : l'entrée est valide ; `public_figure` : la personne est encore active ; sinon, refus ;
- `url_reachable` : la page répond ; une page disparue (404, 410) envoie en relecture, un refus du site (403,
  robots.txt, redirection vers un autre site…) rend la citation non vérifiable ; une panne passagère est retentée
  plus tard (5 tentatives, puis relecture) ;
- `text_match` : les mots de la citation sont sur la page, tels quels, dans un seul passage entre guillemets (ou
  dans un texte officiel). Trouvés, ce sont **les caractères de la page** qui sont écrits, jamais ceux tapés par le
  contributeur. Trouvés à moitié (sans guillemets, phrase coupée, incise, accents…) : relecture. Absents d'une page
  lue en entier : la contribution est contredite, **jamais publique**. Page sans texte ou réservée aux abonnés :
  non vérifiable ;
- `publisher_allowlist` : l'hôte de l'adresse finale est celui d'un éditeur du registre (`publishers.yaml`, champ
  `hosts:` compris) ; `archive_created` : la copie de la page est gardée ;
- `duplicate` : les mêmes mots déjà publics pour la personne sur la même source → refus (`already_present`) ; une
  citation qui prolonge ou recouvre une autre prise de parole de la source, ou une prise de parole de la personne
  masquée ou retirée par la modération sur toute source → relecture. Les mêmes mots venus d'une autre source sont
  permis (11.5).

La décision suit l'ADR-0009 (`decide_publication`) : refus, relecture (contredite, ou un contrôle demande un
regard), ou publication avec son niveau : `auto_verified` (mots trouvés, éditeur du registre, copie gardée),
`quote_found_unrated_source` (mots trouvés ailleurs), `unverifiable` (mots non cherchables, pour un compte
régulier ; un nouveau compte attend une relecture). Publiée, l'entrée est écrite comme un import, en création
seulement (couche `community`, contributeur = le compte, `source_record_id` = l'identifiant de la contribution) :
l'entrée ne fixe jamais elle-même son niveau, sa couche ni sa visibilité. Les vecteurs et les thèmes se calculent
ensuite à la main, comme après un import (`paroles index embed`, `paroles topics assign`).

**Un tweet** (S21, ADR-0034 points 14 et 15 ; `adapters/web/x_oembed.py`). Le worker ne lit jamais une page de X : il
demande le tweet au point oEmbed de X, `https://publish.x.com/oembed`, la seule adresse de X écrite dans le code,
avec les paramètres `url` (l'adresse du tweet, sans ce que le contributeur a ajouté), `omit_script=1`, `dnt=true` et
`lang=en`. La demande passe par le transport protégé des pages (adresses publiques seulement, aucun proxy, 256 Kio au
plus, `PAROLES_WORKER_WORK_TIMEOUT_S` au plus), sous le nom `paroles-oembed/<version> (+<adresse de contact>)`. Le
robots.txt de publish.x.com interdit `/oembed` : le mainteneur a choisi le 17 décembre 2026 de l'appeler malgré tout,
sur la foi de la documentation de X ; c'est la seule exception, robots.txt reste respecté pour toute page (point 25
de `docs/08-legal-checklist.md`). Les contrôles :

- `url_reachable` : ce qu'oEmbed répond. Le tweet est là (`reachable`), sous le jour écrit dans la réponse, qui doit
  tomber à un jour près de l'instant que donne le numéro du tweet (la réponse ne dit pas son fuseau horaire ; un
  numéro d'avant novembre 2010 ne donne pas d'instant) : plus loin (`tweet_day_disagrees`) ou un jour écrit autrement
  (`tweet_day_unread`) → relecture. Un tweet inconnu ou supprimé (`tweet_not_found`), protégé ou dont le compte est
  suspendu (`tweet_forbidden`), une réponse sans tweet (`tweet_no_embed`), un refus du transport → relecture, **quel
  que soit le compte** : aucun auteur n'a été lu (`text_match` `tweet_unavailable`, `speaker_identity`
  `author_not_established`) ; une réponse sans tweet est gardée comme preuve, comme celle d'un tweet. Une panne
  passagère (408, 429, 5xx, délai dépassé, une page d'erreur à la place de la réponse) est retentée plus tard ;
- `speaker_identity` : l'auteur est celui que donne oEmbed, jamais le compte écrit dans l'adresse. Un compte que le
  mainteneur a vérifié (`persons.yaml`, champ `x_accounts`, comparé sans tenir compte des majuscules) → réussi
  (`checked_account`). Un compte connu seulement par Wikidata (`wikidata_account`), un autre compte
  (`other_account`), un retweet (`retweet`) → relecture ;
- `text_match` : les mots sont cherchés dans le texte du tweet seul, sans guillemets demandés (le tweet est le texte de
  la personne) ; mais des mots que le tweet met entre guillemets sont ceux d'un autre orateur, ou peuvent l'être : une
  proposition qui en contient, même en partie, va en relecture (`quoted_in_tweet`). Ses liens et ses images sont des
  limites, ses hashtags et ses mentions des mots. Trouvés, ce sont
  **les caractères du tweet** qui sont écrits. Absents : la contribution est contredite, jamais publique. Un tweet sans
  mots lisibles (une image seule) → relecture : un tweet n'est jamais publié non vérifiable avec les mots tapés ;
- `publisher_allowlist` : x.com est dans le registre, comme plateforme, sans niveau de confiance ;
  `archive_created` : la réponse d'oEmbed, telle que reçue, est la copie gardée ;
- `duplicate` : la même source est aussi le même tweet (`social_post` et son numéro), quelle que soit son adresse.

Publié, un tweet est `auto_verified` : c'est le compte vérifié qui lui donne le niveau « identifié », jamais la
plateforme (le calcul est fait par les contrôles ; `decide_publication` ne lit pas qui a parlé). Il est écrit avec
`spoken_at` = le jour donné par oEmbed (précision au jour), une source `social_post` à l'adresse
`https://x.com/<compte>/status/<numéro>` (le compte que donne oEmbed), `external_id` = le numéro, l'éditeur `x.com` ;
la langue reste celle donnée par le contributeur. Retenu pour une relecture, il garde comme preuve la réponse d'oEmbed
(`application/json`) et l'adresse sans compte, `https://x.com/i/web/status/<numéro>`.
