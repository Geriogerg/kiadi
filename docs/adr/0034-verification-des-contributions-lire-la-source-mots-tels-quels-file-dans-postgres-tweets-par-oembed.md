# 0034. Vérification des contributions : lire la source nous-mêmes, retrouver les mots tels quels, une file dans Postgres, les tweets par oEmbed (S21)

- Statut : proposed
- Date : 2026-12-17
- Décideur(s) : mainteneur

## Contexte
S21 doit décider les propositions laissées en `submitted` par S20 (ADR-0033) : lire la source, y retrouver la
citation, archiver la page, détecter les doublons, puis publier, refuser ou envoyer en relecture
(`docs/05-roadmap.md`, S21 : « `url_reachable` ; `text_match` (fuzzy ≥ 95 → verified ; 85–95 → needs_review) ;
`archive_created` ; `duplicate` ; `publisher_allowlist` → `decide_publication` ; protection SSRF ; robots.txt ;
User-Agent identifié ; aucun faux positif sur les paraphrases »). L'ordre convenu y ajoute les tweets (ADR-0030 :
un tweet entre par son adresse, seulement si son auteur est un compte de la personne).

Ce qui existe et contraint le choix :
- **`decide_publication`** (`domain/contribution.py`) et ses états ; `verification_check` existe, vide ;
  `pipeline_step` existe, inutilisée ; aucune file de tâches n'est installée (Procrastinate, ADR-0006, ne l'est pas) ;
- **principe 1** : seuls les mots de la personne, tels quels. Un score flou ne le garantit pas : « je soutiens ce
  projet » et « je ne soutiens pas ce projet » sont à plus de 90 l'un de l'autre ; une phrase reprise sans ses
  guillemets peut être celle du journaliste ;
- **l'import** (`application/import_statements.py`) écrit les propos d'une entrée ; une contribution doit passer par
  le même chemin (ADR-0011, ADR-0033 point 1) ;
- **la règle de verrouillage** d'ADR-0033 (point 8) : la ligne du compte d'abord ;
- **X** : `publish.x.com/robots.txt` répond « User-agent: * / Disallow: /oembed », alors que la documentation d'X
  présente oEmbed comme une interface publique pour les serveurs, sans clé ni limite, « meant to be cached on your
  servers » et « recommended for performing tasks in bulk » (docs.x.com, « oEmbed API », lue le 2026-12-17) ;
- **la Wayback Machine** : l'enregistrement d'une page (« Save Page Now 2 ») demande une clé, 7 captures par minute
  au plus, un statut à relire dans l'heure (documentation SPN2 mise à jour le 2026-07-22) ;
- ADR-0009 : « les nouveaux comptes ont des quotas faibles et leurs contributions non vérifiables restent masquées
  tant que le compte n'a pas d'historique fiable ».

Le plan a été relu deux fois par des critiques indépendantes, chacune vérifiée par un contradicteur (58 puis 38
remarques) avant d'écrire le code.

## Options envisagées
**Comparer la citation à la page**
1. **Score flou** (rapidfuzz, seuils 95 et 85, comme le prévoyait la feuille de route) : simple ; mais un mot changé
   (une négation, un nombre) passe à 95, et le score ne dit pas si les mots sont ceux de la personne.
2. **Mots contigus, tels quels, dans des guillemets** : la page doit contenir les mêmes mots, dans le même ordre,
   dans un seul passage entre guillemets (ou dans un texte officiel où tout est de la personne) ; le score flou ne
   sert plus qu'à séparer « contredit » de « à relire ». Plus de cas en relecture, aucun mot changé publié.

**Faire tourner les vérifications**
1. **Procrastinate** (ADR-0006) : une dépendance et des tables de plus pour une seule tâche, des verrous à accorder
   avec la règle d'ADR-0033.
2. **Une file dans `pipeline_step`**, prise par une commande `paroles contributions work` : aucune dépendance, la
   même transaction que la décision, l'ordre des verrous à la main.

**Lire un tweet**
1. **Lire la page x.com** : interdit (pas de scraping d'X, ADR-0030).
2. **L'API payante d'X** : demande une ADR et un budget (ADR-0030).
3. **oEmbed** (`publish.x.com/oembed`) : gratuit, sans clé ; mais son robots.txt l'interdit à tous les robots.
4. **Tout tweet en relecture** : aucune lecture ; mais aucun tweet public avant S25.

**Qui confirme qu'un tweet est de la personne**
1. **Le mainteneur, tweet par tweet** (texte d'ADR-0030) : rien ne se publie seul.
2. **Le mainteneur, compte par compte** : un tweet d'un compte qu'il a vérifié dans `persons.yaml` se publie seul ;
   tout autre cas va en relecture.

## Décision
Option 2 pour la comparaison, `pipeline_step` pour la file, oEmbed pour les tweets (option 3, choix du mainteneur
le 2026-12-17), la confirmation par compte (option 2, même date).

1. **La file.** `paroles contributions work [--once]` (`make worker`, service `worker` de Compose) prend une
   contribution en `submitted` dans une transaction courte qui suit l'ordre d'ADR-0033 (`users.hold`, relire
   `deleted_at`, verrouiller la contribution, encore `submitted` ?) et écrit `pipeline_step(contribution, verify)` :
   une tentative de plus, `running`, l'heure. Une étape `running` depuis 15 minutes est reprise ; une étape
   `failed` attend 1 min, 10 min, 1 h puis 6 h. À la cinquième tentative, la contribution va en relecture sans
   lecture de plus (`could_not_be_checked`). Le travail au dehors (lire la page, oEmbed) tient en 20 secondes,
   plus les 10 secondes de l'extraction du texte dans son processus enfant (point 16) : 30 secondes en tout, bien
   moins que le bail. La décision se prend dans une seconde transaction, même ordre, si la contribution attend
   encore et si la tentative est encore la nôtre (sinon le travail est jeté) ; puis des verrous consultatifs triés
   (l'éditeur de la page, les adresses de la source, puis la personne et l'empreinte des mots) ; puis les contrôles
   qui lisent la base ; puis l'écriture. Une contribution prise reste `submitted` jusqu'à sa décision : un retrait
   ou la suppression du compte pendant la lecture l'emportent, et le travail est jeté (point 12 d'ADR-0032). Toute
   exception compte comme une tentative ; `last_error` ne garde qu'un code fixe. Procrastinate reste possible plus
   tard (ADR-0006).
2. **Les mots tels quels** (`domain/quote_match.py`, utilisé par `verify_entry`, partagé par la file, l'évaluation,
   S37 et S25). La page est réduite à son article par trafilatura (sans commentaires, après retrait des
   publications de réseaux sociaux intégrées), en paragraphes ; le texte complet est gardé à part. Les mots sont
   comparés après normalisation (NFKC, casse, apostrophes et guillemets unifiés), à l'intérieur d'un paragraphe.
   Un nombre est un seul mot avec son signe et ses groupes de chiffres (« -5 », « 1 200 », « 1,5 »), et les signes
   %, €, $, £, °, ‰ sont des mots : changer ou retirer l'un d'eux change la citation, et le texte gardé les garde.
   Un contrôle `text_match` **réussit** seulement si les mots sont contigus, au moins 4 (sauf une citation entière),
   commencent et finissent sur une limite (phrase, paragraphe, guillemet), tiennent dans **un seul** passage entre
   guillemets (« », “ ”, guillemets droits appariés, un paragraphe `<quote>`) — sauf chez un éditeur `official` ou
   `parliament`, hors d'un paragraphe de question —, sans incise (« a-t-il déclaré », le nom de la personne) ni
   points de suspension à l'intérieur. Sinon :
   - mots trouvés mais une condition manque → **à relire**, avec son code (`too_short`, `partial_sentence`,
     `outside_quotation_marks`, `across_quotations`, `incise`, `question_turn`, `elided`, `incise_removed`,
     `outside_article`, `final_mark` quand la citation termine en affirmation la question de la page ou
     l'inverse) ;
   - mots trouvés seulement sans leurs accents → **à relire** (`accents`), jamais un échec ;
   - mots absents, mais une suite de mots de la page de même longueur où au plus deux mots diffèrent, chacun d'au
     plus deux lettres, jamais une négation, un chiffre ou un nombre → **à relire** (`near_match`). Une fenêtre de
     mots, sans score : aucune bibliothèque de proximité ;
   - mots absents d'une page lue en entier (article d'au moins 120 mots, sans marque d'abonnement ni page de
     contrôle anti-robot) → **échec** : la contribution n'est jamais publique ; d'une page lue en partie (brève, mur
     de consentement) → à relire ; d'une page réservée aux abonnés → **erreur** (`paywalled`), donc non vérifiable
     (ADR-0009) ; d'une page anti-robot ou d'une application qui ne montre rien sans JavaScript → **erreur**
     (`unreadable`) ; aucun texte → erreur. L'abonnement se lit dans les données structurées
     (`isAccessibleForFree` faux) ou dans un avis à l'intérieur de l'article, jamais dans un lien du menu.

   Le texte publié est celui de la page (ses propres caractères, la ponctuation de fin de phrase comprise, jamais un
   guillemet), pas celui tapé par le contributeur, dès que les mots y sont trouvés. Seule exception : une page qui
   n'a donné aucun texte lisible, quand le compte est régulier (point 5) ; la contribution est alors publiée avec
   les mots tapés, étiquetée non vérifiable, et reste hors de la recherche par défaut. Le seuil « ≥ 95 → vérifié »
   de la feuille de route est abandonné.
   Limites connues, écrites dans la méthodologie : des mots entre guillemets peuvent être ceux d'un autre orateur
   cité ; un compte rendu à plusieurs orateurs ; une traduction entre guillemets. Elles sont mesurées, pas filtrées.
3. **Les codes HTTP** : 404 ou 410 → `url_reachable` échoue et le texte va en relecture ; 401, 403, 451, refus de
   robots.txt, redirection vers un autre site, contenu qui n'est pas du texte, extraction trop longue → erreur ;
   408, 429, 5xx, délai dépassé, nom introuvable → nouvelle tentative plus tard.
4. **L'audio et la vidéo** ne sont jamais téléchargés : `asr_match` va en relecture (`transcription_not_connected`)
   jusqu'à la transcription (après le MVP).
5. **Deux niveaux de compte** (ADR-0009). Un compte est **régulier** s'il a au moins 30 jours, au moins 10
   contributions qui ont publié un nouveau propos, aucune masquée ou retirée par la modération, ni contradiction ni
   refus depuis 90 jours (réglages). Une contribution non vérifiable d'un **nouveau** compte va en relecture ; celle
   d'un compte régulier est publiée non vérifiable. Quota : 20 par jour pour un nouveau compte, 100 pour un compte
   régulier. **Modifie ADR-0033, point 6** : la limite par client passe à la liste d'avant l'ouverture publique.
6. **Les éditeurs** sont reconnus par l'hôte exact de l'adresse **finale** (sans `www.`) ou par leur nouveau champ
   `hosts:` dans `publishers.yaml` ; une page en http n'a pas de niveau de confiance ; une redirection ne quitte pas
   l'hôte. La file crée la ligne `publisher` au nom de `bot:registry`.
7. **Les doublons.** Même source = l'adresse soumise ou finale, ou `(kind, external_id)` pour un tweet. Une citation
   contenue dans un propos **public** de la même personne sur la même source → refus (`already_present`). Une
   citation qui contient un tel propos et ajoute des mots, ou qui recouvre (au moins 4 mots) un propos non public de
   la source, un propos d'une autre personne sur la source, ou un propos masqué par la modération ou retiré pour
   motif légal de la personne sur **toute** source → relecture. Les mêmes mots venus d'une autre source sont permis
   (§11.5). « Recouvrir » : au moins 4 mots de suite en commun, ou la citation entière dans le propos ; « contenir »
   un propos de la personne, public ou non (masqué, retiré, en attente), vaut quelle que soit sa longueur : des mots
   retirés ne reviennent jamais parce qu'on les entoure d'autres mots. Les mots sont comparés comme pour le texte
   (sans typographie, casse ni accents). Les codes internes et les identifiants des propos restent dans les détails
   du contrôle ; l'API ne montre le contrôle des doublons que pour le refus `already_present`. Il reste un oracle : un contributeur voit
   qu'une proposition part en relecture, sans savoir pourquoi. S25 refusera d'approuver un recouvrement d'un propos
   retiré pour motif légal.
8. **L'écriture** passe par un `EntryWriter` extrait de l'import, en création seulement : couche `community`, origine
   `contribution`, contributeur = le compte, `source_record_id` = l'identifiant de la contribution, révisions
   signées par le contributeur (« contribution checked by paroles-verifier <version> »). La source est celle de
   l'adresse **finale**, où les mots ont été lus et la copie gardée : une page atteinte par une redirection peut
   ainsi avoir une seconde source, à l'adresse soumise, que les doublons et les verrous (points 1 et 7) traitent
   comme la même. Une source déjà publique ne change jamais ; une source qu'aucun propos public ne montre reçoit les
   champs lus sur la page. Une contribution en relecture garde ses contrôles, son statut et sa preuve
   (`contribution_evidence` : la copie de la page, son empreinte, l'adresse finale, l'heure, et son type tel que
   reçu, jeu de caractères compris, `application/json` pour la réponse d'oEmbed d'un tweet) ; S25 relancera
   `verify_entry` sur cette copie, lue comme la file l'a lue.
9. **Les copies de pages** : le corps reçu, compressé, d'abord dans `staging/`, puis lié dans `kept/<sha256>.gz` par
   la transaction de décision quand la contribution est publiée ou retenue. `ops purge` efface ce qui n'est plus
   référencé, la preuve des contributions finies sans publication, et toute copie plus vieille que
   `PAROLES_SNAPSHOT_RETENTION_DAYS` (365 jours ; ⚠️ durée à confirmer avec le juriste), dont l'archive passe à
   `expired`. Le dossier n'est jamais servi et `**/data/snapshots/` est ignoré par git.
10. **Les pseudonymes retirés** (ADR-0033, point 11) : `retired_handle(fingerprint)`, une empreinte
    HMAC(sous-clé, pseudonyme) avec sous-clé = HMAC(`PAROLES_AUTH_SECRET`, « paroles/retired-handle/v1 »), écrite
    dans la transaction de suppression ; l'inscription, l'ouverture du lien et `add-moderator` refusent un pseudonyme
    retiré comme un pseudonyme pris ; `delete-account` et `add-moderator` refusent de tourner sans le secret. Le
    secret ne change pas (ADR-0032, point 9 : les comptes deviendraient introuvables par leur adresse) ; une rotation,
    quand elle sera construite, devra garder les anciens secrets pour ce contrôle. Deux trous acceptés : une
    suppression faite avant la migration 0034 n'a laissé aucune empreinte (son pseudonyme est déjà effacé ; il n'y a eu
    de suppressions qu'en développement), et pendant les quelques secondes d'un déploiement, l'ancienne release peut
    encore supprimer un compte sans écrire l'empreinte.
11. **La trace** : chaque transition d'une contribution (y compris les deux retraits de S20) écrit
    `contribution.<événement>` dans l'audit, avec `{from, to}`.
12. **L'API** montre au contributeur les contrôles de la dernière décision (sorte, résultat, code), l'identifiant du
    propos publié, le nombre de tentatives en attente ; jamais le texte de la page, une clé, un score ni un code
    interne.
13. **Les adresses X** : x.com, twitter.com, t.co (et leurs sous-domaines) et les copies connues (Wayback d'une
    adresse X, miroirs de type nitter) ne sont jamais lus comme des pages ; seule l'adresse d'un tweet est acceptée,
    de type `social_post`, sans `spoken_at`. L'adresse d'un autre site dont une redirection mène à X est refusée
    comme t.co (`x_address_not_a_tweet`), quel que soit le compte : jamais publiée non vérifiable.
14. **Les tweets** sont lus par oEmbed (`url`, `omit_script=1`, `dnt=true`, `lang=en`), par un adaptateur à part
    dont la seule adresse est écrite dans le code. robots.txt reste respecté pour toute page ; ce n'est jamais un
    interrupteur du lecteur de pages. Un tweet dont l'auteur est un compte vérifié par le mainteneur
    (`persons.yaml`, champ `x_accounts`) a le niveau « identifié » et se publie seul si ses mots y sont ; un compte
    connu seulement par Wikidata (P2002), un autre compte, un retweet → relecture ; un tweet indisponible (404, 403,
    protégé, supprimé) → relecture, quel que soit le compte. Le texte comparé est celui du tweet, sans guillemets
    demandés ; mais des mots que le tweet met entre guillemets sont ceux d'un autre orateur : une proposition qui en
    contient, même en partie, ou qu'un guillemet de toute forme (simples, doubles, bas, chevrons, à l'envers) touche
    juste avant ou juste après, va en relecture (`quoted_in_tweet`, méthode `verbatim/4`, ajouté aux relectures des
    parties e et f) ; un tiret de dialogue ou un « X : » sans guillemets ne se voit pas (limite connue) ; le jour est celui qu'oEmbed écrit ; l'adresse gardée est `https://x.com/<compte>/status/<id>`.
    **Modifie ADR-0030** : la confirmation du mainteneur porte sur chaque compte, plus sur chaque tweet.
    ⚠️ La forme des réponses pour un retweet et pour un tweet citant ne sont pas vérifiées en ligne.
15. **Les comptes X** des personnes : `person.x_accounts` (vérifiés, depuis `persons.yaml`) et
    `person.x_accounts_wikidata` (P2002, meilleur rang, sans date de fin), `x_accounts_excluded` dans
    `persons.yaml` ; `registry sync` dit les comptes ajoutés et retirés.
16. **La lecture des pages** se protège des requêtes forgées : chaque adresse résolue doit être publique (ni privée,
    ni réservée, ni NAT64, ni multicast ; une IPv4 dans une IPv6 est déballée), vérifiée par le transport lui-même
    (httpcore avec un backend réseau qui contrôle l'adresse) ; aucun proxy ; 5 redirections au plus, suivies à la
    main ; robots.txt lu pour chaque étape (RFC 9309, gardé une heure) ; 5 Mo au plus, avant et après
    décompression ; 2 secondes entre deux requêtes au même site ; User-Agent
    `paroles-verifier/<version> (+<contact_url>)`. L'extraction tourne dans un processus enfant, limitée dans le
    temps ; le téléchargeur de trafilatura n'est jamais utilisé.
17. **Rien de privé ne sort** : journaux, `last_error`, audit et API ne portent que des codes fixes et des
    identifiants.
18. **La Wayback Machine** (`PAROLES_ARCHIVE_ENGINE=none|wayback`, `none` par défaut ; clés en `SecretStr`) : à la
    publication, une archive `wayback` en attente ; la demande ne retarde jamais une décision ; un refus pour charge
    laisse l'archive en attente et réessaie plus tard ; les clés seules n'allument rien ; `wayback` sans clé empêche
    la file de démarrer. **Reporté à S17b** (décision du mainteneur du 2026-12-18) : éteinte par défaut et sans clé
    en local, elle ne sert qu'une fois le site en ligne ; S21 garde la copie privée de chaque page (point 9).
19. **Les vecteurs et les thèmes** restent calculés à la main après la file (`index embed`, `topics assign`), comme
    après un import.
20. **L'évaluation** `verification_text_v1` (`docs/07-evaluation.md`) est écrite **avant** le code de comparaison,
    par des agents qui ne le voient pas : des pages fictives (articles, abonnés, interviews, tribunes, directs,
    comptes rendus officiels, tweets…) avec des cas attendus (`pass`, `review`, `fail`, `error`), plus des mutations
    générées (un mot changé, une négation, un nombre, un mot retiré). Partage par page, test verrouillé. Seuils :
    taux de faux positifs (un cas non authentique publié) au plus 0,01 et rappel des vraies citations « dans le
    périmètre » (phrase entière entre guillemets, fragment entre guillemets, compte rendu officiel, tweet) au moins
    0,90, sur la valeur. Les mutations sont générées (`mutations/1`), jamais écrites à la main ; les pages sont
    réparties par une recherche locale à graine fixe, pour que chaque sorte de page et chaque catégorie soient des
    deux côtés. Premier run sur dev (17 décembre 2026, 276 cas,
    `evals/results/2026-12-17_58dfb3d_verification_text_v1-dev_verbatim.json`) : faux positifs 0,000 [0,000–0,021],
    rappel dans le périmètre 1,000 [0,926–1,000], accord 0,967 ; les 9 cas montrés à tort sont des limites connues
    (6 autres orateurs, 3 traductions). La relecture de ce run a trouvé ce que le jeu ne voyait pas : un signe ou un
    symbole changé passait (-5 % pour 5 %, 2 % pour 2 €) et le texte gardé perdait un % final ou un signe initial ;
    corrigé par des tests unitaires (méthode `verbatim/2`, mêmes chiffres sur dev :
    `evals/results/2026-12-17_5afa63f_verification_text_v1-dev_verbatim.json`). Les cas générés ne sont jamais une
    suite de mots de leur page et ne peuvent pas passer : le taux des **cas écrits à la main** est donné à part,
    0,000 [0,000–0,080] sur 44 cas, la borne haute qu'il faut lire. Un test de la CI tient les bornes sur dev ; test
    est lu une fois, à la fin de S21. ⚠️ Pages synthétiques : la mesure sur de vraies pages vient avec S08b.
    **Run unique sur test** (18 décembre 2026, méthode `verbatim/4`, 300 cas,
    `evals/results/2026-12-18_c54aa30_verification_text_v1-test_verbatim.json`) : faux positifs 0,000
    [0,000–0,019] (cas écrits 0,000 [0,000–0,074]), rappel dans le périmètre 0,960 [0,865–0,989], rappel de toutes
    les vraies citations 0,585, part en relecture 0,220, accord 0,967 ; les deux bornes tiennent. Écart avec dev :
    deux vraies citations du périmètre vont en relecture (`outside_article`, `partial_sentence`) au lieu de passer,
    aucune ne passe à tort ; 8 limites connues montrées (5 autres orateurs, 3 traductions). Ce que le jeu ne mesure
    pas : un signe ou un symbole changé (tests unitaires seulement, pas de `verification_text_v2`, décision du
    mainteneur du 18 décembre 2026) et un tweet qui cite entre guillemets (aucun tweet de dev n'en a). Un écart à
    noter : le correcteur de la partie e a affiché par une recherche le début de deux lignes de `test.jsonl` (pages
    tw-05 et tw-06) ; rien n'a été réglé dessus, la règle des guillemets d'un tweet suit des tests unitaires écrits
    à la main.
21. **Dépendances** : trafilatura (Apache-2.0, extraction de l'article ; il tire lxml, htmldate, courlan,
    dateparser, sous licences permissives), lu dans un processus fils sans réseau ; httpcore et anyio, déjà installés
    par httpx, déclarés directement parce que le transport les utilise. rapidfuzz, prévu d'abord, n'est pas pris : la
    proximité est une fenêtre de mots (point 2).

## Conséquences
- Positives :
  - un mot changé, une négation, une phrase du journaliste ne sont jamais publiés comme une citation : au pire, ils
    attendent une relecture ;
  - le texte public est celui de la source, pas celui du contributeur ;
  - aucune dépendance de file, une seule base ; la file suit la même règle de verrouillage que S20 ;
  - les tweets des comptes vérifiés se publient sans relecture, sans scraping ni API payante ;
  - l'évaluation est écrite avant le code et verrouillée ; le rapport donne une borne haute du taux de faux positifs.
- Négatives / dettes :
  - beaucoup de cas en relecture (citation sans guillemets, page partielle, incise), sans modération avant S25 ;
  - oEmbed est appelé malgré son robots.txt, sur la foi de la documentation d'X (point 25 de la checklist) ;
  - des mots entre guillemets peuvent être ceux d'un autre orateur ; une traduction peut passer ;
  - « archive en deux clics » (S13) reste sans archive publique tant que la Wayback Machine n'est pas construite
    (reportée à S17b) ;
  - la limite par client attend l'ouverture publique ;
  - une contribution prise par la file peut encore être retirée : le travail fait est jeté.
- Suivi :
  - S25 : relecture des contributions retenues (relancer `verify_entry` sur la copie, refuser un recouvrement d'un
    propos retiré pour motif légal) ;
  - S08b : mesurer sur de vraies pages ;
  - un import qui rencontre les mots d'un propos communautaire sur sa source ;
  - revoir les seuils des niveaux de compte et des quotas après les essais en local ;
  - si X change oEmbed ou ses conditions, revoir le point 14 ;
  - un compte vérifié est reconnu par son nom : un nom libéré puis repris par un autre passerait tant qu'il reste dans
    `x_accounts` (le mainteneur le retire dès qu'il apprend le changement, `docs/ops/dev.md`) ; reconnaître le compte
    par son numéro (Wikidata P6552) si oEmbed le donne un jour.
