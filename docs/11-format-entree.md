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
- Limites (réglables dans `Settings`, valeurs par défaut) : 1 Mo par ligne, 100 000 caractères pour `text`,
  profondeur JSON de 5, 2 Go par fichier. Le fichier est lu en flux, jamais chargé en entier.
- **Tout ou rien à la validation** : `paroles import` valide toutes les lignes avant d'écrire quoi que ce soit.
  Une seule ligne invalide, et rien n'est importé ; le rapport donne pour chaque erreur le numéro de ligne, le champ
  et la raison. `--dry-run` s'arrête après la validation.
- L'écriture se fait ensuite par lots validés un à un ; une importation interrompue se relance sans créer de doublon
  (voir 11.5).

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
2. Crée une `Contribution` de type `add_statement`, dont le contenu (`payload`) est la ligne telle que reçue et
   `payload_schema_version` la version du format. Contributeur : le compte robot de l'adaptateur (`bot:an`…)
   pour un import en masse ; l'utilisateur en V2.
3. Crée ou retrouve la `source`, puis crée la `statement` ; chaque écriture laisse une révision (auteur, motif).
4. Décide du niveau de vérification et de la visibilité selon l'ADR-0009 (couche, niveau de confiance de l'éditeur
   d'après le registre, vérifications automatiques).

## 11.5 Réimporter

- Une source est reconnue par `(source.kind, source.external_id)`, ou par son `url` normalisée sans `external_id`.
- Une entrée est reconnue par `(source, provenance.source_record_id)`, ou par `(source, empreinte SHA-256 du texte
  normalisé)` sans `source_record_id`.
- Réimporter une entrée identique ne change rien. Une entrée reconnue dont le contenu a changé (correction à la source)
  crée une **révision** de la prise de parole existante, jamais un doublon.
- La même citation venue de deux sources différentes donne deux prises de parole, chacune liée à sa source.
  Les regrouper à l'affichage est une question d'interface, pas de données.

## 11.6 Sécurité du contenu

| Risque | Règle (chacune a son test) |
|---|---|
| Script ou HTML dans un texte | Le texte est du texte brut, stocké tel quel et **toujours échappé** à l'affichage ; aucun rendu HTML d'un contenu importé. |
| Caractères invisibles qui changent ce qu'une citation paraît dire | Normalisation NFC ; refus, dans **tous** les champs texte, des caractères de contrôle (U+0000 à U+001F sauf saut de ligne et tabulation, U+007F à U+009F ; un saut de ligne s'écrit U+000A seul), des marques et contrôles de direction (U+061C, U+200E, U+200F, U+202A à U+202E, U+2066 à U+2069) et des caractères de largeur nulle (U+200B à U+200D, U+FEFF). Les espaces insécables de la typographie française (U+00A0, U+202F) sont acceptées. ⚠️ U+200C et U+200D sont légitimes en persan et dans les écritures indiennes : à revoir avant d'ouvrir ces langues (nouvelle version du format). |
| Instructions cachées dans une citation (injection de prompt) | Les citations sont transmises aux modèles comme des données, jamais comme des instructions ; sorties structurées ; la vérification mot pour mot de la synthèse (ADR-0010) s'applique. |
| Fichiers énormes ou malveillants | Limites de 11.2, lecture en flux. Les adaptateurs lisent le XML sans entités externes. |
| Adresse interne dans une URL de source | Quand une URL est récupérée (vérification automatique, V2), les adresses privées ou locales et les redirections vers elles sont refusées, avec limites de taille et de durée. |
| Un fichier qui se déclare « officiel » | Impossible : les champs de confiance n'existent pas dans le format (11.1). |

## 11.7 Exporter

`paroles export` écrit les prises de parole publiques au même format. Importer un export dans une base vide redonne
les mêmes données : c'est le test d'aller-retour du format, et la base de la portabilité des données (ODbL).

## 11.8 Versions

- La version est dans `format` (`paroles.statement/1`). Tout changement du format crée une nouvelle version ;
  une version publiée ne change plus et reste lisible par `paroles import`.
- Ajouter une source qui ne rentre pas dans la v1 se discute d'abord : adapter l'adaptateur, sinon une nouvelle
  version du format, avec un ADR.

## 11.9 Qui peut importer

- **Import en masse** (`paroles import`) : réservé au mainteneur, en ligne de commande, jusqu'à la V2 (ADR-0011).
- **Contribution unitaire** d'un utilisateur : V2 seulement, avec les comptes, la modération et la vérification
  automatique (S19 à S25).
