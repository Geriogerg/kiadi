# 0035. Interface de contribution : proposer une personne, profil public, CGU acceptées de nouveau, motifs de refus en mots fixes (S24)

- Statut : proposed (point 1 du contexte amendé par [0036](0036-moderation-des-contributions-retenues-comptes-de-moderation-approbation-sur-la-copie-decisions-motivees.md) : une personne acceptée par un modérateur est une autre entrée que `persons.yaml`)
- Date : 2026-12-18
- Décideur(s) : mainteneur (choix Q1 (a), Q2 (a) et Q3 (a) du plan de S24, approuvé le 18 décembre 2026)

## Contexte

S20 (ADR-0033) et S21 (ADR-0034) ont donné l'API des contributions et leurs vérifications, sans page : le
mainteneur proposait par `curl`. S24 ouvre l'interface (`docs/05-roadmap.md`, S24) : proposer une prise de parole
en trois étapes, suivre ses vérifications, voir ses contributions. La carte de S24 reprend aussi ce que S20 avait
laissé : proposer une personne absente du site, le profil public d'un contributeur, les contributions dans
l'export du compte, des CGU qui ouvrent les contributions, et la case « Inclure les contributions non vérifiées »
de la recherche.

Quatre questions demandaient une décision :

1. **Proposer une personne.** `persons.yaml` et `registry sync` (S03) sont la seule entrée d'une personne ; une
   personne proposée par un contributeur ne doit rien publier avant qu'un modérateur l'accepte (principe 4 : jamais
   une personne privée). La relecture viendra en S25.
2. **La licence des contributions** (liste juridique, point 16, `docs/08-legal-checklist.md`) : la base est sous
   ODbL ; une contribution apporte un choix de passage, une adresse et une date, pas les mots, qui restent ceux de
   leur auteur (courte citation, ADR-0033).
3. **Ce qu'un profil public montre.** `docs/03-architecture.md` §3.7.4 prévoyait « toutes les contributions avec
   leur statut » : cela publierait ce qui attend et ce qui a été refusé, alors que rien de ce qui n'est pas
   vérifié ne doit être public (principe 4, ADR-0034 point 12).
4. **Dire un refus en français.** Jusqu'ici l'API refusait une proposition avec une phrase anglaise pour les
   développeurs : le site ne pouvait pas la traduire de façon sûre, et une phrase ajoutée côté serveur ne casse
   aucun test du site.

Les CGU acceptées à l'inscription (S19, ADR-0032 point 11, version du 16 décembre 2026) ne parlaient pas des
contributions : un compte existant doit accepter la nouvelle version avant de contribuer.

## Options envisagées

### Q1. Proposer une personne

1. **Une contribution `add_person` qui attend (retenue)** — `POST /v1/persons` garde nom, rôle public, page qui le
   montre et QID facultatif (`domain/person_proposal.py`) au statut `submitted` ; rien n'est écrit dans `person`.
   Avantages : le même cycle que les autres contributions (quota, retrait, « Mes contributions », export) ; la
   décision attend S25 sans rien publier. Inconvénients : une proposition peut attendre longtemps ; le worker doit
   l'ignorer (garde-fou testé).
2. **Repousser à S25** — avantages : décision et relecture au même endroit ; inconvénients : le parcours « la
   personne n'est pas sur le site » reste une impasse pendant toute la phase de test locale.

### Q2. Licence des contributions

1. **ODbL 1.0 pour ce que le contributeur ajoute (retenue)** — le choix du passage, l'adresse de la source et la
   date rejoignent la base sous sa licence ; les mots restent ceux de leur auteur, cités brièvement. Avantages :
   une seule licence pour la base ; cohérent avec la Licence Ouverte des données publiques. Inconvénients : la
   clause de share-alike pèse sur les réutilisations. ⚠️ À faire relire par un juriste (liste juridique, point 16).
2. **CC0 pour ce que le contributeur ajoute** — avantages : réutilisation sans condition ; inconvénients : deux
   régimes dans une même base, et rien n'oblige à citer le site.

### Q3. Le profil public

1. **Seulement ce qui est public (retenue)** — pseudonyme, mois d'inscription, nombre de prises de parole publiées
   et de celles que la modération a masquées ou retirées, liste des publiées et recherchables (`is_searchable`).
   Rien de ce qui attend, a été refusé ou retiré. Un compte supprimé montre son pseudonyme anonyme, sans date. Un
   pseudonyme inconnu, retiré, d'un robot ou d'un profil privé : le même 404. Avantages : aucune fuite de ce qui
   n'est pas vérifié ; le nombre de masquages responsabilise. Inconvénients : un contributeur peu fiable dont tout
   est refusé n'a pas l'air différent d'un nouveau.
2. **Montrer aussi les refusées et celles qui attendent (le §3.7.4 d'origine)** — avantages : transparence sur
   le taux de refus ; inconvénients : publie des mots non vérifiés attribués à une personne réelle (principe 4).

### Q4. Dire les refus et les contrôles

1. **Des mots fixes dans le contrat (retenue)** — `ProposalRefusal` (`domain/errors.py`) est le `type` de l'erreur
   422, et `PublicCheckCode` (`domain/public_checks.py`) le `code` d'un contrôle ; les deux sont des énumérations
   du schéma OpenAPI, donc des types du client généré. Le site a un texte français pour chacun
   (`Record<…, string>` : un mot sans texte casse `tsc`, un texte sans mot casse un test). Avantages : un refus se
   dit à côté de son champ, dans la langue du site ; un mot ajouté côté serveur se voit à la construction du
   site. Inconvénients : un nouveau mot demande `make gen-api` et son texte.
2. **Traduire les phrases anglaises côté site** — fragile : une phrase reformulée côté serveur ne casse rien et
   s'affiche en anglais.

### CGU

1. **Exiger la version en vigueur avant chaque contribution (retenue)** — `TERMS_VERSION` passe au 18 décembre
   2026 ; une contribution d'un compte qui ne l'a pas acceptée reçoit 409 `terms_version` / `outdated`, et le site
   propose de l'accepter (`POST /v1/account/terms`, la version que la page a montrée), puis renvoie la
   proposition. Avantages : l'acceptation est datée et versionnée comme à l'inscription. Inconvénients : un
   aller-retour de plus pour les comptes existants (dont celui du mainteneur).
2. **Accepter implicitement à la connexion suivante** — pas de consentement explicite à la licence ; écarté.

## Décision

Options 1 pour les quatre questions et pour les CGU. Le site gagne `/contribuer` (la source, les mots, la
personne, puis un récapitulatif), `/contribuer/personne`, `/contribuer/regles` (`docs/contribuer.md`),
`/compte/contributions` et `/compte/contributions/[id]` (relue toutes les 2 s tant que ses contrôles tournent),
`/contributeur/[handle]` (rendue par le serveur, titre fixe). Le pseudonyme d'une personne, sur un passage, une
chronologie ou une prise de parole, mène à son profil ; celui d'un robot d'import, non. L'export du compte
contient ses contributions avec leurs contrôles publics. Aucune migration, aucune dépendance nouvelle.

## Conséquences

- Positives : le mainteneur contribue depuis le site comme n'importe qui (ADR-0031) ; un refus dit quoi changer,
  à son champ ; aucun contenu non vérifié n'atteint une page publique (`test_pending_never_public.py` couvre le
  profil et les personnes proposées) ; les critères de S24 sont couverts par les tests de bout en bout
  (`frontend/tests/e2e/contribution.spec.ts`).
- Négatives / dettes : les personnes proposées attendent S25 (aucune interface de décision avant) ; le site relit
  une contribution toutes les 2 s, ce qui suffit en local mais pas pour beaucoup de lecteurs (un flux d'événements
  serait à prévoir) ; le texte de la licence et des CGU reste un projet ⚠️ à faire relire.
- Suivi : réviser Q3 si les modérateurs ont besoin du taux de refus d'un compte (à leur montrer dans leur outil, pas
  en public) ; réviser la relecture toutes les 2 s si le site sort du local (S17b) ; la case `public_profile`
  se règle depuis S25 (ADR-0036 point 17 : `POST /v1/account/profile`, case de « Mon compte »).
