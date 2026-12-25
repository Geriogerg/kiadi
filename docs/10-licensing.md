# 10. Licences recommandées

## 10.1 Code : **AGPL-3.0-or-later**

| Option | Conséquences |
|---|---|
| **AGPL-3.0** ✅ | Quiconque fait tourner une version **modifiée** de la plateforme en ligne doit en publier le code source. Ça empêche un acteur (média, parti, entreprise) de reprendre le code, de modifier discrètement le classement ou la méthodologie et de l'exploiter en boîte noire. C'est **cohérent avec le principe n°3** (méthodologie publique) et avec l'écosystème civic tech français (CaptainFact, NosDéputés.fr sont en AGPL). Compatible avec nos dépendances (MIT, BSD, Apache 2.0) et avec ParadeDB (AGPL) si on l'adopte un jour. Inconvénient : certaines entreprises refusent par principe de réutiliser du code AGPL. |
| MIT | Réutilisation maximale, y compris dans des produits fermés : un fork opaque et « orienté » de la plateforme devient possible et légal. Plus « portfolio-friendly », mais contraire à l'esprit du projet. |
| Hybride | AGPL pour l'application, MIT pour des bibliothèques détachables (par exemple `paroles-eval` ou le noyau de l'algorithme de pont), si tu veux maximiser leur réutilisation. **Option recommandée plus tard**, si un module mérite d'être publié séparément. |

Mise en œuvre : fichier `LICENSE` (texte complet), en-têtes SPDX (`# SPDX-License-Identifier: AGPL-3.0-or-later`) vérifiés par `reuse lint` en CI, un certificat d'origine (DCO, `git commit -s`) exigé sur chaque commit d'une _pull request_ extérieure et vérifié par le job `dco` de la CI, le mainteneur qui commite sur `main` n'y étant pas soumis (S37b, ADR-0038 ; point 16 de `08-legal-checklist.md`), lien « Code source » dans le pied de page du site (obligation AGPL §13).

## 10.2 Base de données collaborative : **ODbL 1.0** (+ DbCL pour les contenus produits par la plateforme)

| Option | Conséquences |
|---|---|
| **ODbL 1.0** ✅ | Licence *share-alike* pensée **pour les bases de données** (la structure et la sélection) : un réutilisateur qui publie une base dérivée doit la partager sous ODbL, avec attribution. Utilisée par OpenStreetMap et par plusieurs jeux de données publics français. Mieux adaptée qu'une licence Creative Commons, qui vise les œuvres plutôt que les bases. **La Licence Ouverte 2.0 (Etalab) est compatible** avec une réutilisation sous ODbL (attribution conservée). |
| CC BY-SA 4.0 | Possible, mais moins précise sur les droits *sui generis* des producteurs de bases ; à garder pour la documentation et les annotations. |
| CC0 / Licence Ouverte | Réutilisation maximale, y compris dans des bases fermées : on perd la garantie que les améliorations reviennent à la communauté. |

**Attention, point clé** : nous ne pouvons licencier que **ce qui nous appartient** (la structure, la sélection, les métadonnées, les attributions, les étiquettes, les liens). **Les propos eux-mêmes restent sous leur régime propre** : Licence Ouverte pour vie-publique et l'AN ; droits du diffuseur pour les extraits d'émissions (courte citation) ; droit voisin pour la presse. D'où un fichier `DATA_LICENSE.md` qui précise :
- la base (schéma, sélection, métadonnées, attributions, étiquettes de thème, étiquettes de relation entre un passage et une hypothèse, liens) : **ODbL 1.0** ;
- les contenus produits par la plateforme ou les contributeurs (contexte rédigé, métadonnées) : **DbCL 1.0** ;
- les extraits de discours et d'émissions : **régime de la source**, indiqué sur chaque enregistrement (`source.license`) ; les dumps publics **excluent** les textes dont la licence ne permet pas la redistribution (seulement les identifiants, les horodatages et les URL).

## 10.3 Autres artefacts

| Artefact | Licence |
|---|---|
| Documentation et méthodologie | CC BY-SA 4.0 |
| Jeu d'évaluation (annotations) | CC BY-SA 4.0 ; extraits de textes sous leur licence d'origine ; dataset publié sur Hugging Face avec une *dataset card* |
| Prompts | AGPL (ils font partie du code) |
| Police du site (Newsreader) | SIL OFL 1.1, texte dans `frontend/src/app/fonts/OFL.txt` (ADR-0042) |
| Modèles tiers | Respect de leurs licences (Apache 2.0, MIT, CC BY 4.0 pour pyannote et Parakeet avec attribution) ; tableau dans `docs/licenses-third-party.md` généré par `pip-licenses` + `license-checker` |
