# 0037. Jeux de données de la communauté : un fichier déposé sur le site, un lot décidé en entier sur un échantillon vérifié (S37)

- Statut : proposed
- Date : 2026-12-23
- Décideur(s) : mainteneur (choix Q1 à Q4 du plan de S37, approuvé le 22 décembre 2026)

## Contexte

ADR-0031 ouvre deux voies aux grands jeux de données de la communauté (débats du Sénat, du Parlement européen…) :
un adaptateur proposé par une *pull request* (voie A), ou un fichier d'entrées `paroles.statement/1` déposé dans
l'application par un compte qui a le rôle `importer` et accepté en entier par un modérateur (voie B). Jusqu'ici, une
contribution est une seule entrée, envoyée par le formulaire de `/contribuer` (ADR-0033 point 3), vérifiée par le
travailleur de S21 (ADR-0034) puis, si elle est retenue, décidée sur la copie gardée de sa source (ADR-0036 point 3).

Un fichier de milliers de lignes ne passe pas par ce chemin : relire chaque source prendrait des heures, une décision
par ligne noierait la file, et la copie de chaque page coûterait de la place pour rien. Les CGU du 22 décembre 2026
disaient « Le site ne reçoit aucun fichier ». Il fallait décider ce qu'est un lot, ce qui le vérifie, qui le décide, ce
qu'il publie et comment il se retire, sans qu'un dépôt ne contourne la vérification ni la modération (principes 3 et 4
de `CLAUDE.md`).

Preuves : `docs/05-roadmap.md` (S37), le plan de S37 et sa critique (environ 55 points vérifiés dans le code), les
tests cités plus bas.

## Options envisagées

1. **Une contribution par ligne**, comme le formulaire, vérifiée une à une par S21 — chaque mot relu ; mais des heures
   de lecture pour un fichier, une file de milliers d'éléments, une copie gardée par page, et rien ne dit au modérateur
   que ces lignes viennent du même travail.
2. **Un lot sans vérification**, accepté sur la seule confiance accordée à son importateur — simple ; mais une erreur
   systématique (un mauvais orateur, des mots résumés) passerait entière, et le principe 4 (« ce que la vérification
   contredit n'est jamais public ») ne serait plus tenu.
3. **Un lot, un échantillon vérifié, une décision humaine sur le tout** — le travailleur relit à leur source un
   échantillon tiré au hasard ; le modérateur lit ce que l'échantillon dit et accepte ou refuse le lot entier ;
   l'acceptation ne publie jamais une ligne que l'échantillon contredit. Le niveau publié dit que seul un échantillon a
   été relu. Inconvénient : une ligne non tirée n'est pas relue (le risque est dit, voir Conséquences).

## Décision

Option 3, la voie B seule (S37a). La voie A (adaptateur par *pull request*) est S37b.

1. **Le rôle `importer`** se donne à un compte de personne, jamais à un compte d'administration ni à un robot :
   `paroles admin add-importer HANDLE` et `remove-importer HANDLE` (événement d'audit avec le seul nom du rôle). La
   base refuse un rôle donné au mauvais type de compte (migration 0040). L'en-tête montre « Importer un jeu ».
2. **Le dépôt** (`/importer`, `POST /v1/imports?licence=…`) envoie les **octets** du fichier, tels quels
   (`application/x-ndjson`) : le navigateur ne les décode jamais (il effacerait une marque d'ordre des octets et
   remplacerait un octet invalide, des mots altérés). Le serveur les lit avec le code de `paroles import`, hors de la
   boucle d'événements, sous des plafonds propres à cette route : 4 Mio (`import_upload_max_bytes`), 5 000 lignes
   (`import_upload_max_entries`), 3 fichiers par jour et par compte (`import_upload_limit`, un lot retiré compte). Le
   compte est vérifié (rôle, CGU du jour, fichiers du jour) avant qu'un octet du fichier ne soit lu. Un fichier refusé
   ne compte pas : une limite des essais refusés attend un journal des envois (suite). Le
   fichier n'est ni gardé ni journalisé : seules les entrées validées sont écrites, dans le lot.
3. **Chaque ligne passe aussi les règles d'une contribution** (ADR-0033 point 4) : une page publique, jamais une
   adresse de X, un message de réseau social, un son ou une vidéo (ils passent par `/contribuer`), que l'on reconnaît
   à la nature déclarée ou à l'adresse d'un hébergeur connu de vidéos, de sons ou de réseaux sociaux (une liste
   fermée, `MEDIA_AND_SOCIAL_HOSTS`, avec leurs autres noms et liens courts, et les sites des vidéos des assemblées et
   de la télévision publique, quelle que soit la nature déclarée ; un site qui mêle articles et enregistrements, comme
   celui d'une radio, est lu comme tout site : une ligne tirée sur la page d'un enregistrement n'y est pas trouvée) ; la licence de la
   ligne est celle déclarée pour le fichier ; un éditeur nommé est celui du registre pour son adresse ; une source déjà
   connue sous une autre adresse est une erreur, comme un même identifiant de source donné à deux adresses dans le
   fichier (`source_elsewhere_in_file`) ; une ligne ne donne ni `source.title` ni `source.published_at`
   (`field_not_in_batch`) : un lecteur les verrait, et l'échantillon ne relit que les mots ; ni `locator.start_ms` ni
   `locator.end_ms` non plus, un lot ne portant que des textes. **Une seule erreur refuse le fichier entier**, avec un rapport : une
   ligne, un champ, un code d'une liste fermée (`EntryErrorCode`), dit en mots par le site ; au plus 100 erreurs, puis
   un dernier code qui dit que le rapport est coupé. Le rapport ne dit rien de ce qui n'est pas public : une personne
   absente, proposée ou refusée est la même « personne inconnue », et des mots masqués, retirés ou retenus ne sont pas
   signalés (ils seront écartés à l'acceptation sous les mêmes mots que toute ligne non publiée). Les lignes dont un
   propos public montre déjà les mots sur la même page sont laissées de côté et dites.
4. **Le lot** est une contribution `import_batch` dont le `payload` est un document `paroles.import_batch/1` :
   `{format, licence, entries: [{line, entry}], skipped: [line…]}`, jamais modifié. **Ceci amende ADR-0033 point 3**
   pour les lots : le `payload` n'est pas une entrée seule, la licence est celle que l'importateur déclare (pas
   `all-rights-reserved` fixée par le serveur) et la provenance est celle du fichier.
5. **L'échantillon** est tiré par le travailleur à sa première prise du lot (`paroles contributions work`) : les
   `import_sample_size` lignes (20) au plus petit `sha256(graine:ligne)`, une graine enregistrée, un tirage stable d'une
   version de Python à l'autre. Il vit dans sa propre table (`batch_sample`), jamais dans le `payload`, jamais montré à
   l'importateur, jamais exporté : on ne peut pas soigner les seules lignes relues. Chaque ligne tirée est une étape du
   travailleur (`sample:<ligne>`), sous ses délais, son bail et ses nouvelles tentatives. Une ligne est **trouvée**,
   **contredite** (les mots ne sont pas sur une page lisible), **retenue** ou **non lue** ; le lot attend un modérateur
   quand chaque ligne tirée a ses vérifications. Le travailleur ne décide jamais un lot et n'écrit aucun propos.
6. **Pas de copie gardée pour les lignes de l'échantillon** : **ceci amende ADR-0036 point 3** pour les lots. Le
   modérateur décide sur les codes de chaque ligne tirée et sur la source qu'il ouvre lui-même, pas sur une relecture
   de la copie : une ligne contredite, retenue ou non lue n'est jamais publiée, donc la décision ne repose sur les mots
   d'aucune d'elles. La politique de confidentialité dit qu'un lot ne garde aucune copie de page.
7. **La fiche du lot** (`/moderation/lot/[id]`) : l'importateur, la licence, les comptes ; les lignes de l'échantillon
   avec leurs vérifications, les contredites en tête sous une alerte, puis les retenues, les non lues, les trouvées ;
   toutes les lignes du fichier, page par page ; la personne de chaque ligne (son nom sur le site, ou qu'il ne la
   présente pas) ; les autres lots de l'importateur, envoyés depuis les 90 jours qui précèdent celui-ci, avec leurs
   lignes contredites ; le recours qui attend et les décisions prises. La file de la modération compte les lots.
8. **L'acceptation** se fait en une transaction : elle prend seule la clé `decisions-gate` (exclusive), que chaque
   décision de S21 et chaque approbation de S25 prennent partagée avant leurs propres clés ; elle attend les décisions
   en cours et retient les suivantes quelques secondes, sans interblocage (la porte est toujours la première clé).
   Elle publie les lignes non tirées et les lignes tirées trouvées ; jamais une ligne contredite, retenue ou non lue,
   ni une ligne que le contrôle des doublons écarte (déjà là, recouvrement d'un propos masqué, retiré, retenu ou d'une
   autre personne), dont la personne n'est plus active, ou dont la source est devenue publique sous une autre licence.
   Une source que la base tient déjà, même montrée par des propos masqués seulement, garde son adresse, sa nature et
   sa licence : une ligne que son identifiant ou son adresse y mènerait sous une autre adresse, une autre nature (un
   texte dans une vidéo, sans son moment) ou une autre licence n'est pas publiée. Au dépôt, une page que le site
   montre comme une source d'une autre nature est une erreur (`source_kind_differs`). Des mots qu'une vérification a déjà trouvés contredits par leur page (texte ou orateur en échec, sur une
   ligne tirée d'un lot ou une proposition envoyée seule ; la même personne, la même page quel que soit son schéma
   `http`/`https`, les mêmes mots à la typographie près) ne sont jamais publiés par un lot, même non tirés
   (principe 4). Un fichier ne porte pas deux fois les mêmes mots sur une page, en `http` comme en `https`.
   Chaque ligne publiée est une contribution `add_statement` « enfant » (`batch_id`), publiée par l'`EntryWriter` au nom
   de l'importateur, au niveau **« Vérifiée sur un échantillon »** (`sample_checked`), avec la raison fixe `accepted with its batch by
   the moderation`. La décision porte les faits et la règle appliquée ; le courriel part après la
   transaction (`moderation notify-pending` reprend ce qui n'est pas parti).
9. **Les enfants** ne figurent pas dans les listes de l'importateur, sa limite quotidienne de propositions ni son palier
   de confiance ; ils restent lisibles et contestables à leur adresse (un propos d'un lot masqué après un signalement se
   conteste depuis la page que le courriel nomme). **Le palier ignore les lots** dans les deux sens : il note les
   propositions envoyées une à une. Le profil public compte les propos publiés par un lot (c'est vrai).
10. **Refus, retrait, recours** : un lot en attente est accepté ou refusé ; un lot accepté se **retire** en entier (ses
    propos publics deviennent masqués par une révision à la raison publique fixe `moderation: withdrawn with its
    batch`, les signalements ouverts sur eux
    sont fermés et leurs auteurs prévenus) ; un refus ou un retrait se conteste une fois, dans les six mois ; la
    réponse à un recours de retrait rétablit le lot (seuls les propos dont la dernière révision est celle du retrait
    redeviennent publics) ou maintient le retrait, définitivement. Tant que le lot est retiré, aucun de ses propos
    n'est rétabli seul : la réponse au recours d'un propos masqué à part, ou `moderation restore`, est refusée
    (`BatchWithdrawnError`, 409 `batch_withdrawn` sur le site) ; le lot rétabli, ce propos se décide de nouveau seul.
    Aucune décision sur un lot (retrait, rétablissement, maintien) ne nomme une personne qui a signalé l'un de ses
    propos, quel que soit le sort du signalement (ADR-0036 point 20 ; 422 `names_a_notifier`).
11. **Les CGU du 23 décembre 2026** décrivent le rôle, le dépôt, l'échantillon, le niveau « Vérifiée sur un
    échantillon », le retrait d'un lot et son recours ; elles sont acceptées de nouveau avant un dépôt ou une
    contribution.
12. **Déplacé** (rien d'abandonné) : les éléments qu'un import du mainteneur met en attente d'un modérateur, et la
    « suite de S20 » (ADR-0036 point 6), vont à S35 ; la voie A va à S37b.

## Conséquences

- Positives :
  - un jeu de milliers de propos entre par le site sans contourner la vérification ni la modération : rien n'en est
    public avant une décision humaine (`test_pending_never_public.py` sur toutes les routes de lecture), et rien de ce
    que l'échantillon contredit ne l'est jamais (`test_batch_desk.py::test_lines_the_sample_rules_out_are_never_published`) ;
  - le lecteur sait qu'une ligne n'a pas été relue une à une (« Vérifiée sur un échantillon », page Méthodologie) ;
  - le même code lit un fichier en ligne de commande et sur le site (`test_api_imports.py::test_a_file_with_a_bom_or_invalid_utf8_is_refused_as_the_cli_refuses_it`) ;
  - le dépôt ne laisse rien deviner de ce qui n'est pas public (`test_import_batches.py`).
- Négatives / dettes :
  - une ligne non tirée n'est pas relue : une erreur rare dans un grand lot peut passer. Le retrait du lot entier, le
    signalement d'un propos et les autres lots de l'importateur sur la fiche en sont les recours ;
  - la page d'un lot et la liste de l'importateur chargent le `payload` entier (jusqu'à environ 4 Mo) ; l'export de
    son compte lit les décisions de chaque enfant une par une (environ 10 000 requêtes pour 5 000 lignes) ⚠️ non
    mesuré : à reprendre si un lot réel le montre lent ;
  - l'acceptation d'un très grand lot retient les autres décisions le temps de sa transaction ; un lot de 5 000 lignes
    est accepté en test (`test_a_batch_of_the_largest_size_on_distinct_sources_is_accepted`) ⚠️ sa durée sur la base
    de dev n'est pas mesurée.
- Suivi (conditions pour réviser cette décision) :
  - S37b, faite le 2026-12-23 : la voie A (`CONTRIBUTING.md`, liste de contrôle, adaptateur d'exemple), décidée par
    l'[ADR-0038](0038-voie-a-adaptateur-par-pull-request-liste-de-controle-compte-robot-commits-signes.md) ; le statut
    de cette décision reste au mainteneur ;
  - S35 : les éléments retenus d'un import du mainteneur et la « suite de S20 » ;
  - si un lot accepté doit être retiré pour une erreur que l'échantillon n'a pas vue, revoir la taille de
    l'échantillon (`import_sample_size`) ou un tirage proportionnel à la taille du lot.
