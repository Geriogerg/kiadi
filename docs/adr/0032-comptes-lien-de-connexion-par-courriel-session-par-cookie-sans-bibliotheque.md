# 0032. Comptes : connexion par un lien envoyé par courriel, session par cookie, code maison sans bibliothèque (S19)

- Statut : proposed
- Date : 2026-12-16
- Décideur(s) : mainteneur

## Contexte
La V2 (ADR-0031) commence par les comptes des contributeurs (S19) : la contribution (S20), la vérification (S21),
l'interface (S24) et la modération (S25) en dépendent. Elle se teste d'abord **en local**, le mainteneur jouant un
contributeur ; l'ouverture publique attend l'avis du juriste et la checklist juridique (`docs/08-legal-checklist.md`).

Ce qui existe :
- la table `app_user` depuis S01 (`handle`, `email_hash` « HMAC à clé de l'adresse normalisée », `email_encrypted`,
  `roles`, `deleted_at`), jamais remplie pour une personne : seuls des robots et des modérateurs créés en ligne de
  commande (`paroles admin add-moderator`, ADR-0027) y figurent ;
- le chiffrement des adresses (Fernet, `PAROLES_PII_KEY`, rotation par `paroles ops rotate-pii-key`, ADR-0027), le port
  d'envoi de courriel (console en développement, SMTP en production), la limitation par client en base (empreinte
  HMAC de l'adresse IP, verrou consultatif) ;
- une API qui ne connaissait ni cookie ni compte (CORS sans `allow_credentials`, test S16-F2), un site qui appelle l'API
  sur une autre origine en développement (`localhost:3000` → `localhost:8000`) et sur la même en production (Caddy).

Contraintes : aucun service payant ni extérieur pendant les tests (ADR-0030, ADR-0028) ; aucune donnée personnelle
dans les journaux, les erreurs, l'audit ou un service extérieur ; dépôt public ; une personne seule exploite le site.
L'étude technique (`docs/02-tech-study.md`) penchait pour FastAPI Users derrière un port, « à réévaluer » ; le risque
R16 note que cette bibliothèque est en mode maintenance.

Le plan a été relu par trois critiques indépendantes (sécurité, données personnelles et droit, testabilité) avant
d'écrire le code ; leurs remarques sont intégrées ci-dessous.

## Options envisagées
**Bibliothèque ou code maison**
1. **FastAPI Users** : inscription, vérification, réinitialisation toutes faites ; mais bâtie autour des mots de
   passe et de ses propres modèles, en mode maintenance, et le lien magique n'y est pas natif.
2. **Authlib / Starlette SessionMiddleware** : utile pour OAuth ; la session signée de Starlette demande
   `itsdangerous` et met l'état dans le cookie (pas de révocation côté serveur).
3. **Code maison** sur la bibliothèque standard (`secrets`, `hmac`, `hashlib`) et `cryptography` (déjà là) : peu de
   code (lien à usage unique, session opaque en base), aucune dépendance ; à nous d'en garantir la sûreté, par des tests.

**Mode de connexion**
1. Mot de passe : à stocker (Argon2, nouvelle dépendance), à réinitialiser… par courriel de toute façon.
2. **Lien envoyé par courriel** : rien à stocker de secret côté utilisateur ; l'adresse est prouvée à chaque
   connexion.
3. OAuth GitHub : prévu, mais il faut une application GitHub déclarée et une adresse publique de retour.

**Protection contre la falsification de requête (CSRF)**
1. Jeton synchronisé ou double cookie : utile pour des formulaires HTML ; le site n'envoie que du JSON par `fetch`.
2. **`SameSite=Lax` + origine vérifiée** : chaque requête qui change un état doit porter un en-tête `Origin` parmi
   les origines du site ; un `Origin` absent est refusé.

**Anti-abus à l'inscription**
1. Friendly Captcha : service hébergé, payant au-delà d'un seuil, appel extérieur.
2. **Preuve de travail du type ALTCHA**, auto-hébergée, sans service extérieur.
3. **Limites de débit seules** (par client et par adresse) tant que le site reste local.

## Décision
**Code maison, sans dépendance nouvelle**, derrière un port `AuthService` (`ports/auth.py`) que l'API utilise ; le cas
d'usage `application/accounts.py` l'implémente. OAuth GitHub viendra s'y ajouter à la mise en ligne.

1. **Connexion par un lien envoyé par courriel, seulement.** OAuth GitHub attend la mise en ligne (ADR-0031). En
   local, le lien s'affiche dans la console (`PAROLES_MAIL_BACKEND=console`) : le courriel porte un `console_link` que
   seul le moteur « console » écrit, jamais l'adresse ; la production refuse déjà ce moteur.
2. **Le compte naît quand le lien est ouvert** : l'adresse est prouvée par construction, aucun compte non vérifié ne
   réserve un pseudonyme. En attendant, l'inscription vit dans une ligne `login_link` (adresse chiffrée, pseudonyme,
   version des CGU) ; à l'ouverture, l'adresse et le pseudonyme sont effacés de la ligne (la version des CGU reste,
   comme dans `terms_acceptance`).
3. **Le site ne dit jamais si une adresse a un compte.** Inscription et demande de lien répondent toujours `202` et
   le même corps. Tous les refus qui ne dépendent pas de l'adresse (forme, pseudonyme, pseudonyme pris, version des
   CGU) passent avant de la chercher ; chaque demande acceptée laisse une ligne (même sans lien), pour que les limites
   se comportent de même ; au-delà de la limite d'une adresse, la réponse est encore `202` et le même corps, sans
   courriel ; la ligne gardée ne nomme aucune adresse (une empreinte tirée au hasard) : elle compte pour la limite
   du client, seule à répondre `429`, et pas pour celle de l'adresse ; les courriels
   partent après la réponse, et pas un courriel dont le lien a été effacé entre-temps (compte supprimé). Une inscription avec une adresse connue envoie un
   lien de connexion ; une demande de connexion pour une adresse inconnue n'envoie rien.
4. **Un lien va toujours à l'adresse enregistrée**, jamais à celle tapée dans la requête. Les adresses des comptes sont
   en ASCII seulement, et la forme de recherche ne met en minuscules que les lettres A à Z : deux boîtes différentes ne
   se confondent jamais (classe de failles CVE-2019-19844 de Django : `straße.de` et `strasse.de` sont deux domaines).
5. **Le lien** : `secrets.token_urlsafe(32)`, seule son empreinte SHA-256 est gardée ; usage unique (ligne verrouillée),
   valable 15 minutes. Il pointe vers `{PAROLES_PUBLIC_SITE_URL}/connexion/lien#<jeton>` : après `#`, le jeton
   n'atteint ni un serveur ni un `Referer`. La page n'envoie le jeton qu'au **clic** sur un bouton : aucun GET ne
   consomme un lien, et un antivirus de messagerie qui ouvre la page (même en exécutant ses scripts) ne connecte
   personne.
6. **La session** : un jeton opaque dans un cookie `HttpOnly`, `SameSite=Lax`, `Path=/`, 30 jours ; seule son
   empreinte est en base (`user_session`), ce qui permet la déconnexion et la révocation. Derrière https : `Secure` et le
   nom `__Host-paroles_session` ; en http local : `paroles_session`. Le même code pose et efface le cookie (un
   `__Host-` sans `Secure` serait ignoré par le navigateur).
7. **CSRF** : `SameSite=Lax` et l'origine vérifiée (option 2) sur toute requête non sûre de `/v1/auth`, `/v1/account`
   et, depuis S20, `/v1/contributions` (ADR-0033) (dont l'export, qui écrit dans l'audit : c'est un POST). Les origines admises sont `PAROLES_API_CORS_ORIGINS` et
   celle de `PAROLES_PUBLIC_SITE_URL`, écrites comme un navigateur les envoie (minuscules, sans le port par défaut du
   schéma, une adresse IPv6 abrégée entre crochets, un nom accentué en punycode `xn--…` ; `settings.browser_origin`) ;
   une origine CORS écrite autrement, ou une adresse du site sans origine valable (port hors de 1-65535, hôte qu'un
   navigateur réécrirait comme `127.1` ou refuserait comme une zone IPv6) ou avec une requête, un fragment ou des
   identifiants (les liens des courriels sont bâtis sur elle), est refusée au démarrage. La feuille de l'OWASP admet la vérification de l'origine, avec refus d'un
   `Origin` absent pour les routes sensibles.
8. **CORS** : `allow_credentials=True` avec des origines explicites ; `*`, `null` et toute valeur qui n'est pas une
   origine (chemin, barre finale) sont refusés dans tous les environnements. Les méthodes restent GET et POST.
   Les appels du compte envoient le cookie (`credentials: "include"`) ; les autres sont en `credentials:
   "same-origin"` : en développement (autre origine) ils n'envoient rien, en production (même origine) ils envoient
   le cookie comme toute requête du site, mais seules les routes de session le lisent, celles du compte et, depuis
   S20, celles de ses contributions (`api/deps.py::get_session_token`, ADR-0033) : une recherche, un signalement ou un
   retour ne sont jamais liés à un compte. `"omit"`, retenu
   d'abord, retirait aussi l'authentification HTTP de la préproduction protégée par mot de passe (Caddy) : chaque
   appel du navigateur y aurait reçu 401.
9. **Clés** : `PAROLES_AUTH_SECRET` est la clé HMAC de l'empreinte des adresses (exigée en production). La changer
   demande de recalculer les empreintes à partir des adresses déchiffrées : faisable, non construit en S19 ; d'ici
   là, ne pas la changer (chaque compte deviendrait introuvable par son adresse, qui pourrait se réinscrire). L'adresse
   est chiffrée par `PAROLES_PII_KEY`, dont la rotation couvre désormais `app_user`. Sans l'une de ces clés, les routes
   des comptes répondent 503, comme les formulaires.
10. **Anti-abus** : limites en base par client (10 demandes par heure, sur une fenêtre d'un jour au plus : elles se
    comptent sur les liens, gardés un jour après leur expiration) et par adresse (3 par heure, 6 par jour, sans le
    dire : point 3) (option 3). La preuve de travail (option 2) est retenue pour l'ouverture publique ; à construire alors avec un
    séparateur non numérique après l'expiration et une signature sur le sel, pour éviter CVE-2025-68113 (ALTCHA v1).
11. **CGU versionnées** : la version (`2026-12-16`) est écrite dans le code et dans `docs/legal/pages/cgu.md`
    (« Version du 16 décembre 2026 ») ; un test les garde égales. L'inscription envoie la version qu'elle a montrée ;
    une autre est refusée (409). L'acceptation est gardée dans `terms_acceptance`. Une nouvelle acceptation après un
    changement des CGU viendra avec le premier changement.
12. **Suppression = anonymisation** (une mise à jour, jamais un `DELETE` de `app_user`) : le pseudonyme devient
    `deleted-user-<12 caractères hexadécimaux tirés au hasard>`, l'adresse et son empreinte sont effacées (l'adresse peut
    se réinscrire), le profil n'est plus public ; dans la même transaction, les sessions et les liens du compte sont
    supprimés. `kind` et `roles` restent : les modifications d'un modérateur restent signées « la modération »
    (ADR-0027). Contributions, révisions et audit pointent toujours vers la ligne : chaque page publique montre le
    nouveau pseudonyme aussitôt ; depuis S20, la suppression retire les contributions qui attendent encore leurs
    vérifications (ADR-0033, point 8). L'acceptation des CGU reste, rattachée au compte anonymisé, comme preuve de la licence
    acceptée. Un journal `account_deleted` (identifiant seul) permet de rejouer la suppression après la restauration
    d'une sauvegarde ; `paroles admin delete-account` le fait, et sert aux demandes reçues par courriel. Tous les
    chemins prennent les verrous dans le même ordre (verrou consultatif de l'adresse, puis les lignes de ses liens,
    puis la ligne du compte, relue, puis ses contributions en attente (S20) ; `ops rotate-pii-key` prend aussi les liens avant les comptes ; une instruction
    qui verrouille plusieurs liens ou plusieurs sessions, suppression, rotation ou purge (migrations 0031 et 0032),
    les prend dans l'ordre de leurs identifiants) : une suppression
    attend un lien en train de s'ouvrir puis ferme sa session ; un lien demandé pendant une suppression ne lui survit
    pas ; deux suppressions simultanées n'en font qu'une ; une suppression et une rotation de la clé s'attendent
    l'une l'autre sans se bloquer.
13. **Export** : `POST /v1/account/export` rend un fichier JSON (compte, adresse, rôles, acceptations des CGU, dates
    des sessions et des liens, actions du compte dans l'audit), sans les empreintes (de l'adresse, des connexions) ni
    les jetons. Les contributions s'y ajouteront avec S24.
14. **Audit** : `app_user.created`, `app_user.exported`, `app_user.deleted`, avec l'identifiant du compte seulement,
    jamais le pseudonyme d'une personne, son adresse, un jeton ou une empreinte (l'audit ne s'efface pas). Les
    connexions ne sont pas dans l'audit : la table `user_session` les garde jusqu'au lendemain de leur fin, ce qui
    suffit tant que seuls des contributeurs se connectent (celles des administrateurs viendront avec S25).
15. **Durées** (`docs/legal/retention.md`, page de confidentialité) : liens supprimés le lendemain de leur expiration ;
    sessions de 30 jours au plus, supprimées le lendemain de leur fin ; adresse gardée tant que le compte existe.
16. **Cookie** : strictement nécessaire au service demandé (se connecter), il ne demande pas de consentement ; la page
    de confidentialité l'explique. ⚠️ Lignes directrices de la CNIL (délibération 2020-091), à confirmer par le juriste.

## Conséquences
- Positives :
  - aucune dépendance ni service nouveau ; tout tient dans `paroles` et se teste en local, de bout en bout ;
  - pas de mot de passe à garder ; une session se révoque ; aucun compte n'existe sans adresse prouvée ;
  - les pages publiques ne changent pas : elles affichent le pseudonyme, anonymisé dès la suppression.
- Négatives / dettes :
  - la sûreté du code maison repose sur ses tests (lien à usage unique, cookie, origine, énumération) ;
  - sans preuve de travail, seules les limites de débit freinent les inscriptions en masse : à compléter avant
    l'ouverture publique ;
  - un pseudonyme libéré par une suppression peut être repris par quelqu'un d'autre : tranché par ADR-0033 (retiré pour
    toujours, gardé en empreinte HMAC), à construire avec S21, avant la première publication d'une contribution ;
  - qui connaît une adresse peut épuiser ses limites (6 demandes par jour suffisent) et empêcher son propriétaire de
    recevoir un lien tant qu'il continue ; la preuve de travail (point 10) le rendra coûteux à l'ouverture publique,
    et OAuth GitHub offrira un autre chemin ;
  - les limites d'une adresse se comptent sur ses liens : une suppression, qui les efface, les remet à zéro ;
  - en développement, le site et l'API doivent partager l'hôte (`localhost` des deux côtés) pour que le cookie suive ;
  - `add-moderator` n'écrit plus le pseudonyme dans l'audit (`app_user.created` : le type, les rôles et l'origine ;
    l'identifiant du compte le désigne) ; les événements écrits avant gardent le leur (l'audit ne se modifie pas) :
    les pseudonymes de modérateurs ne doivent pas être des noms réels ;
  - ⚠️ un hébergeur de contenus peut devoir garder les données d'identification un an après la fermeture du compte
    (LCEN, décret n° 2021-1362 ; point 22 de la checklist) : si le juriste le confirme, l'effacement immédiat de
    l'adresse devient une conservation séparée, purgée à un an ;
  - ⚠️ durée d'inactivité au-delà de laquelle supprimer un compte : à fixer avec le juriste.
- Suivi :
  - à la mise en ligne : OAuth GitHub, preuve de travail, avis du juriste (cookie, conservation, CGU) ;
  - S21 : retrait des pseudonymes libérés (ADR-0033) ; S24 : profil public, contributions dans l'export, limite des
    retours par compte ; S25 : routes de modération authentifiées et audit des connexions d'administrateur ; S37 : rôle `importer` ;
  - base (relecture du schéma) : le droit `UPDATE` du rôle applicatif sur `app_user` porte sur toute la table
    (antérieur à S19 : `add-moderator` et l'anonymisation en ont besoin), à restreindre par colonnes ; index pour la
    purge des liens (`expires_at`) et des sessions quand leur nombre le demandera.
