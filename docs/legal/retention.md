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
| Empreinte IP hachée (anti-abus) | `claim_query.client_fingerprint_hash` : HMAC-SHA256 de l'adresse avec une clé de configuration (`PAROLES_FINGERPRINT_SALT`) ; l'adresse elle-même n'est jamais écrite | 30 jours | Tâche `purge_fingerprints` quotidienne (met l'empreinte à NULL ; droit `UPDATE` sur cette seule colonne à accorder) | Écrite depuis S11 ; purge à construire (S16) |
| Empreinte IP hachée des ouvertures de flux (anti-abus, R07) | `claim_stream_opening.client_fingerprint_hash` : la même empreinte, notée à chaque ouverture du flux d'une recherche qui a encore des passages à classer | 30 jours | La purge des empreintes doit supprimer ces lignes au-delà de 30 jours (droit `DELETE` sur cette table à accorder, ou purge par le propriétaire) ; elles partent aussi avec leur recherche (`ON DELETE CASCADE`, migration 0016) | Écrite depuis R07 ; purge à construire (R15) |
| Hypothèses saisies | `claim_query` (hypothèse, filtres, passages trouvés, méthode) | 12 mois, puis agrégation anonyme | Tâche mensuelle ; aucun lien vers un utilisateur au MVP | Écrites depuis S11 ; purge à construire (S16) |
| Contributions importées et leurs vérifications | `contribution.payload` (l'entrée `paroles.statement/1` telle que reçue : propos publics d'une personnalité, source, provenance de l'adaptateur), `verification_check` | Tant que la prise de parole existe (traçabilité, ADR-0011) ; aucune donnée personnelle de contributeur au MVP (contributeur = compte robot) | Conservées avec la prise de parole ; les contributions refusées ou restées en attente : durée à fixer avec la modération (V2) ⚠️ | En place (S03) ; purge des refusées à construire (V2) |
| Historique des versions | `revision.data` (instantané complet de chaque version d'une personne, d'une source ou d'une prise de parole) | Tant que l'entité existe ; jamais modifié ni supprimé par l'application | Droits du rôle `paroles_app` (pas de `UPDATE`/`DELETE`) | En place |
| Synthèses générées pour une recherche | `claim_summary` (texte généré qui porte sur une personne et répond à l'hypothèse d'un tiers) | Comme la recherche : 12 mois | Supprimée avec sa `claim_query` (`ON DELETE CASCADE`, migration 0015) ; jamais agrégée | En place (S11) ; la purge des recherches est à construire (S16) |
| Journaux applicatifs | sortie des conteneurs | 90 jours | Rotation Docker / Loki | À construire (S16-S17) |
| Signalements et décisions de modération | `report`, `moderation_action` | 3 ans après clôture (prescription, preuve) ⚠️ | Archivage puis purge | À construire (S15) |
| Comptes supprimés | `app_user` | Anonymisation immédiate ; contributions conservées sous pseudonyme | Procédure `delete_account` | À construire (V2, S19) |
| Adresse e-mail des contributeurs | `app_user.email_encrypted`, `app_user.email_hash` | Durée de vie du compte ⚠️ | Chiffrée au repos ; effacée à la suppression du compte | À construire (V2, S19) |
| Identité de l'auteur d'un signalement | `report.reporter_name`, `report.reporter_email_encrypted` | Comme le signalement ⚠️ | E-mail chiffré au repos ; purgés avec le signalement | À construire (S15) |
| Texte libre d'un signalement | `report.explanation` (peut contenir des données personnelles) | Comme le signalement ⚠️ | Purgé avec le signalement ; jamais public | À construire (S15) |
| Instantanés internes de sources | stockage privé (V2) | À fixer avec le juriste | Purge planifiée | À construire (V2, S21) |
| Audio téléchargé pour transcription | fichier temporaire | Supprimé immédiatement après la transcription | CLI + test | À construire (S05, après le MVP) |

⚠️ : durée particulièrement incertaine, à trancher en priorité avec le juriste.

Les lignes sur l'e-mail des contributeurs, l'identité de l'auteur d'un signalement et le texte libre d'un
signalement ne figurent pas dans le tableau de `docs/08-legal-checklist.md` : elles couvrent des champs déjà
présents dans le schéma, avec une durée déduite de la ligne voisine.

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
