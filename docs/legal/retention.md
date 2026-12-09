# Durées de conservation

> **À valider par un juriste.** Ce document reprend les durées *proposées* dans `docs/08-legal-checklist.md`
> (questions 8 et 22). Aucune n'a encore été validée. Tant qu'il porte cette mention, il décrit une intention
> technique, pas un engagement juridique : ne pas le citer dans les pages légales du site.

Ce fichier est la **référence unique** des durées de conservation des données personnelles ou sensibles.
Règle du projet : aucun nouveau champ contenant une donnée personnelle n'est ajouté au schéma sans une ligne ici
(vérifié en relecture par l'agent `schema-reviewer`).

## Durées proposées

| Donnée | Où | Durée proposée | Mécanisme | État |
|---|---|---|---|---|
| Empreinte IP hachée (anti-abus) | `claim_query.client_fingerprint_hash` : HMAC-SHA256 de l'adresse (pour une adresse IPv6, de son préfixe /64) avec une clé de configuration (`PAROLES_FINGERPRINT_SALT`, exigée en production) ; l'adresse elle-même n'est jamais écrite, ni dans la base ni dans les journaux | 30 jours | La purge (section suivante) met l'empreinte à NULL après 30 jours | Purge construite (R15) ; lancement quotidien en production à planifier (S17) |
| Empreinte IP hachée des ouvertures de flux (anti-abus, R07) | `claim_stream_opening.client_fingerprint_hash` : la même empreinte, notée à chaque ouverture du flux d'une recherche qui a encore des passages à classer | 30 jours | La purge supprime les ouvertures de plus de 30 jours ; elles partent aussi avec leur recherche (`ON DELETE CASCADE`, migration 0016) | Purge construite (R15) ; lancement quotidien en production à planifier (S17) |
| Hypothèses saisies | `claim_query` (hypothèse, filtres, passages trouvés, méthode) | 12 mois, puis suppression ; rien n'en est gardé, pas même sous forme agrégée | La purge supprime les recherches de plus de 12 mois, avec leur synthèse et leurs ouvertures de flux ; l'application ne peut ni modifier ni supprimer une recherche elle-même ; aucun lien vers un utilisateur au MVP | Purge construite (R15) ; lancement quotidien en production à planifier (S17) |
| Contributions importées et leurs vérifications | `contribution.payload` (l'entrée `paroles.statement/1` telle que reçue : propos publics d'une personnalité, source, provenance de l'adaptateur), `verification_check` | Tant que la prise de parole existe (traçabilité, ADR-0011) ; aucune donnée personnelle de contributeur au MVP (contributeur = compte robot) | Conservées avec la prise de parole ; les contributions refusées ou restées en attente : durée à fixer avec la modération (V2) ⚠️ | En place (S03) ; purge des refusées à construire (V2) |
| Historique des versions | `revision.data` (instantané complet de chaque version d'une personne, d'une source ou d'une prise de parole) | Tant que l'entité existe ; jamais modifié ni supprimé par l'application | Droits du rôle `paroles_app` (pas de `UPDATE`/`DELETE`) | En place |
| Synthèses générées pour une recherche | `claim_summary` (texte généré qui porte sur une personne et répond à l'hypothèse d'un tiers) | Comme la recherche : 12 mois | Supprimée avec sa `claim_query` (`ON DELETE CASCADE`, migration 0015), donc par la purge des recherches ; jamais agrégée | Purge construite (R15) ; lancement quotidien en production à planifier (S17) |
| Retours sur un classement | `stance_feedback` : étiquette proposée, commentaire libre (`comment`, peut contenir des données personnelles), compte de l'auteur (`user_id`, vide tant qu'il n'y a pas de comptes) | 12 mois ⚠️ ; plus tôt si le classement disparaît | La purge supprime les retours de plus de 12 mois (migration 0020). Supprimé aussi avec son classement (`ON DELETE CASCADE`, migration 0019) : un nouveau découpage de la prise de parole supprime les classements de ses passages, et leurs retours avec eux. L'application peut lire et ajouter un retour, jamais le modifier ni le supprimer. Écrit depuis S12 par `POST /v1/stance-feedback` : aucune donnée du client n'est stockée (ni adresse, ni empreinte) ; le commentaire fait 500 caractères au plus, n'est jamais renvoyé ni journalisé ; 50 retours au plus par classement (ADR-0023) ; jamais public | Purge construite (S12) ; lancement quotidien en production à planifier (S17) |
| Journaux applicatifs | sortie des conteneurs | 90 jours | Aucune adresse IP, aucune hypothèse, aucune ligne de la base : journal d'accès d'uvicorn coupé, paramètres SQL masqués, détail des erreurs SQL retiré, erreurs d'uvicorn passées par structlog (R14) ; rotation Docker / Loki | Contenu en place (R14 : `test_a_failing_insert_does_not_log_the_hypothesis`, `test_a_refused_row_is_not_quoted_in_the_logs`, `test_the_server_commands_disable_the_access_log`) ; rotation à construire (S16-S17) |
| Signalements et décisions de modération | `report`, `moderation_action` | 3 ans après clôture (prescription, preuve) ⚠️ | Archivage puis purge | À construire (S15) |
| Comptes supprimés | `app_user` | Anonymisation immédiate ; contributions conservées sous pseudonyme | Procédure `delete_account` | À construire (V2, S19) |
| Adresse e-mail des contributeurs | `app_user.email_encrypted`, `app_user.email_hash` | Durée de vie du compte ⚠️ | Chiffrée au repos ; effacée à la suppression du compte | À construire (V2, S19) |
| Identité de l'auteur d'un signalement | `report.reporter_name`, `report.reporter_email_encrypted` | Comme le signalement ⚠️ | E-mail chiffré au repos ; purgés avec le signalement | À construire (S15) |
| Texte libre d'un signalement | `report.explanation` (peut contenir des données personnelles) | Comme le signalement ⚠️ | Purgé avec le signalement ; jamais public | À construire (S15) |
| Instantanés internes de sources | stockage privé (V2) | À fixer avec le juriste | Purge planifiée | À construire (V2, S21) |
| Audio téléchargé pour transcription | fichier temporaire | Supprimé immédiatement après la transcription | CLI + test | À construire (S05, après le MVP) |

⚠️ : durée particulièrement incertaine, à trancher en priorité avec le juriste.

Les lignes sur l'e-mail des contributeurs, l'identité de l'auteur d'un signalement, le texte libre d'un
signalement et les retours sur un classement ne figurent pas dans le tableau de `docs/08-legal-checklist.md` :
elles couvrent des champs déjà présents dans le schéma, avec une durée déduite d'une ligne voisine.

## La purge (R15)

`paroles ops purge` appelle la fonction `purge_expired_client_data()` (migrations 0018 et 0020) et affiche ce qu'elle a fait ;
`--dry-run` compte sans rien changer (`docs/ops/dev.md`). La fonction appartient au propriétaire de la base
(`SECURITY DEFINER`) : le rôle de l'application peut seulement l'exécuter. En une transaction, elle :
- met à NULL l'empreinte des recherches de plus de 30 jours ;
- supprime les ouvertures de flux de plus de 30 jours ;
- supprime les recherches de plus de 12 mois, avec leur synthèse et leurs ouvertures de flux ;
- supprime les retours sur un classement de plus de 12 mois (S12).

Relancée, elle ne refait rien. Tests : `tests/integration/test_retention_purge.py`
(`test_fingerprints_older_than_30_days_are_erased`, `test_searches_older_than_12_months_are_deleted_with_their_summary`,
`test_a_recent_search_is_kept`, `test_the_app_role_purges_without_deleting_searches_itself`,
`test_a_dry_run_purge_counts_and_changes_nothing`, `test_only_the_application_role_may_run_the_purge`,
`test_feedback_older_than_12_months_is_deleted`, `test_the_app_role_cannot_change_or_delete_feedback`).
En production, elle doit tourner chaque jour : la planification est à mettre en place au déploiement (S17).

## Ce qui n'a pas de durée limitée (et pourquoi)

| Donnée | Raison | Question ouverte |
|---|---|---|
| Prises de parole publiques, sources, affiliations des personnalités | Objet même du service : propos publics de personnalités publiques (question 5 de la liste : base légale) | Droit d'opposition et d'effacement des personnalités (question 7) |
| Historique des versions (`revision`) | Traçabilité : en ajout seul, jamais réécrit par l'application | Retrait pour raison légale : caviardage par une opération d'administration distincte (`docs/03-architecture.md` §3.6) |
| Journal d'audit (`audit_event`) | Preuve des actions sensibles | Durée maximale à fixer avec le juriste |
| Pseudonyme public d'un contributeur (`app_user.handle`) | Attribution des contributions publiées | Voir « Comptes supprimés » |

## Données du registre des personnalités

Le registre (`data/registry/persons.yaml`) et les données importées de Wikidata (noms, alias, nationalité, partis,
fonctions, identifiant de député) concernent des personnalités publiques et proviennent d'une source publique sous
licence CC0. Elles sont mises à jour à chaque synchronisation ; l'historique des changements est conservé dans
`revision`. Les alias de Wikidata (`person.search_aliases`) ne sont pas filtrés : ils servent uniquement à la recherche.

## À faire avant la mise en ligne (S15)

- Faire valider chaque ligne du premier tableau, en priorité celles marquées ⚠️.
- Remplacer « À construire » par le nom de la tâche et du test qui prouvent la purge.
- Reporter les durées validées dans la page `/confidentialite`.
