## Quoi et pourquoi

<!-- Ce que change cette PR, et la raison. Lien vers l'issue si elle existe. -->

## Vérifications

- [ ] Développement piloté par les tests : chaque comportement a d'abord eu son test en échec (rouge), puis le code (vert)
- [ ] Les tests passent (`make lint`, `make test`, et `make test-int` si le code touche à la base ; `pnpm test` côté frontend)
- [ ] La documentation concernée est à jour (`docs/`, README)
- [ ] Un ADR est ajouté si la décision est structurante (`docs/adr/`)
- [ ] Aucun secret, aucune donnée personnelle, aucun corpus ni média dans les commits
- [ ] Les commits suivent Conventional Commits
- [ ] Chaque commit est signé (`git commit -s`, certificat d'origine : `CONTRIBUTING.md`)

## Adaptateur d'une source (voie A) : sinon, supprimez cette section

<!-- Liste de contrôle de la relecture : docs/11-format-entree.md §11.10, « Proposer un adaptateur ». -->

- [ ] Licence : la source se republie et `source.license` est la sienne ; sa ligne est dans `DATA_LICENSE.md`
- [ ] Aucune écriture en base, aucun appel à un service (`make lint` vérifie les imports)
- [ ] Personne trouvée par un identifiant de la source, son nom vérifié par `Person.is_named` ; personne inconnue ou inactive comptée, jamais devinée
- [ ] Mots tels que la source les donne, sans didascalie, interruption ni mots d'un autre
- [ ] Aucune date, aucun titre ni aucun moment que la source ne donne pas
- [ ] Adresse de la page d'origine ; l'éditeur ajouté à `data/registry/publishers.yaml`
- [ ] Fixture courte avec son README (origine, licence, ce qui est inventé), sans donnée personnelle
- [ ] Un test par cas du rapport, et le test de bout en bout (`adapt`, puis `import` deux fois sous `bot:<source>`)
