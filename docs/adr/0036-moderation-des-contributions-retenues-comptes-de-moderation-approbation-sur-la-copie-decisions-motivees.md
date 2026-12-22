# 0036. Modération des contributions retenues : comptes de modération à part, approbation sur la copie gardée, décisions motivées envoyées par courriel (S25)

- Statut : proposed (point 3 amendé par ADR-0037 pour les lots d'import : un lot se décide sur les vérifications de
  son échantillon, sans copie gardée ; point 6 : les éléments retenus d'un import et la « suite de S20 » vont à S35)
- Date : 2026-12-19
- Décideur(s) : mainteneur (choix Q1 à Q6 du plan de S25, approuvé le 19 décembre 2026 ; Q7 à Q13 du plan de S25c,
  approuvé le 21 décembre 2026 ; complété le 22 décembre 2026)

## Contexte

S21 (ADR-0034) publie seule une contribution dont les mots sont retrouvés tels quels sur la source, et en retient
d'autres pour une personne : des mots hors guillemets, une page lue en partie ou réservée aux abonnés, le tweet d'un
compte que le mainteneur n'a pas vérifié, des mots qu'un tweet cite, toute source audio ou vidéo tant que S22 n'est
pas branchée. Jusqu'à S25, rien ne les décidait : elles restaient `awaiting_review` pour toujours. La modération
n'existait qu'en ligne de commande, et pour les propos publiés seulement (S15, ADR-0027).

S25 (`docs/05-roadmap.md`) réunissait beaucoup : la file, les personnes proposées (suite de S24), les recours, les
signalements et les retours de classement sur le site. Six questions demandaient une décision ; leurs réponses sont
celles du plan approuvé. Ce document dit les parties **S25a** (les contributions retenues décidées sur le site),
**S25b** (les personnes proposées, le profil public) et **S25c** (recours, signalements et retours de classement sur
le site ; sept autres questions, Q7 à Q13, tranchées par le plan de S25c).

Contraintes :

- **Rien de ce qui n'est pas vérifié n'est public** (principe 4). Une approbation ne doit publier que ce qu'une
  personne a constaté, et laisser une trace qui dit qui l'a constaté et sur quoi.
- **Une décision porte ses faits et son fondement** (ADR-0027, règle du code : « A moderation decision always
  carries its facts and its ground »). Le contributeur reçoit l'exposé des motifs. ⚠️ Le règlement sur les
  services numériques (DSA, art. 17) demande cet exposé pour une restriction ; sa forme exacte reste à relire par un
  juriste (`docs/08-legal-checklist.md`).
- **Une seule personne** exploite le site, et elle contribue aussi.
- **La règle de verrouillage par compte** (ADR-0033 point 8) : toute écriture sur les contributions d'un compte
  tient d'abord la ligne du compte.

## Options envisagées

1. **Découper S25** en trois parties, chacune verte (lint, tests, tests d'intégration, e2e) et poussée sur accord
   (**retenue**) — ou tout faire d'un bloc (environ 80 tests, une seule revue : trop long à relire).
2. **Les comptes de modération** : des comptes administrateurs à part, comme en S15 (**retenus**), dont les actes
   sont signés « la modération » ; ou un rôle posé sur un compte humain (un seul compte, mais l'historique signerait
   d'un pseudonyme). Un compte de modération doit pouvoir se connecter : `admin add-moderator` demande désormais une
   adresse. Il ne contribue pas (403) : un compte qui décide ne se propose rien à lui-même. Ses connexions sont
   inscrites au journal d'audit. Tant qu'il n'y a qu'un mainteneur, il relit ses propres contributions (faites depuis
   son compte humain) : lier un compte de modération au compte de la personne qui le tient viendra avec un deuxième
   modérateur.
3. **Ce qu'une approbation publie** :
   - a. **les caractères de la page gardée** chaque fois que la vérification y a retrouvé les mots ; les mots du
     contributeur seulement quand la copie ne peut pas les montrer (page réservée aux abonnés, illisible, lue en
     partie, mots hors de l'article) ou pour un son ou une vidéo, avec l'attestation « lu tel quel à la source »
     (**retenue**) ;
   - b. toujours les mots tapés par le contributeur : plus simple, mais une coquille ou une apostrophe différente
     deviendrait une « citation » que la source ne porte pas (principe 1).
4. **Relire la page aujourd'hui, ou la copie gardée.** Relire la page en ligne au moment de décider (elle a pu
   changer, disparaître, ou être modifiée pour faire passer une proposition) ; ou relancer les vérifications sur la
   **copie privée** que le vérificateur a gardée (`contribution_evidence`, ADR-0034), jamais sur la page du jour
   (**retenue**). La décision porte sur ce que la vérification a lu ; la copie a son empreinte SHA-256.
5. **Prévenir le contributeur** : par courriel envoyé dans la transaction de la décision (un serveur de courrier
   lent ou en panne bloquerait la décision, ou l'annulerait) ; ou **après la validation**, la décision gardant la
   trace « non encore dite » (`notified_at` vide), et une tâche quotidienne qui renvoie ce qui n'est pas parti
   (`moderation notify-pending`) (**retenue**). La page de la contribution montre la décision dans tous les cas.
6. **Ce qui sort de S25** (chaque élément déplacé, rien d'abandonné) : corriger un étiquetage (`relabel`, après
   S08b), corriger une attribution (`correct_attribution`, V3), le droit de réponse sur le site (la ligne de commande
   reste ; la file en donne le nombre), les éléments retenus d'un import et la « suite de S20 » (S37, qui construit
   la relecture des lots d'import ; la file en donne le nombre) (**retenu**).

## Décision

**S25a : une file de modération sur le site, pour les contributions retenues.**

1. **Comptes** (option 2) : comptes administrateurs à part, rôle `moderator`, adresse demandée par
   `admin add-moderator` (chiffrée, comme celle d'un compte, ADR-0032) ; un compte administrateur ne contribue pas
   (403) ; ses connexions sont auditées. Le rôle est relu dans la transaction de chaque décision : un compte qui perd
   le rôle ne décide plus rien.
2. **La file** (`GET /v1/moderation/contributions`) : les contributions `awaiting_review` proposées par une personne,
   les plus anciennes d'abord, avec les codes des vérifications qui les ont retenues ; et le nombre de ce qu'elle ne
   montre pas encore (éléments d'import retenus, demandes de droit de réponse). La lecture d'une contribution donne
   l'entrée telle qu'envoyée, chaque vérification de sa dernière décision automatique, les propos du site qu'elle
   recouvre, la copie gardée et les décisions déjà prises.
3. **Relire avant d'approuver** (option 4) : `POST …/preview` relance les vérifications sur la copie gardée et dit
   ce qu'une approbation publierait (`domain/review.py`, `approval_basis`), sans rien écrire. Une approbation envoie
   les mots que la relecture a montrés (`expected_text`) : s'ils ont changé depuis (la copie a été purgée, une autre
   décision est passée), elle est refusée (409) et la page relit la contribution.
4. **Ce qu'une approbation publie** (option 3a) : les caractères de la page quand les mots y ont été retrouvés ; les
   mots du contributeur, avec l'attestation « lu tel quel à la source » (`read_at_source`) **et** l'attestation
   `persons_words` (aucun contrôle n'a lu les mots à la source : leurs guillemets, la voix qui les dit), pour un son,
   une vidéo ou une copie qui ne montre pas les mots ; l'attestation « ce sont les mots de la personne » (`persons_words`) pour des
   mots hors guillemets, le tweet d'un compte non vérifié ou des mots qu'un tweet cite (la règle lit toutes les
   raisons du contrôle des mots, pas seulement la première : des mots coupés et hors guillemets demandent aussi
   l'attestation). **Aucune approbation** pour
   des mots contredits ou différents, un retweet, une vérification qui refuse (format, personne, doublon), un lien
   mort, une source sans copie (sauf un son ou une vidéo) ou dont la copie gardée n'est plus lisible, un recouvrement d'un propos masqué par la modération (le
   rétablir par `moderation restore` à la place) ou retiré pour une raison légale ; une lecture qui a échoué pour une
   raison passagère dit « réessayez ». Ces raisons forment une liste fermée du contrat (`ApprovalRefusal`), que le
   site dit en français. Le propos publié porte le niveau `human_verified` et le même chemin d'écriture que les
   vérifications (l'`EntryWriter`, une révision « approved by the moderation »).
5. **Refuser** ne demande pas de relecture : les deux motifs suffisent. La contribution d'un compte supprimé depuis ne
   peut qu'être refusée, et sa décision n'est dite à personne (`sent_to_author` faux).
6. **Chaque décision** écrit une `moderation_action` (cible : la contribution ; type `approve` ou `reject` ; faits,
   fondement, attestations ; `automated` faux) et un événement d'audit `moderation.approve` ou `moderation.reject`,
   dans la transaction qui change le statut. Ordre des verrous : le compte du contributeur (`users.hold`), sa
   suppression relue, la contribution, puis les verrous consultatifs des recouvrements ; la ligne du modérateur est
   lue, jamais verrouillée. La purge de rétention saute une copie qu'une décision tient (`SKIP LOCKED`).
7. **Dire la décision** (option 5) : après la validation, un courriel au contributeur (`application/notices.py`,
   `decision_mail`) : ce qui a été décidé, les faits, le fondement, « par une personne de la modération, pas de façon
   automatique », où contester (page « Contact DSA »), et le recours à un organe extrajudiciaire ou au juge. ⚠️ Texte
   à relire par un juriste. Un envoi qui échoue laisse `notified_at` vide ; `paroles moderation notify-pending`, dans
   la tâche quotidienne (`deploy/daily.sh`), renvoie ce qui n'est pas parti. Le contributeur lit aussi la décision
   sur la page de sa contribution (`GET /v1/contributions/{id}`, champ `decision`).
8. **Une copie refusée reste six mois** (`APPEAL_WINDOW_MONTHS`), le temps qu'un recours (S25c) puisse la relire ;
   ⚠️ six mois est le minimum que le DSA donne au recours interne (art. 20), à confirmer par un juriste. Les copies
   des contributions retirées ou refusées par la vérification automatique partent comme avant.
9. **Les routes** sont des routes de session : elles lisent le cookie de session (`get_session_token`), vérifient
   l'`Origin` de chaque écriture (`require_trusted_origin`), ne sont ni indexées ni mises en cache. Sans clé des
   adresses ou sans registre des éditeurs lisible, elles répondent 503 (la modération relit la copie avec les règles
   des éditeurs).
10. **Le site** : un lien « Modération » dans l'en-tête des comptes de modération (et pas de « Contribuer ») ;
    `/moderation` (la file) ; `/moderation/contribution/[id]` (la proposition, ses vérifications en mots, les propos
    recouverts, la copie, les décisions passées ; relire la copie, les mots publiés, les attestations à cocher, les
    faits et le fondement, approuver ou refuser). Le contributeur voit la décision sur sa page, et peut retirer une
    proposition tant qu'un relecteur ne l'a pas décidée.

**S25b : les personnes proposées, décidées sur leur élément Wikidata ; le profil public réglable.**

11. **Une personne proposée** (`add_person`, ADR-0035 Q1) attend un modérateur au statut `submitted` : la
    vérification automatique ne la lit pas. Ses deux flèches sont à elle (`PERSON_TRANSITIONS`,
    `domain/contribution.py`) : `submitted` → `published` (acceptée) ou `rejected` (refusée) ; une proposition de
    propos ne les a jamais. Elles ont leur liste (`GET /v1/moderation/persons`, les plus anciennes d'abord) et leur
    page (`/moderation/personne/[id]`).
12. **Lire l'élément avant d'accepter** : `POST …/persons/{id}/preview` lit l'élément Wikidata que le modérateur
    nomme (prérempli avec celui du contributeur, qu'il peut changer) : ses libellés, s'il est un être humain
    (P31 = Q5, lu par la même requête que `registry sync`), ses pays, ses partis et fonctions, la référence de
    l'Assemblée qu'une acceptation garderait (avec un lien vers la page de l'Assemblée pour cette référence, où le
    modérateur la vérifie) et la personne du site qui la porte déjà, et la personne du site qui porte déjà
    l'élément. Rien n'est écrit. L'API lit Wikidata sans cache disque, deux essais, dix secondes ;
    Wikidata injoignable : 503, rien n'est écrit.
13. **Accepter** (`POST …/acceptance`) écrit la personne dans `person` (couche `community`, base de notoriété
    `moderator_decision`, statut `active`) par le même constructeur que `registry sync` (`application/registry.py`,
    `directory_person`) : nom affiché, élément, pays, partis et fonctions de Wikidata, type choisi par le
    modérateur (`politician`, `scientist`, `intellectual`, `other`). Seulement si l'élément existe, est un être
    humain, et que le nom affiché est **un de ses libellés** (refus en mots fixes, `PersonRefusal` : 422) ; un
    élément déjà porté par une personne active : 409 avec son identifiant ; une ligne proposée ou refusée de cet
    élément est reprise (même identifiant). **Aucun alias d'attribution, aucun compte X vérifié** : ils restent ceux
    que le mainteneur écrit dans `persons.yaml`. Les alias de recherche et les comptes X de Wikidata sont gardés comme
    pour toute personne : de la recherche seulement, jamais vérifiés. **La référence de l'Assemblée nationale est
    gardée** (P4123, quand l'élément en a une seule), comme `registry sync` la garde : `paroles adapt an` attribue à
    la personne ses interventions par cet identifiant officiel, et n'en garde aucune que le compte rendu nomme
    autrement que par son nom affiché (le contrôle `Person.is_named`, sur `attribution_names()`). L'acceptation
    envoie la référence que le modérateur a lue : si celle que Wikidata donne au moment d'accepter n'est plus celle-là
    (une autre, aucune ou plusieurs), rien n'est écrit (409 `item_changed`). Une référence, une personne : déjà portée par une autre, l'acceptation répond 409
    `an_reference_taken` (avec cette personne quand le site la montre) et n'écrit rien. La révision de la personne a pour auteur le modérateur et renvoie à la proposition (`contribution_id`).
14. **Refuser** (`POST …/rejection`) n'écrit rien dans `person` ; la proposition n'est visible que de son
    contributeur, dans son compte.
15. **Comme pour une contribution retenue** (points 5 à 7) : la règle de verrouillage par compte, une
    `moderation_action` et un événement d'audit dans la transaction, le courriel après la validation (« la
    personne que vous avez proposée est ajoutée au site », avec le lien de sa page ; ou « n'est pas ajoutée »), une
    proposition d'un compte supprimé qui ne peut qu'être refusée. Le contributeur lit la décision, et le lien de la
    personne ajoutée, sur la page de sa proposition.
16. **`registry sync` laisse une personne acceptée** telle quelle tant que `persons.yaml` ne la nomme pas ; une
    entrée de `persons.yaml` pour son élément l'adopte ensuite (même identifiant, créateur gardé). Une acceptation et
    `registry sync` tiennent le même verrou consultatif, celui des écritures de personnes (`PERSON_WRITES`, la
    synchronisation une fois, avant de lire) : deux acceptations, ou une acceptation et une synchronisation, se
    suivent, et la seconde trouve la personne que la première a écrite, par son élément comme par sa référence de
    l'Assemblée. Une entrée de `persons.yaml` dont la référence est déjà celle d'une autre personne fait échouer la
    synchronisation, qui nomme les deux éléments ; une référence que Wikidata déplace d'un élément du registre à un
    autre est écrite dans l'ordre qui la cède d'abord, quel que soit celui du fichier ; seul un cycle (un échange, ou
    des références passées en rond) n'a pas d'ordre et fait échouer la synchronisation, qui le nomme.
17. **Le profil public se règle** (`POST /v1/account/profile`, case de « Mon compte ») : public par défaut
    (ADR-0035 Q3) ; masqué, `/contributeur/HANDLE` répond comme pour un pseudonyme inconnu. Les propos publiés
    nomment toujours leur contributeur (principe 4). Un compte de modération n'a pas de profil (403). Chaque
    changement est audité (`app_user.profile_changed`).

**Amende ADR-0035, point 1** : `persons.yaml` et `registry sync` ne sont plus la seule entrée d'une personne ; une
personne acceptée par un modérateur en est une autre, attribuée seulement par son nom affiché, un libellé Wikidata
qu'un modérateur a confirmé, et, à l'Assemblée nationale, par sa référence officielle (P4123) avec ce même nom.

**S25c : le recours, les décisions sur un propos, les signalements et les retours de classement sur le site.**

Options écartées par le plan de S25c : une route qui rend la première page de chaque liste (Q7 b : une seule 503
vidait toute la page) ; garder la ligne de commande de S15 à part (Q8 b : jamais dite, autre ordre des verrous) ;
une décision par signalement (Q9 b) ; pas de relecture des retours (Q11 b) ; un recours possible contre un retrait
pour raison légale, toujours maintenu (Q12 b) ou réversible (Q12 c : changerait ADR-0027 point 6) ; une seule
poussée (Q13 b).

18. **Le recours** (Q4 de S25, Q10, Q12 ; `domain/appeal.py`) : le contributeur conteste, depuis la page de sa
    contribution (`POST /v1/contributions/{id}/appeal`), une décision **prise par une personne** sur son élément :
    le refus d'une contribution ou d'une personne proposée, le masquage d'un propos qu'elle a publié (`APPEALABLE`).
    **Une fois par décision**, et la réponse est définitive sur le site (`final`). Ni un retrait pour raison légale
    (rien ne lève `removed_legal`, ADR-0027 point 6 ; la page et le courriel donnent le point de contact, l'organe
    extrajudiciaire et le juge ⚠️), ni un refus automatique (son exposé est sur la page de la contribution, en mots
    fixes : art. 17 ⚠️) ne se contestent sur le site. Le dernier jour est le jour UTC six mois après la décision
    (ramené à la fin d'un mois court), et le recours est reçu jusqu'à la fin de ce jour (minuit UTC, jamais plus tôt
    que la journée d'un lecteur à Paris) ; la page et le courriel donnent cette date. La page envoie la décision
    qu'elle montre (`decision_id`) : une autre prise depuis, 409 `changed`. Accepter les CGU n'est pas demandé pour
    contester. L'explication (2 000 caractères au plus) n'est jamais journalisée, ni dans l'audit, ni dans une
    erreur ; les modérateurs la lisent par un GET jamais mis en cache, son auteur sur sa page et dans son export.
19. **Un recours rouvre l'élément** : une contribution refusée repasse en `awaiting_review` (une personne proposée
    en `submitted` : `ContributionEvent.APPEAL`), dans la file, marquée ; `rejected` n'est plus un état final. Elle
    se décide comme avant : approuver ou accepter **renverse** le refus, refuser le **maintient**. Un propos masqué
    reste masqué ; son recours attend dans sa liste (`/moderation/recours/[id]`, `application/appeal_desk.py`) :
    rétablir (`restore`) ou maintenir (`uphold`, sans révision), avec les deux motifs. Un retrait pour raison légale
    pris pendant le recours d'un masquage le clôt (maintenu). Un élément rouvert ne se retire pas (409 : le retrait
    lèverait le refus contesté) ; la suppression du compte retire ses recours ouverts (`appeal.withdrawn`). Pour le
    niveau du contributeur, un recours ouvert ne lève pas le refus, un maintien ne relance pas les 90 jours, un
    renversement le lève. Audit `appeal.received`, `appeal.reversed`, `appeal.upheld` : des identifiants seulement.
20. **Les décisions sur un propos** (Q8) : un seul cas d'usage (`ModerateStatement`) pour le site et la ligne de
    commande, qui tient les verrous dans l'ordre de l'ADR-0033 point 8 : le compte du contributeur d'un propos
    communautaire (quand c'est celui d'une personne), le recours ouvert de sa contribution (la ligne de la
    contribution n'est pas verrouillée), la prise de parole, puis **tous** ses signalements ouverts en une requête
    (`ORDER BY id FOR UPDATE`). Les faits sont écrits pour le contributeur (`sent_to_author`) quand le
    propos est celui d'un compte de personne ; la décision lui est envoyée comme une décision sur sa contribution.
    Des motifs qui contiennent le nom (trois caractères au moins) ou l'adresse de l'auteur d'un signalement qu'ils
    closent sont refusés (422 en mots fixes, jamais renvoyés) ; les deux champs le rappellent. Le journal dit
    `moderation_decided` (identifiants), du site comme de la commande. Les décisions de S15 (faits jamais écrits pour
    personne) restent non dites.
21. **Un masquage ou un retrait pour raison légale clôt tous les signalements ouverts du propos** (Q9) ; chaque
    signalement clos garde la décision qui y répond (`report.decision_id`). Un propos masqué ne peut plus être
    signalé : l'envoi lit le propos `FOR KEY SHARE`, public seulement, et un masquage qui croise un signalement
    l'emporte. Un rétablissement après un recours rattache à sa décision les signalements que le masquage avait
    clos (leur `decision_id` est réécrit, `decision_sent_at` vidé) : leurs auteurs l'apprennent ; le lien de la
    première décision à ces signalements reste dans son événement d'audit (`report_ids`, identifiants seulement). Le
    rejet d'un signalement est une décision (`reject_report`, cible `report`,
    audit `moderation.reject_report` avec les identifiants) ; `report.rejected`, qui gardait les motifs dans l'audit,
    n'est plus écrit.
22. **Dire la décision à l'auteur d'un signalement** (art. 16, paragraphe 5 ⚠️) : après la validation, à l'adresse
    qu'il a donnée, « Suite donnée à votre signalement (référence …) » : la date de réception et de décision, la
    catégorie, la décision en mots fixes, son fondement, prise par une personne, comment la contester
    (`/contact-dsa#contester`), l'organe extrajudiciaire ou le juge ; jamais les faits, les mots du propos ni le
    contributeur. Puis `decision_sent_at` et l'audit `report.decision_sent`. `moderation notify-pending` renvoie
    aussi ces courriels. Un signalement clos avant la migration 0039 n'a pas de décision : il n'est jamais envoyé.
23. **Les signalements sur le site** (`application/report_desk.py`) : une liste sans nom, sans adresse, sans
    explication (prioritaires d'abord) ; la page ne montre le signalement qu'après sa **lecture**, un POST audité
    (`report.identity_read`) qui le passe `in_review` : l'explication, le nom, si une adresse existe (jamais
    l'adresse, que le site utilise lui-même pour envoyer la décision ; la commande `show` la montre encore), le
    propos, les décisions passées et les autres signalements ouverts. Puis masquer, retirer pour raison légale ou
    rejeter.
24. **Les retours de classement** (Q11, `application/feedback_desk.py`) : relus **une fois**, « gardé pour
    l'évaluation » (`kept`) ou « sans suite » (`dismissed`) ; sans suite, le commentaire est effacé dans la même
    transaction par une fonction du propriétaire (`erase_feedback_comment`, `SECURITY DEFINER` : le rôle de
    l'application ne peut toujours pas modifier un retour), audit `feedback.reviewed` (l'issue) et
    `feedback.comment_erased` (sans détail). Ni `moderation_action` ni courriel : le lecteur est anonyme. Un retour
    gardé peut donner au jeu d'évaluation son passage et un classement corrigé, sous une hypothèse réécrite, jamais les
    mots du lecteur (le dépôt est public). La relecture montre l'hypothèse tant que la recherche est gardée.
25. **La page d'accueil de la modération** (Q7) : `GET /v1/moderation/queue` rend le nombre de ce qui attend dans
    chaque section, sans donnée personnelle, sans registre ni Wikidata ; chaque section de `/moderation` se charge
    et échoue seule. Les bureaux des recours, des signalements, des retours et des nombres répondent 503 sans clé des
    adresses ; la file des contributions retenues garde son 503 sans registre.
26. **L'export** d'un compte rend les décisions sur ses contributions et leurs propos (les faits seulement s'ils lui
    ont été écrits, jamais le modérateur) et ses recours ; un compte de modération rend ses événements d'audit sans
    leurs détails.
27. **Les CGU du 22 décembre 2026** (`TERMS_VERSION`) disent le recours (#recours), la modération des contributions,
    des personnes et des signalements, le refus automatique ; la page de contact dit la suite d'un signalement et
    comment la contester (#contester) ; la politique de confidentialité, qui lit un recours et un retour, et combien
    de temps ils restent. Une seule nouvelle acceptation pour tout S25. Le délai de six mois est écrit dans les CGU
    et la page de contact : un test le garde égal à `APPEAL_WINDOW_MONTHS`. ⚠️ Textes à relire par un juriste.
28. **Rétention** (migration 0039) : un recours retiré, ou d'un compte supprimé, part à la purge suivante ; un
    recours qui a reçu une réponse, 3 ans après elle ⚠️ ; un recours ouvert jamais. La copie d'une contribution
    refusée reste jusqu'à deux jours après le dernier jour du recours ; celle d'une contribution dont le recours est
    ouvert, tant qu'il l'est ; celle d'un refus maintenu part au passage suivant. Une relecture de retour part avec
    son retour (12 mois). La migration 0039 ne se défait pas une fois utilisée (elle refuse tant qu'un recours, une
    relecture ou une décision de signalement existe).

**Amende** :

- **ADR-0023** (retours de classement) : un retour n'est plus seulement lu par le mainteneur ; la modération le
  relit sur le site, et un retour classé sans suite perd son commentaire (par la fonction du propriétaire, pas par
  le rôle de l'application).
- **ADR-0027, points 2 à 6** : l'identité de l'auteur d'un signalement se lit aussi sur le site (le nom ; un POST
  audité), et son adresse sert à lui envoyer la décision (point 2) ; la modération n'est plus seulement en ligne de
  commande (point 3) ; `uphold` et `reject_report` s'ajoutent aux actions (point 4) ; une décision sur un propos
  clôt tous ses signalements ouverts et les prévient (point 5) ; un rétablissement peut être la réponse à un recours,
  et rien ne lève toujours un retrait pour raison légale (point 6).
- **ADR-0032, point 13** : l'export rend aussi les décisions sur les contributions du compte et ses recours.
- **ADR-0033, point 8** : l'ordre des verrous s'allonge, et chaque chemin en prend une partie dans cet ordre :
  le compte toujours d'abord ; une décision sur une contribution, puis la contribution, son recours ouvert et les
  verrous de décision ; une décision sur un propos, puis le recours ouvert, le propos et ses signalements ; la
  suppression du compte, puis ses recours ouverts, puis ses contributions en attente (qu'elle retire).
- **ADR-0034, point 9** : la purge ne touche pas la copie d'une contribution dont le recours est ouvert, et garde
  celle d'un refus jusqu'à deux jours après son dernier jour de recours.

## Conséquences

- Positives :
  - ce que la vérification retient n'attend plus pour toujours : une personne le décide, avec ses raisons, et le
    contributeur les reçoit ;
  - une approbation ne publie jamais des mots que ni la page ni une personne n'a constatés ; la copie relue est celle
    que la vérification a lue, avec son empreinte ;
  - un courrier en panne ne bloque ni n'annule une décision ;
  - un pseudonyme dont le profil est masqué est nommé sans lien : rien ne mène à une page « introuvable »
    (`contributor_profile`, relecture de S25b) ;
  - (S25c) chaque décision prise par une personne peut être contestée une fois, et sa réponse dite ; chaque auteur
    de signalement qui a donné une adresse apprend la suite donnée, sans que le contributeur apprenne qui il est ;
  - (S25c) la commande et le site prennent les mêmes décisions sur un propos, par le même code, dans le même ordre
    de verrous ;
  - (S25c) un retour de classement n'est plus lu au hasard : il est relu une fois, et un commentaire sans suite ne
    reste pas un an.
- Négatives / dettes :
  - le mainteneur relit ses propres contributions tant qu'il est seul (dit ici, et sur la page de méthodologie) ;
  - les éléments d'import retenus (S37) et les demandes de droit de réponse (ligne de commande) ne sont pas sur le
    site : la page d'accueil de la modération en donne le nombre ;
  - (S25c) un retrait pour raison légale ne se conteste pas sur le site : un contributeur qui le conteste écrit au
    point de contact ; si le DSA (art. 20) le demande malgré l'art. 19, il faudra un recours qui ne peut que le
    maintenir, ou qui le lève (une modification de l'ADR-0027 point 6) ⚠️ ;
  - (S25c) tant qu'il est seul, le mainteneur répond aux recours contre ses propres décisions ; ⚠️ à relire par un
    juriste (art. 20 : un examen sous la supervision d'un personnel qualifié, qui ne soit pas arbitraire) ;
  - une personne acceptée n'a ni alias d'attribution ni compte X vérifié : ses tweets attendent une relecture et un
    nom écrit autrement que son nom affiché ne lui attribue rien, tant que le mainteneur ne l'a pas inscrite dans
    `persons.yaml` ;
  - une référence de l'Assemblée fausse dans Wikidata, reprise à l'acceptation, ferait attribuer à la personne les
    interventions d'une autre, si leurs noms dans le compte rendu sont les mêmes (le contrôle du nom arrête les
    autres) : la lecture de l'élément montre la référence que l'acceptation garde, ce qu'elle fait et un lien vers la
    page de l'Assemblée pour cette référence, où le modérateur vérifie qu'elle est celle de la personne ;
  - `docker-compose.yml` monte le registre et les copies du vérificateur dans l'API, en lecture seule ; le serveur
    (S17b) devra faire de même ;
  - les textes du courriel et le délai de six mois attendent une relecture juridique.
- Suivi (conditions pour réviser cette décision) :
  - un deuxième modérateur : lier un compte de modération au compte de la personne qui le tient, pour qu'elle ne
    décide pas ses propres contributions, et qu'un recours soit relu par une autre personne que celle qui a décidé ;
  - S22 : quand la transcription sera branchée, un son ou une vidéo ne demandera plus l'attestation « lu tel quel à la
    source ».
  - Écarts au plan de S25c : les décisions sur un propos prises sur le site écrivent aussi `moderation_decided` dans
    le journal ; la page d'un signalement ne lit rien avant le bouton « Lire le signalement » ; l'effacement d'un
    commentaire a son propre événement d'audit (`feedback.comment_erased`) ; le modèle `AppealedStatementOut` est
    devenu `ModeratedStatementOut` (il sert aussi aux signalements).
  - Écart à la décision Q5 du plan (relecture de S25a) : les mots du contributeur demandent aussi `persons_words`.
    Q5 ne demandait que `read_at_source` ; or, lus à la source par la seule personne de l'équipe, rien ne dit qu'ils
    étaient entre guillemets, ni que la voix entendue était celle de la personne.
