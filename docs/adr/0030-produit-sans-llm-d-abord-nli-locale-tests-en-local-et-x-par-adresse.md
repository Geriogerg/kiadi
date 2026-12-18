# 0030. Un produit sans LLM d'abord : position par NLI locale, synthèse reportée, tout tester en local, tweets par adresse collée

- Statut : proposed (complété par ADR-0031 : la V2 passe juste après S32, en local ; S33 et S34 y sont absorbées ; en partie remplacé par ADR-0034, point 14 : la confirmation du mainteneur porte sur chaque compte (`persons.yaml`, `x_accounts`), plus sur chaque tweet ; un compte connu seulement par Wikidata n'est pas cru ; un retweet attend une relecture au lieu d'être refusé ; un tweet est lu par oEmbed)
- Date : 2026-12-15
- Décideur(s) : mainteneur
- Remplace en partie : ADR-0005 (LLM de position en production), ADR-0010 (synthèse affichée), ADR-0011 (sources du MVP),
  ADR-0017 (NLI « évaluation seulement »). Reporte la mise en œuvre d'ADR-0029 (serveur) sans la changer.

## Contexte
Au 15 décembre 2026, le code du MVP est fait jusqu'à S17a. Le parcours complet n'a jamais tourné avec un vrai LLM :
pas de clé Mistral (R06 reporté), aucune mesure de qualité (S08b pas annoté, `evals/results/` ne contient que
`LEADERBOARD.md`). Le mainteneur veut d'abord un produit qui marche, testé chez lui, avant de payer un hébergement ou des
appels à un LLM. Il demande :

1. **Pas de LLM pour l'instant.** On saisit une phrase et une personne ; le site rend une colonne « Pour » et une colonne
   « Contre » de passages sourcés, trouvés par une méthode de similarité sans LLM. Un LLM viendra plus tard, par-dessus,
   seulement pour rédiger un récapitulatif de ce qui a été trouvé.
2. **Tout tester en local** avant de parler d'hébergement.
3. **Pouvoir agrandir la base dès maintenant** (il cite Supabase), en partant de l'Assemblée nationale et en ajoutant
   lui-même des entrées pour tester.
4. **Les réseaux sociaux d'une personne**, X seulement : relier ses comptes et rendre ses tweets dans les résultats
   (« Contre : X, le 22/03/2023, lien, la personne a dit … »). Coller l'adresse d'un tweet lui convient.

Ce qui existe déjà :
- **La recherche des passages n'utilise aucun LLM** : plein texte français, vecteurs (Qwen3-Embedding-0.6B) et reranker,
  tous locaux (ADR-0013, ADR-0016).
- Le LLM fait deux choses : l'étiquette de position de chaque passage (Mistral Small 4, ADR-0017) et la synthèse
  (ADR-0010). Sans clé, l'API diffuse les passages « non classés » et sans synthèse (`asgi.py`, raison `unavailable`).
- Un classifieur **NLI local** existe : `adapters/ml/nli_stance.py` (mDeBERTa-v3 XNLI, révision épinglée,
  `domain/stance.py::nli_label`), utilisé seulement en évaluation (ADR-0017). Lecture de contrôle sur 30 cas synthétiques :
  F1 macro 0,500, aucune inversion, mais aucun `nuanced` et 8 cas forts ou nuancés renvoyés en `off_topic`
  (pas une mesure).
- `SourceKind.SOCIAL_POST` existe déjà dans le format d'entrée (`docs/11-format-entree.md`).

**Une similarité seule ne sépare pas le « pour » du « contre ».** « Je suis pour la retraite à 60 ans » et « Je suis contre
la retraite à 60 ans » sont presque identiques pour word2vec, pour BLEU ou ROUGE (des mesures de mots en commun) comme pour
nos vecteurs. La similarité trouve les passages qui parlent du sujet. Les ranger en « Pour » et « Contre » demande un
classifieur.

## Options envisagées

**Ranger les passages en « Pour » et « Contre »**
1. **Similarité seule** (word2vec, BLEU, ROUGE, vecteurs) : ne distingue pas une affirmation de sa négation. Rendrait une seule
   liste « passages proches », sans colonnes.
2. **NLI local** (inférence en langue naturelle : le passage confirme-t-il, contredit-il, ou ne dit-il rien de
   l'hypothèse ?). C'est un petit modèle (environ 280 millions de paramètres) qui ne rédige rien, tourne sur le processeur,
   ne coûte rien et répond pareil à chaque fois. Il est déjà dans le dépôt. Qualité inconnue sur les débats parlementaires.
   ⚠️ Licence : poids sous MIT, mais une partie des données d'entraînement (XNLI, ANLI) est sous licence non commerciale.
3. **LLM (Mistral)** : probablement meilleur sur la nuance, mais payant, dépendant d'un fournisseur, jamais exécuté.

**Synthèse**
1. La garder (ADR-0010). 2. **La reporter** à la couche LLM, après un produit qui marche.

**Agrandir la base**
1. **Passer à un Postgres hébergé** (Supabase ou un autre) : c'est le même PostgreSQL, avec pgvector. Cela change où la base
   tourne, pas ce qu'elle contient : la taille dépend de ce qu'on importe.
2. **Rester sur PostgreSQL local et importer davantage** : d'autres législatures de l'Assemblée nationale (Jean-Luc Mélenchon,
   par exemple, n'est plus député depuis 2022 : la 17ᵉ législature n'a rien de lui), plus de personnes, des entrées saisies
   à la main.

**Tweets**
1. **Moissonner X** (scraping) : contraire aux conditions d'utilisation de X, qui bloque et poursuit ; risque juridique sur
   la reprise d'une base de données. Écarté.
2. **API officielle de X** : payante. ⚠️ Prix relevés le 15 décembre 2026 sur des sites tiers, à vérifier sur docs.x.com :
   depuis février 2026, paiement à l'usage par crédits prépayés, 0,005 $ par tweet lu, plafond d'environ 3 millions de
   lectures par mois. Le fil d'un compte ne rend que ses 3 200 derniers tweets ⚠️ (limite historique, à vérifier) : environ
   16 $ pour un compte, de l'ordre de 460 $ pour les 29 personnes du registre, puis le suivi des nouveaux tweets.
3. **Adresse collée** : le mainteneur colle l'adresse d'un tweet. L'outil lit son texte par le point oEmbed public de X
   (`publish.x.com/oembed`, sans clé d'après la documentation de X ; ⚠️ à vérifier en vrai), le mainteneur relit et
   confirme, puis le tweet entre par le format d'entrée. Gratuit, un tweet à la fois.

## Décision
- **Position : NLI local en production** (option 2), à la place du LLM. Le pourcentage reste calculé par le code
  (`conclusion@1`, ADR-0010). Le classifieur Mistral reste dans le code, éteint ; il reviendra comme option à comparer
  au NLI sur le même jeu (couche LLM). Les seuils NLI (0,5 hors sujet, écart 0,2) restent provisoires jusqu'à S08b.
- **Pas de synthèse dans le MVP** : le résultat montre les colonnes « Pour », « Contre », les passages nuancés et la
  conclusion chiffrée. La synthèse (ADR-0010, ADR-0019) reste dans le code, éteinte ; elle revient avec la couche LLM.
- **Tout se teste en local d'abord** : la mise en service du serveur (S17b) attend un produit qui marche sur le Mac et la
  mesure de S08b. Aucun service payant d'ici là. Le code de S17a reste tel quel (ADR-0029).
- **Base : PostgreSQL reste l'unique base** (ADR-0002, option 2 ci-dessus). Un Postgres hébergé (Supabase ou autre, en
  région UE, avec pgvector, `unaccent` et la configuration `paroles_fr`) reste possible plus tard par une sauvegarde et une
  restauration, sans changer le code. La base grandit par les imports : d'autres législatures de l'Assemblée nationale,
  puis d'autres personnes.
- **Saisie à la main** : un outil du mainteneur fabrique une entrée `paroles.statement/1` et la passe par `paroles import`,
  comme toute source (aucun contournement du pipeline ; attribution `manual`, adaptateur `manual`).
- **X seulement, par adresse collée** (option 3). Le compte X d'une personne vient de Wikidata (propriété P2002) ou de
  `persons.yaml` ; un tweet n'est accepté que si son auteur est un compte enregistré de la personne. Retweet refusé ;
  dans une citation de tweet, seul le texte de la personne compte. Source `social_post`, licence `all-rights-reserved`
  (seule la citation est gardée), date au jour du tweet. Affichage : « X · 22/03/2023 · lien ». Pas de moissonnage ;
  l'API payante se rediscute seulement si la saisie à la main ne suffit plus. (Modifié par ADR-0034, point 14 : voir
  le statut et la suite ci-dessous.)
- **Nouvel ordre** (`docs/05-roadmap.md`) : S32 recherche sans LLM → S33 saisie à la main → S34 comptes X et tweets par
  adresse → S35 autres législatures → refonte du site (à définir) → S08b (annotation et mesure du NLI) → S17b, checklist
  juridique, S18 → couche LLM (R06, synthèse, Mistral comparé au NLI).

## Conséquences
- Positives :
  - Aucun coût de fonctionnement pour tester : tout tourne sur le Mac, sans clé.
  - Le résultat est déterministe et rejouable : même modèle épinglé, mêmes étiquettes.
  - Moins de risques liés au LLM d'ici la mise en ligne (R19, R20, R22 de `docs/09-risks.md` ne s'appliquent plus tant
    qu'il est éteint).
  - Les tweets donnent des données sur des personnes absentes de la 17ᵉ législature.
- Négatives / dettes :
  - **Qualité du NLI inconnue** sur des débats parlementaires : un modèle entraîné sur des phrases courtes, qui ne lit pas
    le contexte, ne rend jamais `nuanced` sur les cas de contrôle. Un classement faux change le pourcentage affiché. S08b
    tranchera.
  - ⚠️ **Licence des données d'entraînement du NLI** (non commerciale) : acceptable pour les tests en local ; à trancher
    avant toute mise en ligne publique (`docs/08-legal-checklist.md`, point 24). Sorties possibles : un site sans aucun usage
    commercial (à confirmer par le juriste), ou un classifieur entraîné sur nos propres annotations de S08b.
  - Latence : le NLI tourne sur le processeur ; mesurée à S32 sur le Mac (20 passages en 2,25 s, voir la mise en œuvre
    ci-dessous) ; ⚠️ pas encore sur un VPS.
  - Le texte public de la méthodologie et les pages légales décrivaient Mistral et la synthèse : réécrits à S32.
  - Les tweets dépendent d'un point oEmbed non contractuel : s'il disparaît, la saisie se fait en recopiant le texte à la
    main. Un tweet supprimé laisse un lien mort : il faut une archive.
- Suivi (conditions pour réviser cette décision) :
  - S08b : mesurer le NLI sur dev ; s'il est trop faible, régler ses seuils sur dev, essayer un autre modèle NLI, ou
    entraîner un classifieur sur les annotations.
  - Couche LLM : comparer Mistral au NLI sur le même split avant de l'allumer ; rallumer la synthèse avec ses contrôles
    (ADR-0019).
  - Revenir sur l'API payante de X si plus de quelques dizaines de tweets par semaine sont saisis.

## Mise en œuvre (S32, 16 décembre 2026)

- Les moteurs se choisissent par réglage, jamais par la seule présence d'une clé : `PAROLES_STANCE_ENGINE` (`nli` par
  défaut, `mistral`, `none`) et `PAROLES_SUMMARY_ENGINE` (`none` par défaut, `mistral`). Un moteur `mistral` sans
  `PAROLES_MISTRAL_API_KEY` arrête l'API au démarrage.
- Le classifieur local n'a ni budget ni ligne `llm_usage` (`ClassifyStance(monthly_budget_eur=None)`) ; ses jugements
  sont stockés avec `engine = nli`, la révision épinglée et la version de ses seuils.
- Aucun appel réseau pendant une recherche : transformers interroge le Hub de Hugging Face à chaque chargement d'un
  modèle, même épinglé et en cache. L'image et `make api` tournent avec `HF_HUB_OFFLINE=1` ; `make models`
  (`paroles index warm-up`) télécharge les poids, et l'image les embarque.
- Mesures et première lecture de la qualité : `docs/05-roadmap.md`, S32, « Résultat ».

## Suite : les tweets dans S21 (ADR-0034, point 14 ; 18 décembre 2026)

La lecture des tweets est faite dans S21 (ADR-0031) et **modifiée par ADR-0034, point 14** :
- un tweet est lu par le seul point oEmbed de X (`https://publish.x.com/oembed`), appelé malgré le robots.txt de ce
  site par choix du mainteneur (17 décembre 2026) ; c'est la seule exception, robots.txt reste respecté pour toute
  page (point 25 de `docs/08-legal-checklist.md`) ;
- la confirmation du mainteneur porte sur **chaque compte** (`persons.yaml`, champ `x_accounts`), plus sur chaque
  tweet ; un compte connu seulement par Wikidata (P2002) n'est pas cru : son tweet attend une relecture ;
- un retweet n'est pas refusé mais attend une relecture, comme un autre compte ou un tweet indisponible ;
- le jour est celui qu'écrit oEmbed, à un jour près de l'instant que donne le numéro du tweet.

Le reste de cette décision (pas de moissonnage, pas d'API payante, `social_post`, `all-rights-reserved`) est inchangé.
