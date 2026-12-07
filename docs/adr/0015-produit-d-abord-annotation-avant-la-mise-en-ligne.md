# 0015. Construire le produit d'abord, annoter le jeu d'évaluation avant la mise en ligne publique

- Statut : accepted
- Date : 2026-12-07
- Décideur(s) : mainteneur

## Contexte
L'outillage du jeu d'évaluation v1 est fait (S08, ADR-0014), mais pas l'annotation : il faut importer et vectoriser le jeu de départ complet, construire le *pool*, puis compter ~15 h d'annotation, une seconde passe par une autre personne sur 30 % des items, l'arbitrage et un α ≥ 0,67. Dans la feuille de route d'origine, S09 (recherche), S10 (position) et S11 (API) attendaient ces données : tout le produit était bloqué derrière l'annotation.

Le mainteneur veut construire le produit d'abord. Contraintes :
- le jeu doit rester indépendant des systèmes qu'il mesure ;
- rien ne doit être réglé sur le split test (`CLAUDE.md`) ;
- la plateforme affiche une conclusion chiffrée (« 75 % pour », ADR-0010) : sans mesure, on ne sait pas à quel point elle se trompe ;
- aucune mise en ligne publique avant la checklist juridique (ADR-0011).

## Options envisagées
1. **Annoter d'abord, puis S09, S10, S11…**
   - Avantages : chaque choix (reranker, seuils, prompt) est fait sur des chiffres.
   - Inconvénients : le produit attend ~15 h d'annotation et un second annotateur.
2. **Construire le produit d'abord, annoter avant la mise en ligne publique**
   - Avantages : le produit avance tout de suite ; tout le code de S09, S10 et S14 (ports, adaptateurs, métriques, harnais) se fait et se teste sur des données synthétiques.
   - Inconvénients :
     - les choix sont provisoires jusqu'aux mesures ;
     - des hypothèses écrites après des semaines d'usage pencheraient vers ce que le produit sait déjà faire (scores trop flatteurs).
3. **Ne pas annoter du tout**
   - Inconvénient : rien ne dirait à quel point la conclusion affichée se trompe. Rejetée.

## Décision
**Option 2**, avec trois garde-fous.

- **S08 est coupée en deux** :
  - S08a, l'outillage : fait ;
  - S08b, l'annotation : placée juste avant S18. Elle couvre le *pool*, l'annotation, l'accord, le split et la fiche, puis les mesures reportées de S09, S10 et S14 et les décisions qu'elles tranchent.
- **Les hypothèses sont écrites tout de suite**, avant que le produit existe (le 7 décembre 2026, `evals/datasets/v1/hypotheses.jsonl`). Elles ont été écrites à partir des prises de parole, sans utiliser les systèmes évalués, et ne changent plus une fois le *pool* construit. Cela empêche qu'elles penchent vers ce que le produit sait déjà faire.
- **Pas de mise en ligne publique avant S08b et la publication de ses mesures (S18)**, en plus de la checklist juridique (`CLAUDE.md`, `docs/05-roadmap.md` phase 4).
- **En attendant les mesures** :
  - le reranker reste désactivé par défaut ;
  - les exemples du prompt de position sont écrits à la main avec des personnes fictives, puis remplacés par des exemples du split dev ;
  - ADR-0004 (embedder et reranker) et ADR-0005 (position) ne sont révisés qu'avec les chiffres.

## Conséquences
- Positives :
  - le produit avance sans attendre l'annotation ;
  - le harnais d'évaluation est prêt et testé quand les données arrivent ;
  - les hypothèses, écrites et publiées avant le produit, gardent le jeu indépendant.
- Négatives / dettes :
  - jusqu'à S08b, le seuil de position, l'activation du reranker et le choix de l'embedder sont des réglages par défaut, non mesurés ;
  - le prompt de position sera réécrit avec des exemples réels ; il faudra le mesurer à nouveau ;
  - le pré-déploiement (staging protégé par mot de passe) montre des conclusions dont l'erreur n'est pas mesurée.
- Suivi (conditions pour réviser cette décision) :
  - si S08b montre un α < 0,67 ou une inversion critique > 3 %, la mise en ligne attend une nouvelle passe ou un changement du classement ;
  - un second annotateur doit être trouvé avant S08b, sinon le critère des 30 % doublement annotés ne peut pas être tenu.
