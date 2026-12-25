# 0041. Éléments retenus d'un import : décidés un par un sur le site, une seule fois, et un refus tient aux imports suivants

- Statut : proposed
- Date : 2026-12-25
- Décideur(s) : mainteneur (plan de S35b et sa liste de tests approuvés le 25 décembre 2026)

## Contexte

Un import du mainteneur (`paroles import`) publie seul les entrées d'un éditeur officiel du registre. Les autres attendent
un modérateur : une nouvelle prise de parole est écrite sans être publique, une correction laisse la prise de parole telle
quelle. Jusqu'ici, rien ne permettait de les décider : le site en donnait seulement le nombre (ADR-0036, point 6 ;
ADR-0037). Trois défauts s'y ajoutaient :

- la même entrée, téléchargée un autre jour ou produite par une version plus récente de son adaptateur, attendait une
  seconde fois ;
- une entrée aux mots inchangés dont seule la source change, et que ses vérifications retiendraient, était comptée
  « inchangée » : personne ne voyait le changement (« suite de S20 ») ;
- rien ne disait ce qu'un import devait faire d'une entrée déjà refusée.

## Options envisagées

**Décider quoi**

1. **Un élément à la fois, sur sa page** — le modérateur lit chaque texte et l'atteste ; lent si un éditeur en apporte des
   centaines.
2. **L'import entier, sur un échantillon, comme un lot (ADR-0037)** — rapide, mais demande un tirage, une vérification à la
   source par le worker et un retrait en bloc, pour un import que seul le mainteneur lance.
3. **La ligne de commande** — peu de code, mais on ne compare pas bien un avant et un après, et les autres décisions sont
   déjà sur le site.

**Ce que devient un refus**

1. **La prise de parole jamais publique reste `hidden_pending`, au niveau `rejected`** — l'invariant « une prise de parole
   en attente ou refusée n'est jamais publique » tient, et `moderation restore` ne peut pas la rendre publique.
2. **Un masquage (`hidden_moderated`)** — un rétablissement la rendrait publique sans que personne ait lu ses mots.

## Décision

1. **Un élément à la fois, sur le site** (`/moderation/import/[id]`, `application/review_imports.py`). Contre le volume, le
   remède est le registre : une fois l'éditeur ajouté comme officiel, l'import suivant publie ce qui attendait.
2. **Trois sortes d'éléments** : une nouvelle prise de parole, une correction, un changement de la source seule. Les deux
   premières demandent les deux attestations de l'ADR-0036 (mots lus à la source ; mots de la personne) et passent au
   niveau `human_verified`. La troisième n'en demande aucune : elle laisse les prises de parole telles quelles.
3. **Une approbation porte sur ce qui a été lu** : la page renvoie une empreinte de la prise de parole et de sa source
   (`seen`) ; si l'une a changé depuis, 409 et rien n'est écrit. Des mots retirés pour une raison légale ne s'approuvent
   jamais ; une prise de parole masquée prend sa correction et reste masquée.
4. **Rien n'attend deux fois** : une entrée est la même quels que soient sa date de récupération et la version de son
   adaptateur ; une entrée plus récente remplace celle qui attendait ; un changement de source attend une fois pour toutes
   les prises de parole de la source.
5. **Un refus tient** : la même entrée ne revient pas, et n'est pas publiée non plus si son éditeur devient officiel
   (comptée `withheld`). D'autres mots d'une prise de parole refusée reviennent devant un modérateur, quel que soit
   l'éditeur.
6. **Pas de courriel ni de recours** : le contributeur est un robot. La décision, ses deux raisons et ses attestations
   restent dans `moderation_action` et le journal d'audit.
7. **Un import et une décision ne se croisent pas** : l'import tient le compte de son robot pour chaque lot de 200 entrées,
   comme toute décision le tient d'abord (ADR-0033, point 8).

## Conséquences

- Positives : plus aucune entrée retenue sans suite ; un changement de source se voit ; aucune migration (l'index sur
  `contribution (target_type, target_id)` existe depuis la 0009).
- Négatives / dettes : une décision à la fois ; pour revenir sur le refus d'une correction ou d'un changement de source, il
  faut que l'entrée change ; les mots approuvés n'entrent dans la recherche qu'après `paroles index embed` puis `paroles
  topics assign`.
- Négatives / dettes : l'import relit les éléments en attente de son robot à chaque lot de 200. Les plans des deux requêtes
  passent par des index sur la base de dev (14 181 contributions), mais elle n'a aucun élément en attente : ⚠️ pas mesuré
  avec des milliers d'éléments.
- Suivi : décider par groupe (même éditeur, même import) si un import laisse un jour des centaines d'éléments que le
  registre ne peut pas régler.
