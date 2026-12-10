# 0027. Signalements, modération et droit de réponse : file en ligne de commande, identité chiffrée, retrait légal par la visibilité (S15)

- Statut : proposed
- Date : 2026-12-10
- Décideur(s) : mainteneur (étape S15 de la feuille de route ; plan approuvé le 2026-12-09)
- Précise : [ADR-0009](0009-deux-couches-de-donnees.md) (visibilité et recherche par défaut), [ADR-0018](0018-recherche-par-affirmation-api-en-flux-methode-limitation-conclusion-synthese.md) (empreinte du client et limitation de débit), [ADR-0024](0024-pages-de-tracabilite-historique-public-et-methodologie.md) (historique public, documents rendus à la construction)

## Contexte

Avant toute mise en ligne, le site doit recevoir un signalement (DSA art. 16), motiver une décision de modération
(art. 17), recevoir une demande de droit de réponse (LCEN art. 6-IV) et afficher ses pages légales
(`docs/08-legal-checklist.md`, points 2, 4, 7, 9 et 10). Les tables `report`, `moderation_action` et `right_of_reply`
existaient depuis la migration `0001`, vides : aucun code ne les écrivait.

Contraintes :

- une seule personne exploite le service ; il n'y a ni comptes ni connexion avant S19 ;
- ces demandes apportent les **premières données personnelles de tiers** du projet (nom, adresse e-mail, texte libre) ;
- l'application ne peut pas réécrire l'historique (`revision` en ajout seul, §3.4.9 de l'architecture) ;
- les textes légaux et les durées de conservation ne sont pas validés par un juriste ;
- critères d'acceptation de S15 : un signalement crée `report`, un accusé de réception et une entrée d'audit ; une
  action de modération exige un motif ; le contenu masqué quitte la recherche immédiatement.

## Options envisagées

### File de modération

1. **Routes HTTP `/admin` et interface web** — c'est la cible à terme ; mais sans comptes il faudrait inventer une
   authentification provisoire, qui exposerait sur le réseau la lecture de données personnelles et le masquage.
2. **Ligne de commande `paroles moderation …`** (retenue) — aucune surface réseau, même rôle SQL que l'application,
   chaque commande nomme son modérateur (`--as`). Inconvénients : il faut un accès au serveur, et l'alerte J+2 du droit
   de réponse n'est visible que si on lit la file.

### Identité de l'auteur d'une demande

1. **Tout en clair** — simple ; une sauvegarde ou une lecture SQL donne toutes les adresses.
2. **Adresse chiffrée par `pgcrypto`** — pas de dépendance Python ; mais la clé passe dans les requêtes SQL, donc
   potentiellement dans les journaux du serveur.
3. **Adresse chiffrée par l'application, Fernet (`cryptography`)** (retenue) — la clé (`PAROLES_PII_KEY`) ne quitte pas
   le processus, le chiffrement est authentifié, le format porte une date. Inconvénient : une nouvelle dépendance.
   Le nom reste en clair : il sert à lire la file et vaut moins qu'une adresse ; ⚠️ à revoir avec le juriste.

### Retrait pour raison légale

1. **Effacer le texte des instantanés** (`revision.data`) par une opération du propriétaire — c'est ce que décrivait
   l'architecture ; elle demande une opération d'administration distincte, auditée, hors du rôle applicatif.
2. **Une visibilité, `removed_legal`** (retenue pour S15) — la prise de parole quitte toute page, toute recherche et
   tout historique public par le même filtre que le masquage ; rien n'est détruit, donc rien d'irréversible n'est fait
   avant l'avis du juriste. Inconvénient : le texte reste en base et dans les sauvegardes.

### Envoi des accusés de réception

1. **Dans la transaction de la demande** — un serveur de messagerie en panne ferait perdre le signalement.
2. **File de tâches** (Procrastinate) — la bonne réponse à terme ; elle n'est pas installée (ADR-0006).
3. **Après la validation, dans la requête, avec une commande de rattrapage** (retenue) — la demande est toujours
   enregistrée ; la réponse dit si l'accusé est parti (`acknowledged`) ; `paroles moderation acknowledge-pending`
   renvoie ceux des signalements qui n'en ont pas.

## Décision

1. **Réception.** `POST /v1/reports` et `POST /v1/replies` enregistrent la demande et son événement d'audit dans une
   transaction, puis envoient l'accusé de réception. Le nom et l'adresse sont exigés pour les six catégories de
   contenu illicite (`defamation`, `privacy`, `private_person`, `copyright`, `fake_or_deepfake`, `other_illegal`) et
   facultatifs pour les quatre autres ; la déclaration de bonne foi est toujours exigée, par l'API et par la base.
   Cinq demandes par heure et par client pour chaque formulaire, comptées sur l'empreinte à clé de l'adresse.
2. **Données personnelles.** L'adresse est chiffrée au repos (Fernet). Le nom, l'adresse, l'explication et le texte
   d'une réponse non publiée ne sont jamais journalisés, jamais renvoyés dans une erreur, jamais écrits dans
   `audit_event.details` ; seules les commandes `show` les affichent, et l'audit note cette lecture. Sans clé, les deux
   routes répondent 503 ; la production refuse de démarrer sans la clé, sans serveur de messagerie ou sans l'adresse
   du site en `https`. Un message de configuration refusée ne contient jamais une valeur lue.
3. **Modération en ligne de commande**, sans route `/admin`. Un modérateur est un compte `app_user` de rôle
   `moderator`, créé par `paroles admin add-moderator`. Dans l'historique public, ce qu'il change est signé « la
   modération » (`kind: moderation`, sans pseudonyme), même après la suppression du compte : le public sait qu'une
   décision a été prise et pourquoi, pas par qui ; `audit_event` garde le compte (décision du mainteneur, 2026-12-10).
4. **Trois actions** : `hide`, `restore`, `remove_legal`. Chacune exige les faits et le fondement : le domaine, la
   commande et la base (contraintes `CHECK`) le refusent sinon. `relabel` et `correct_attribution` restent dans
   l'énumération et sont refusées (S25). Aucune décision n'est automatisée.
5. **Une décision est une transaction** : visibilité de la prise de parole changée par son dépôt (donc une révision,
   au motif public fixe), ligne `moderation_action`, clôture du signalement nommé, événement d'audit. Les passages
   suivent par la clé étrangère composite : `is_searchable` devient faux dans la même transaction.
6. **Retrait légal = visibilité `removed_legal`**, sans effacement. `restore` ne le lève pas. Un import ne rend jamais
   publique une prise de parole masquée, ne touche pas une prise de parole retirée et ne recrée pas ses mots sous un
   autre identifiant ou depuis une autre source (résultat `withheld`).
7. **Droit de réponse.** Une réponse n'est ni une prise de parole ni un passage : jamais cherchée, jamais classée.
   Elle est publiée après vérification du demandeur par un modérateur, seulement si la prise de parole est publique,
   et s'affiche sous son propre titre, à côté des propos (`replies` de `GET /v1/statements/{id}`). Dans la file, une
   demande reçue depuis plus de deux jours est marquée `J+2` jusqu'à sa publication ou son refus, vérifiée ou non :
   l'insertion est due dans les trois jours de la réception ⚠️ (décision du mainteneur, 2026-12-10).
8. **Conservation.** La purge efface l'empreinte des deux formulaires après 30 jours et supprime les signalements
   clos 3 ans après leur décision ; les décisions de modération restent. ⚠️ Ces durées ne sont pas validées
   (`docs/legal/retention.md`). Une demande de droit de réponse close est gardée 3 ans après sa décision
   (`decided_at`, migration 0027) : refusée, elle est supprimée ; publiée, la réponse reste et la purge efface
   le nom, l'adresse et la vérification de son auteur (migration 0028 ; décision du mainteneur, 2026-12-10).
9. **E-mails** par `smtplib` (bibliothèque standard) derrière un port ; en développement, `console` n'envoie rien.
10. **Pages légales** rendues à la construction depuis `docs/legal/pages/*.md`, comme la méthodologie (ADR-0024).
    Ce sont des projets de texte, qui le disent ; l'identité de l'éditeur vient de variables lues à la construction
    (`SITE_*`), jamais du dépôt, qui est public.

**Nouvelle dépendance : `cryptography`.** Justification : le chiffrement authentifié ne s'écrit pas à la main et la
bibliothèque standard n'en fournit pas ; `cryptography` est la bibliothèque de référence en Python, maintenue par la
Python Cryptographic Authority.

Preuves (tests d'intégration, PostgreSQL en conteneur) :

- `test_api_reports.py::test_a_report_creates_the_report_its_acknowledgment_and_an_audit_entry` ;
- `test_moderation.py::test_a_moderation_action_needs_its_facts_and_its_ground`,
  `test_migrations.py::test_a_report_or_an_action_without_its_required_text_is_refused_by_the_database`,
  `test_cli_moderation.py::test_hide_is_one_command_and_refuses_to_run_without_reasons` ;
- `test_moderation.py::test_a_hidden_statement_leaves_the_search_at_once` ;
- `test_retention_purge.py::test_reports_closed_for_more_than_3_years_are_deleted_and_their_decisions_kept`.

## Conséquences

- Positives :
  - les trois critères de S15 sont tenus par des tests ; aucune route d'administration n'est exposée ;
  - une fuite de la base seule ne donne pas les adresses e-mail ;
  - rien d'irréversible n'est fait sur un contenu avant l'avis d'un juriste ; une décision ne se réécrit pas (le rôle
    applicatif ne peut modifier que `notified_at`).
- Négatives / dettes :
  - perdre ou changer `PAROLES_PII_KEY` rend les adresses illisibles (le reste d'une demande se lit toujours) ; il
    n'y a pas de rotation de clé ;
  - le texte d'une prise de parole retirée reste en base : le caviardage des instantanés reste à construire ;
  - un `hide` ne clôt que le signalement nommé ; les doublons se rejettent un par un ;
  - la décision n'est pas envoyée à l'auteur du signalement, ni notifiée au contributeur ;
  - un accusé de réception peut partir deux fois si `acknowledge-pending` tourne pendant une requête ; un accusé qui
    ne partira jamais est retenté à chaque passage ; il n'y a pas de rattrapage pour l'accusé d'une demande de droit
    de réponse ;
  - la taille du corps d'une requête n'est pas bornée par l'API, et une requête refusée n'est pas comptée par la
    limite de débit : le proxy doit borner le corps (S16) ;
  - l'envoi réel par SMTP n'est vérifié que contre un faux serveur : à contrôler à la main au déploiement (S17).
- Suivi (conditions pour réviser cette décision) :
  - comptes et connexion (S19) : remplacer la ligne de commande par des routes d'administration authentifiées ;
  - avis du juriste : durées, suffisance du retrait par la visibilité, nom en clair, textes des pages légales ;
  - installation de la file de tâches (ADR-0006) : y déplacer l'envoi des e-mails ;
  - S25 : `relabel` et `correct_attribution`.
