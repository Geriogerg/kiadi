# Durées de conservation

> **À valider par un juriste.** Ce document reprend les durées *proposées* dans `docs/08-legal-checklist.md`
> (questions 8 et 22). Aucune n'a encore été validée. Tant qu'il porte cette mention, il décrit une intention
> technique, pas un engagement juridique. Seule la page `/confidentialite` (`docs/legal/pages/confidentialite.md`)
> en reprend les durées, présentées comme proposées et en cours de validation ; aucune autre page du site ne les
> répète (décision du mainteneur, 2026-12-10). Toute durée changée ici se change aussi là.

Ce fichier est la **référence unique** des durées de conservation des données personnelles ou sensibles.
Règle du projet : aucun nouveau champ contenant une donnée personnelle n'est ajouté au schéma sans une ligne ici
(vérifié en relecture par l'agent `schema-reviewer`).

## Durées proposées

| Donnée | Où | Durée proposée | Mécanisme | État |
|---|---|---|---|---|
| Empreinte IP hachée (anti-abus) | `claim_query.client_fingerprint_hash` : HMAC-SHA256 de l'adresse (pour une adresse IPv6, de son préfixe /64) avec une clé de configuration (`PAROLES_FINGERPRINT_SALT`, exigée en production) ; l'adresse elle-même n'est jamais écrite, ni dans la base ni dans les journaux | 30 jours | La purge (section suivante) met l'empreinte à NULL après 30 jours | Purge construite (R15) ; lancée chaque jour en production (minuteur `paroles-daily`, S17) |
| Empreinte IP hachée des ouvertures de flux (anti-abus, R07) | `claim_stream_opening.client_fingerprint_hash` : la même empreinte, notée à chaque ouverture du flux d'une recherche qui a encore des passages à classer | 30 jours | La purge supprime les ouvertures de plus de 30 jours ; elles partent aussi avec leur recherche (`ON DELETE CASCADE`, migration 0016) | Purge construite (R15) ; lancée chaque jour en production (minuteur `paroles-daily`, S17) |
| Hypothèses saisies | `claim_query` (hypothèse, filtres, passages trouvés, méthode) | 12 mois, puis suppression ; rien n'en est gardé, pas même sous forme agrégée | La purge supprime les recherches de plus de 12 mois, avec leur synthèse et leurs ouvertures de flux ; l'application ne peut ni modifier ni supprimer une recherche elle-même ; aucun lien vers un utilisateur au MVP | Purge construite (R15) ; lancée chaque jour en production (minuteur `paroles-daily`, S17) |
| Contributions importées et leurs vérifications | `contribution.payload` (l'entrée `paroles.statement/1` telle que reçue : propos publics d'une personnalité, source, provenance de l'adaptateur), `verification_check` | Tant que la prise de parole existe (traçabilité, ADR-0011) ; aucune donnée personnelle de contributeur au MVP (contributeur = compte robot) | Conservées avec la prise de parole ; les contributions refusées ou restées en attente : durée à fixer avec la modération (V2) ⚠️ | En place (S03) ; purge des refusées à construire (V2) |
| Contributions d'un compte (S20) | `contribution.payload` : l'entrée `paroles.statement/1` proposée (mots publics d'une personnalité, adresse de la source, QID de la personne, heure de l'envoi ; rien sur le contributeur) ; `contribution.contributor_id` (le compte, donc son pseudonyme) ; statut, heure et motif de la décision | Tant que la prise de parole publiée existe (traçabilité, ADR-0011) ; une contribution retirée, refusée ou restée en attente : durée à fixer avec le juriste ⚠️ | Jamais modifiée après l'envoi : le rôle `paroles_app` ne peut changer que son statut et sa décision (migration 0033) ; à la suppression du compte, celles qui attendent encore sont retirées et toutes restent liées au compte anonymisé (ADR-0032, ADR-0033) ; jamais publique avant d'avoir été vérifiée et publiée (S21) | En place (S20) ; purge des retirées et des refusées à construire ⚠️ |
| Historique des versions | `revision.data` (instantané complet de chaque version d'une personne, d'une source ou d'une prise de parole) | Tant que l'entité existe ; jamais modifié ni supprimé par l'application | Droits du rôle `paroles_app` (pas de `UPDATE`/`DELETE`) | En place |
| Synthèses générées pour une recherche | `claim_summary` (texte généré qui porte sur une personne et répond à l'hypothèse d'un tiers) | Comme la recherche : 12 mois | Supprimée avec sa `claim_query` (`ON DELETE CASCADE`, migration 0015), donc par la purge des recherches ; jamais agrégée | Purge construite (R15) ; lancée chaque jour en production (minuteur `paroles-daily`, S17) |
| Retours sur un classement | `stance_feedback` : étiquette proposée, commentaire libre (`comment`, peut contenir des données personnelles), compte de l'auteur (`user_id`, vide tant qu'il n'y a pas de comptes) | 12 mois ⚠️ ; plus tôt si le classement disparaît | La purge supprime les retours de plus de 12 mois (migration 0020). Supprimé aussi avec son classement (`ON DELETE CASCADE`, migration 0019) : un nouveau découpage de la prise de parole supprime les classements de ses passages, et leurs retours avec eux. L'application peut lire et ajouter un retour, jamais le modifier ni le supprimer. Écrit depuis S12 par `POST /v1/stance-feedback` : aucune donnée du client n'est stockée (ni adresse, ni empreinte) ; le commentaire fait 500 caractères au plus, n'est jamais renvoyé ni journalisé ; 50 retours au plus par classement (ADR-0023) ; jamais public | Purge construite (S12) ; lancée chaque jour en production (minuteur `paroles-daily`, S17) |
| Journaux applicatifs | sortie des conteneurs | 90 jours | Aucune adresse IP, aucune hypothèse, aucune ligne de la base : journal d'accès d'uvicorn coupé, paramètres SQL masqués, détail des erreurs SQL retiré, erreurs d'uvicorn passées par structlog (R14) ; en production, journald sur le serveur : un fichier par jour, effacé à 89 jours (`deploy/journald.conf`), donc plus aucune entrée après 90 jours. Les décisions de modération y laissent une ligne (`moderation_decided` : action et identifiants, aucun texte), relue après une restauration | Contenu en place (R14 : `test_a_failing_insert_does_not_log_the_hypothesis`, `test_a_refused_row_is_not_quoted_in_the_logs`, `test_the_server_commands_disable_the_access_log`) ; rotation en place (S17 : `test_the_logs_are_kept_90_days_at_most`) |
| Signalements | `report` (catégorie, cible, statut, dates) | 3 ans après la décision qui le clôt (prescription, preuve) ⚠️ ; un signalement encore ouvert n'est jamais purgé | La purge supprime les signalements clos (`actioned`, `rejected`) dont `decided_at` a plus de 3 ans (migration 0026) ; l'application ne peut pas en supprimer un elle-même | Purge construite (S15) ; lancée chaque jour en production (minuteur `paroles-daily`, S17) |
| Décisions de modération | `moderation_action` (action, faits, fondement, modérateur) : les faits et le fondement sont écrits par le modérateur et peuvent citer le signalement | Sans limite pour l'instant ⚠️ (exposé des motifs, DSA art. 17) | Conservées quand leur signalement est purgé (`report_id` vidé, `ON DELETE SET NULL`) ; l'application ajoute une décision et n'en réécrit aucune ; jamais publiques | En place (S15) ; durée à fixer avec le juriste |
| Empreinte IP hachée des deux formulaires (anti-abus) | `report.client_fingerprint_hash`, `right_of_reply.client_fingerprint_hash` : la même empreinte à clé que pour une recherche | 30 jours | La purge met l'empreinte à NULL après 30 jours (migration 0026) | Purge construite (S15) ; lancée chaque jour en production (minuteur `paroles-daily`, S17) |
| Comptes supprimés | `app_user` (pseudonyme, adresse, empreinte de l'adresse, rôles) | Anonymisation immédiate ; contributions conservées sous pseudonyme anonyme | Suppression depuis `/compte` (`POST /v1/account/deletion`, le pseudonyme tapé de nouveau) ou par `paroles admin delete-account` : pseudonyme remplacé par `deleted-user-<12 hex>`, adresse et empreinte mises à NULL, `deleted_at` posé, liens et sessions du compte supprimés dans la même transaction ; audit `app_user.deleted` et ligne de journal `account_deleted` (identifiant du compte seulement), relue après une restauration (`docs/ops/restore.md`). ⚠️ Un hébergeur de contenus peut devoir garder les données d'identification un an après la fermeture du compte (LCEN, décret n° 2021-1362 ; point 22 de `docs/08-legal-checklist.md`) : si le juriste le confirme, l'effacement immédiat devient une conservation séparée, purgée à un an (ADR-0032) | En place (S19 : `test_api_accounts.py`) |
| Adresse e-mail d'un compte | `app_user.email_encrypted` (Fernet, `PAROLES_PII_KEY`), `app_user.email_hash` (HMAC de l'adresse en minuscules, `PAROLES_AUTH_SECRET`) | Durée de vie du compte ⚠️ ; aucune durée d'inactivité n'est fixée pour l'instant ⚠️ | Chiffrée au repos ; déchiffrée seulement pour envoyer un lien demandé et pour l'afficher à son titulaire (`/compte`, export) ; jamais journalisée ; effacée à la suppression du compte ; réécrite par `paroles ops rotate-pii-key` | En place (S19) |
| Liens de connexion | `login_link` : empreinte de l'adresse, empreinte IP du client (limites), SHA-256 du jeton (jamais le jeton) ; pour une inscription en attente, l'adresse chiffrée, le pseudonyme choisi et la version des CGU ; pour une demande écartée parce que l'adresse a atteint sa limite, seulement la date et l'empreinte IP du client, sous une valeur tirée au hasard qui ne désigne aucune adresse ni aucun compte (elle sert à la limite du client) | Valable 15 minutes ; supprimé le lendemain de son expiration | La purge supprime les liens expirés depuis la veille (migrations 0030 et 0031) ; l'adresse et le pseudonyme d'une inscription sont effacés de la ligne quand le lien s'ouvre ; supprimés aussi avec le compte (sauf une demande écartée, qui n'est liée à aucun compte) | Purge construite (S19) ; lancée chaque jour en production (minuteur `paroles-daily`, S17) |
| Sessions | `user_session` : SHA-256 du jeton du cookie, dates d'ouverture, d'expiration et de déconnexion | 30 jours au plus ; supprimée le lendemain de sa fin (`COALESCE(revoked_at, expires_at)`) | La purge (migrations 0030 et 0032) ; supprimées aussi avec le compte | Purge construite (S19) ; lancée chaque jour en production (minuteur `paroles-daily`, S17) |
| Pseudonymes retirés (S21) | `retired_handle` : empreinte HMAC-SHA256 du pseudonyme d'un compte supprimé, sous une clé tirée de `PAROLES_AUTH_SECRET` ; jamais le pseudonyme | Sans limite : un pseudonyme retiré n'est jamais redonné (personne ne peut se faire passer pour le contributeur d'origine) | Écrite dans la transaction de la suppression (API et `paroles admin delete-account`) ; l'inscription, l'ouverture d'un lien d'inscription et `paroles admin add-moderator` refusent un pseudonyme retiré comme un pseudonyme pris ; le rôle de l'application peut lire et insérer, jamais modifier ni supprimer (migration 0034, ADR-0034 point 10). Un changement de `PAROLES_AUTH_SECRET` doit garder l'ancienne clé pour ce contrôle | En place (S21 : `test_api_accounts.py`) |
| Acceptations des CGU | `terms_acceptance` : compte, version, date | Tant que le compte existe, puis gardées avec le compte anonymisé (preuve de l'acceptation) ⚠️ durée à fixer avec le juriste | Ajout seul (le rôle de l'application peut lire et insérer) | En place (S19) |
| Identité de l'auteur d'un signalement | `report.reporter_name` (en clair), `report.reporter_email_encrypted` (Fernet, clé `PAROLES_PII_KEY`) ; exigés pour les six catégories de contenu illicite, facultatifs sinon | Comme le signalement ⚠️ | Supprimés avec le signalement ; lus seulement par `paroles moderation show`, qui l'écrit dans l'audit (`report.identity_read`) ; jamais journalisés, jamais publics | En place (S15) |
| Texte libre d'un signalement | `report.explanation` (peut contenir des données personnelles) | Comme le signalement ⚠️ | Supprimé avec le signalement ; jamais public, jamais journalisé, jamais renvoyé dans une erreur | En place (S15) |
| Demandes de droit de réponse | `right_of_reply` : `requester_name` (en clair), `requester_email_encrypted` (Fernet), `text`, `identity_check` (moyen de vérification noté par le modérateur), `refusal_reason`, `decided_at` (publication ou refus, migration 0027) | 3 ans après la décision qui la clôt ⚠️ (décision du mainteneur, 2026-12-10, comme un signalement) ; une demande ouverte n'est jamais purgée. Une réponse publiée est un contenu public, gardé avec la prise de parole | La purge supprime les demandes refusées dont `decided_at` a plus de 3 ans, et efface le nom, l'adresse et la vérification de l'auteur des réponses publiées depuis plus de 3 ans (migration 0028 ; seule une réponse publiée peut perdre son nom) ; l'application ne peut pas supprimer une demande ; identité lue seulement par `paroles moderation reply show` (`reply.identity_read`), qui dit quand elle a été effacée | Purge construite (S15) ; lancée chaque jour en production (minuteur `paroles-daily`, S17) |
| Instantanés internes de sources | stockage privé (V2) | À fixer avec le juriste | Purge planifiée | À construire (V2, S21) |
| Audio téléchargé pour transcription | fichier temporaire | Supprimé immédiatement après la transcription | CLI + test | À construire (S05, après le MVP) |
| Sauvegardes de la base | Un fichier par jour, chiffré par `age` sur le serveur (la clé privée n'y est pas), envoyé vers un stockage objet ⚠️ (fournisseur dans l'UE à choisir, S17b). Il contient tout ce que contient la base, y compris les données des lignes ci-dessus | 21 jours au plus : la plus récente des 7 derniers jours et de chacune des 4 dernières semaines (`docs/ops/restore.md`). Une donnée purgée ou effacée dans la base reste dans les sauvegardes jusqu'à leur suppression | `backup.sh` supprime les sauvegardes sorties de la rotation après chaque nouvelle sauvegarde ; après un changement de la clé des adresses, l'ancienne clé est gardée hors du serveur 21 jours, puis détruite (`docs/ops/dev.md`) | En place (S17 : `test_backup_scripts.py`, `test_backup_restore.py`) |

⚠️ : durée particulièrement incertaine, à trancher en priorité avec le juriste.

Les lignes sur l'e-mail des contributeurs, l'identité de l'auteur d'un signalement, le texte libre d'un
signalement et les retours sur un classement ne figurent pas dans le tableau de `docs/08-legal-checklist.md` :
elles couvrent des champs déjà présents dans le schéma, avec une durée déduite d'une ligne voisine.

## La purge (R15)

`paroles ops purge` appelle la fonction `purge_expired_client_data()` (migrations 0018, 0020, 0026, 0028, 0030 à 0032) et affiche ce qu'elle a fait ;
`--dry-run` compte sans rien changer (`docs/ops/dev.md`). La fonction appartient au propriétaire de la base
(`SECURITY DEFINER`) : le rôle de l'application peut seulement l'exécuter. En une transaction, elle :
- met à NULL l'empreinte des recherches de plus de 30 jours ;
- supprime les ouvertures de flux de plus de 30 jours ;
- supprime les recherches de plus de 12 mois, avec leur synthèse et leurs ouvertures de flux ;
- supprime les retours sur un classement de plus de 12 mois (S12) ;
- met à NULL l'empreinte des signalements et des demandes de droit de réponse de plus de 30 jours (S15) ;
- supprime les signalements clos dont la décision a plus de 3 ans ; leurs décisions de modération restent (S15) ;
- supprime les demandes de droit de réponse refusées depuis plus de 3 ans, et efface l'auteur (nom, adresse,
  vérification) des réponses publiées depuis plus de 3 ans, qui restent affichées (S15).
- supprime les liens de connexion expirés depuis la veille, et les sessions finies depuis la veille, par
  expiration ou par déconnexion (S19, migration 0030).

Relancée, elle ne refait rien. Tests : `tests/integration/test_retention_purge.py`
(`test_fingerprints_older_than_30_days_are_erased`, `test_searches_older_than_12_months_are_deleted_with_their_summary`,
`test_a_recent_search_is_kept`, `test_the_app_role_purges_without_deleting_searches_or_reports_itself`,
`test_a_dry_run_purge_counts_and_changes_nothing`, `test_only_the_application_role_may_run_the_purge`,
`test_feedback_older_than_12_months_is_deleted`, `test_the_app_role_cannot_change_or_delete_feedback`,
`test_report_and_reply_fingerprints_older_than_30_days_are_erased`,
`test_reports_closed_for_more_than_3_years_are_deleted_and_their_decisions_kept`,
`test_an_open_report_is_never_purged`, `test_reply_requests_closed_for_more_than_3_years_lose_who_asked`,
`test_the_purge_logs_every_count_it_prints`, `test_spent_links_and_ended_sessions_are_deleted_the_next_day`).
En production, elle tourne chaque jour à 03 h 30 UTC (`deploy/daily.sh`, minuteur systemd `paroles-daily`) ;
un échec écrit au mainteneur (`paroles ops job-failed`, `docs/ops/deploy.md`).

## Ce qui n'a pas de durée limitée (et pourquoi)

| Donnée | Raison | Question ouverte |
|---|---|---|
| Prises de parole publiques, sources, affiliations des personnalités | Objet même du service : propos publics de personnalités publiques (question 5 de la liste : base légale) | Droit d'opposition et d'effacement des personnalités (question 7) |
| Historique des versions (`revision`) | Traçabilité : en ajout seul, jamais réécrit par l'application | Retrait pour raison légale : depuis S15 c'est une visibilité (`removed_legal`), qui sort le texte de toute page publique ; le caviardage des instantanés par une opération d'administration distincte n'est pas construit (`docs/03-architecture.md` §3.4.9, ADR-0027) |
| Journal d'audit (`audit_event`) | Preuve des actions sensibles. Depuis S15, l'événement `report.rejected` garde les faits et le fondement écrits par le modérateur, y compris après la purge du signalement ; aucun autre événement ne contient de texte libre, ni le nom ou l'adresse de l'auteur d'une demande. Depuis S19, la création, l'export et la suppression d'un compte (`app_user.created`, `app_user.exported`, `app_user.deleted`) y restent après la suppression, liés à l'identifiant du compte anonymisé, sans adresse ni pseudonyme | Durée maximale à fixer avec le juriste |
| Pseudonyme public d'un contributeur (`app_user.handle`) | Attribution des contributions publiées | Voir « Comptes supprimés » |

## Données du registre des personnalités

Le registre (`data/registry/persons.yaml`) et les données importées de Wikidata (noms, alias, nationalité, partis,
fonctions, identifiant de député) concernent des personnalités publiques et proviennent d'une source publique sous
licence CC0. Elles sont mises à jour à chaque synchronisation ; l'historique des changements est conservé dans
`revision`. Les alias de Wikidata (`person.search_aliases`) ne sont pas filtrés : ils servent uniquement à la recherche.

## À faire avant la mise en ligne

- Faire valider chaque ligne du premier tableau, en priorité celles marquées ⚠️.
- Reporter les durées validées dans la page `/confidentialite` (`docs/legal/pages/confidentialite.md`, qui dit
  aujourd'hui qu'elles sont en cours de validation) et accorder `docs/methodology.md` (section « Vos données »,
  qui cite déjà douze mois et trente jours).
- Les lignes encore marquées « À construire » relèvent de la V2 (comptes, instantanés) ou de l'audio.
