# 0024. Pages de traçabilité : historique public d'une prise de parole, méthodologie rendue depuis `docs/methodology.md`

- Statut : proposed
- Date : 2026-12-09
- Décideur(s) : mainteneur (étape S13 de la feuille de route)
- Précise : [ADR-0009](0009-deux-couches-de-donnees.md) (ce qui est public), [ADR-0020](0020-contrat-openapi-versionne-et-evenements-du-flux-types.md) (contrat), [ADR-0023](0023-page-de-recherche-retours-flux-composants-et-tests-de-bout-en-bout.md) (frontend)

## Contexte

S13 rend la traçabilité visible : une page par prise de parole (`/parole/[id]`) avec sa source, ses archives et son
historique, et une page de méthodologie. Trois choses manquaient au départ, constatées le 9 décembre 2026 sur la
base de développement (2 436 prises de parole, 430 sources) :

- **aucune archive** : `source_archive` est vide ; l'archivage Wayback est construit à S21 (V2) ;
- **une seule version par prise de parole**, avec un motif écrit par le code, en anglais
  (`import by bot:an (an-syceron 6)`) ;
- **aucune mesure publiée** : `evals/results/` attend l'annotation (S08b) ; `docs/methodology.md` n'existait pas.

La table `revision` garde un instantané complet de la prise de parole à chaque écriture (§3.4.9 de l'architecture) :
identifiants internes, visibilité, repères. Rien ne la lisait.

## Options envisagées

**D1. Archives**

1. **Montrer seulement les copies enregistrées** (`source_archive`, Wayback, statut `ok`) ; sinon « Aucune copie
   archivée pour l'instant ». Tout ce qui est montré est tracé (adresse, date de capture).
2. Un lien construit « chercher sur la Wayback Machine » : rien ne dit qu'une copie existe, ni de quelle date.

**D2. Mesures de qualité sur `/methodologie`**

1. **Ne rien servir avant le premier résultat** (S08b) ; le texte dit que les mesures ne sont pas publiées.
2. Un champ `metrics` typé mais toujours vide : un contrat que personne ne peut tester sur de vraies données.

**D3. Ce que l'historique public envoie**

1. **Une réponse calculée par le serveur** : pour chaque version, son numéro, sa date, son motif, son auteur
   (pseudonyme, robot ou personne) et ce qui a changé dans les champs qu'un lecteur voit (texte, date des propos,
   niveau de vérification, langue). Un changement d'un autre champ est signalé comme « technique », sans valeur.
2. Envoyer les instantanés et comparer dans le navigateur : expose les identifiants internes, la visibilité et tout
   champ ajouté plus tard sans qu'on y pense.

**D4. Calcul de la différence de texte**

1. **Dans le domaine, par mots, avec `difflib`** (bibliothèque standard) : aucune dépendance ; un seul calcul pour
   tout client de l'API.
2. Le paquet `diff` dans le frontend : une dépendance, et la différence dépendrait du client.

**D5. Motif d'une version**

1. **Le montrer tel qu'il est enregistré**, avec un libellé en français (« Création », « Modification »).
   L'historique est en ajout seul : les motifs déjà écrits resteront en anglais quoi qu'on fasse.
2. Des codes de motif traduits par l'interface : un changement de schéma, et les motifs libres des corrections
   humaines (V2) n'y entrent pas.

**D6. Rendu du document Markdown**

1. **`marked`** (un paquet, aucune dépendance transitive), sur le serveur, à la construction du site.
2. `react-markdown`, `remark-gfm` et `rehype-slug` : environ 70 paquets pour un seul document.
3. Un analyseur écrit à la main pour un sous-ensemble : à maintenir, et le document ne pourrait pas utiliser un
   tableau sans qu'on l'étende.

## Décision

D1.1, D2.1, D3.1, D4.1, D5.1 et D6.1, plus les points suivants.

- **`GET /v1/statements/{id}/revisions`** répond pour une prise de parole qui a une page (publique, personne
  active), sinon 404 : cacher une prise de parole cache son historique. Versions de la plus récente à la plus
  ancienne.
- **Une version qui n'était pas publique ne dit rien de son contenu.** Les instantanés gardent la visibilité : un
  changement depuis ou vers une version non publique (en attente de vérification, masquée) est marqué `withheld`,
  avec sa date, son auteur et son motif, sans différence. Sans cela, les mots d'une version jamais publiée
  reviendraient par la différence avec la version suivante (principe n° 4 ; constat de la relecture du schéma).
- **Instantanés anciens** : un champ absent d'un instantané (ajouté depuis aux prises de parole) n'est pas un
  changement ; une date sans précision enregistrée est un jour, comme la migration 0008 l'a fixé.
- **`GET /v1/methodology`** sert la méthode qu'une recherche lancée maintenant enregistrerait (`MethodVersion`) et
  son empreinte, la valeur de `X-Method-Version` ; les deux sont `null` sur un serveur sans modèles de recherche.
- **`docs/methodology.md`** est le texte public. La page le lit par un appel synchrone : elle est rendue une fois, à
  la construction (« valeurs prévisibles » de Next.js) ; le serveur qui tourne n'a pas besoin du fichier. L'image
  `web` le reçoit par un contexte de construction nommé (`docs`). Le rendu n'accepte ni HTML brut (affiché comme du
  texte), ni image, ni lien hors du site ou de `http(s)` ; `## Titre {#ancre}` donne son identifiant à un titre.
- **Page `/parole/[id]`** : composant client qui appelle l'API depuis le navigateur, comme la page de résultat ;
  titre fixe, jamais les propos ; non indexée. La carte de passage y mène, à l'ancre du passage.
- **« Droit de réponse »** mène à une page d'attente (`/droit-de-reponse`) jusqu'à S15.
- La réponse de `GET /v1/statements/{id}` dit si le contributeur est un robot ou une personne (`contributor_kind`).

Preuves : `tests/unit/domain/test_revisions.py`, `tests/integration/test_api_statement_history.py`,
`tests/integration/test_api_methodology.py` ; cinq tests Playwright (`frontend/tests/e2e/statement.spec.ts`), dont le
contrôle axe des trois nouvelles pages.

## Conséquences

- Positives : depuis un passage, la source est à un clic et la page de la prise de parole aussi ; aucune donnée
  interne ne sort de `revision` ; une dépendance de plus seulement, sans dépendance transitive, absente du code envoyé
  aux navigateurs ; la méthodologie se relit et se corrige comme un fichier du dépôt.
- Négatives / dettes :
  - **le critère « source et archive en deux clics » n'est prouvé que sur des données fictives** : aucune source
    réelle n'a d'archive avant S21 ;
  - l'historique montre les anciens textes d'une prise de parole publique : avant le caviardage de S15, retirer un
    ancien texte demande de masquer la prise de parole entière ;
  - le pseudonyme de l'auteur d'une version est envoyé sans regarder `public_profile` ni `deleted_at`, comme celui
    du contributeur de la page : sans effet tant que les auteurs sont des robots ;
  - le motif d'une version est un texte libre, montré tel quel : celui qui l'écrit doit savoir qu'il est public ;
  - une réattribution à une autre personne est un changement « technique » : l'historique ne nomme pas l'ancienne
    personne ;
  - les niveaux de vérification sont expliqués deux fois (`fr.ts` et `docs/methodology.md`) ;
  - un `docker build frontend` à la main demande `--build-context docs=docs`.
- Suivi :
  - S08b : publier les mesures (champ de `/v1/methodology` et section du document) ;
  - S15 : caviardage d'une version (`removed_legal`), formulaires de signalement et de droit de réponse ;
  - S21 : archives réelles ; revoir alors le critère de S13 sur de vraies sources ;
  - V2, avant les comptes : un seul endroit décide si un pseudonyme est montré (profil non public, compte supprimé),
    pour le contributeur et pour l'auteur d'une version ; motifs des corrections humaines relus avant publication ;
  - une limite ou une pagination si une prise de parole dépasse quelques dizaines de versions.
