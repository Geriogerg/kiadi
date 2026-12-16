# 0009. Deux couches de données (collectées et communautaires) et politique de publication

- Statut : accepted (en partie remplacé par ADR-0031 : un fichier au format d'entrée `paroles.statement/1` est accepté par la voie B de S37 ; les médias et pièces téléversés restent refusés)
- Date : 2026-11-26 (accepté le 2026-12-01)
- Décideur(s) : mainteneur

## Contexte
Le but à terme n'est pas limité aux personnalités françaises : n'importe qui doit pouvoir ajouter une personnalité publique et des prises de parole (posts, textes, discours, transcriptions), à condition de fournir une source. On veut séparer clairement :
1. les **données collectées** par la plateforme elle-même (imports en masse depuis des sources officielles : vie-publique, Assemblée nationale, puis d'autres pays) ;
2. les **données ajoutées par les utilisateurs** (personnalités et prises de parole).

La question posée : faut-il vérifier les contributions, ou les publier telles quelles dès qu'elles ont une source, en s'appuyant sur la responsabilité du compte contributeur (profil public, historique de tout ce qu'il a partagé) ?

## Options envisagées
1. **Publication dès qu'il y a une source, sans vérification.** Simple, ouvert, rapide. Mais une URL ne prouve rien : elle peut pointer vers une page qui ne contient pas la citation, vers un faux site, ou vers une vidéo truquée. La responsabilité du compte ne dissuade pas un compte jetable. C'est contraire au principe n°1 (uniquement du factuel) et c'est un fort risque de diffamation.
2. **Vérification humaine obligatoire avant toute publication.** C'est le plus sûr, mais ça ne passe pas à l'échelle pour une personne seule, et une modération a priori poussée peut rapprocher la plateforme d'un statut d'éditeur pour ces contenus (⚠️ à valider avec un juriste).
3. **Vérification automatique systématique ; son résultat fixe une étiquette, et ne bloque que les cas manifestement faux.** Les contributions sont publiées dans la couche communautaire avec une étiquette visible et le compte contributeur. Seule une contradiction détectée (la page est lisible mais la citation n'y figure pas) bloque la publication.

## Décision
**Option 3.**

- **Deux couches**, marquées par le champ `layer ∈ {curated, community}` sur `source`, `statement` et `person`.
- **Matrice de publication de la couche communautaire** :

| Résultat de la vérification automatique | Exemples | Publication | Étiquette affichée |
|---|---|---|---|
| Citation trouvée dans la source, archive créée, éditeur sur liste blanche | article d'un média identifié, site officiel | Publiée | « Vérifiée automatiquement » |
| Citation trouvée, éditeur inconnu | blog, petit site | Publiée | « Citation présente dans la source (source non évaluée) » |
| Vérification impossible | X ou Instagram derrière une connexion, paywall, vidéo non récupérable | Publiée, **masquée par défaut dans la recherche** | « Non vérifiée : source fournie par @pseudo » |
| **Contradiction** : page lisible mais citation absente, ou transcription audio différente | citation inventée ou déformée | **Non publiée**, file de revue, motif communiqué au contributeur | — |
| Pas d'URL, téléversement de fichier, personne privée | — | **Refusée** | — |

- **Recherche par défaut** : couche collectée + contributions communautaires vérifiées automatiquement. Un interrupteur « Inclure les contributions non vérifiées » affiche le reste, avec étiquette.
- **Responsabilité** : chaque prise de parole communautaire affiche son contributeur. Le profil public (`/u/<pseudo>`) liste toutes ses contributions, avec leur statut et son taux de contributions contestées. Les nouveaux comptes ont des quotas faibles et leurs contributions non vérifiables restent masquées tant que le compte n'a pas d'historique fiable.
- **Personnalités** : tout utilisateur peut en ajouter une si elle a une **entrée Wikidata** (indicateur de notoriété, multilingue, international). Sans QID : proposition mise en file de revue. **Personnes privées interdites.**
- **Promotion** : une contribution communautaire peut être confirmée par la validation communautaire (V3) ou par un modérateur. Elle garde alors `layer=community`, mais passe au niveau de vérification `human_verified`.

## Conséquences
- Positives : l'ouverture et la rapidité voulues, sans publier de citations démontrablement fausses. La vérification automatique devient une **étiquette d'information** plutôt qu'un barrage, ce qui reste léger à exploiter seul. La couche collectée garde une réputation « propre » mesurable séparément.
- Négatives : des contenus non vérifiables sont visibles (sur option), ce qui expose à un risque résiduel de faux. Il faut donc un traitement rapide des signalements et une catégorie « faux / deepfake » prioritaire.
- Schéma (précisions du 2026-12-01, détaillées dans `03-architecture.md` §3.4) : `person.wikidata_qid` devient facultatif pour les personnes `proposed` ; `verification_level` et `layer` sont dénormalisés sur `passage` pour que la recherche par défaut écarte les contenus `unverifiable` ; l'ajout d'une personnalité est une contribution de type `add_person`, y compris pour le robot du registre.
- Suivi : réviser si plus de 2 % des contenus non vérifiés publiés sont retirés après signalement, ou sur avis juridique.
