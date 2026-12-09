# 0026. Page de profil : rendue en entier par le serveur, filtres et pagination dans l'adresse

- Statut : proposed
- Date : 2026-12-09
- Décideur(s) : mainteneur (étape S14 de la feuille de route)
- Précise : [ADR-0007](0007-frontend-nextjs.md) (Next.js), [ADR-0023](0023-page-de-recherche-retours-flux-composants-et-tests-de-bout-en-bout.md) (pages appelant l'API depuis le navigateur)

## Contexte

Jusqu'à S13, chaque page du site est une coquille statique qui appelle l'API depuis le navigateur (ADR-0023) : rien
ne s'affiche sans JavaScript. S14 ajoute `/personne/<id>` (identité, thèmes, chronologie filtrable), avec le critère
« temps de rendu serveur < 1 s ». Le profil est une page de lecture, qu'on ouvre depuis un lien et qu'on partage.

Le site est construit avec Next.js 16.4 et `cacheComponents`. Un essai jetable (non commité) a montré, sur cette
version :

- une page qui lit des données à la requête est envoyée **en flux** par défaut : une coquille, puis des scripts
  (`$RC`) qui placent le contenu. Sans JavaScript, le contenu arrive dans le HTML mais n'est pas à sa place ;
- avec `export const instant = false`, le serveur attend les données et envoie le HTML complet, dans l'ordre ;
- `notFound()` renvoie un document vide (`<html id="__next_error__">`) que seul JavaScript remplit.

⚠️ Ces trois points sont des observations sur la version installée, pas des garanties de la documentation : les
tests de bout en bout sans JavaScript les surveillent.

## Options envisagées

1. **Comme les autres pages** : coquille statique, appels depuis le navigateur. Rien de nouveau à exploiter, mais
   page vide sans JavaScript, trois allers-retours visibles, et le critère « rendu serveur » n'a pas de sens.
2. **Rendu par le serveur, en flux** (le comportement par défaut) : premier octet rapide, mais contenu mal placé
   sans JavaScript.
3. **Rendu par le serveur, bloquant** (`instant = false`) : HTML complet à l'arrivée ; le premier octet attend l'API
   (trois appels à la suite : la fiche, les thèmes, puis la chronologie, dont le filtre dépend des thèmes ;
   quelques millisecondes chacun sur la base de développement).

## Décision

**Option 3**, pour cette page seulement.

- Le serveur Next appelle l'API à l'adresse `API_INTERNAL_URL`, lue à l'exécution (`http://api:8000` dans
  `docker-compose.yml`) ; à défaut, l'adresse publique. Le navigateur n'appelle pas l'API pour afficher le profil.
- **L'état est dans l'adresse** : `theme`, `du`, `au`, `curseur`. Les thèmes et « page suivante » sont des liens, la
  période un formulaire `GET`. La page fonctionne sans JavaScript et toute vue filtrée se partage.
- **Personne inconnue ou API en panne** : la page rend son propre message (statut 200), parce que le « introuvable »
  du cadre ne s'affiche qu'avec JavaScript. Un thème dont la personne n'a jamais parlé est retiré du filtre.
- `noindex`, comme les pages de résultat ; le titre porte le nom de la personne, jamais ses paroles.
- La fiche de la personne est lue une fois par requête, pour le titre et pour la page (`cache()` de React).

## Conséquences

- Positives :
  - la page est lisible sans JavaScript (test de bout en bout dédié) et sa réponse arrive complète ;
  - critère « < 1 s » vérifiable : test de bout en bout (≈ 50 ms sur les fixtures), test du plan de la requête
    (index, aucun tri), et 3 à 6 ms par appel d'API pour la personne la plus présente de la base de développement
    (514 prises de parole, 1 084 passages) ;
  - aucune dépendance nouvelle.
- Négatives / dettes :
  - deux façons d'appeler l'API coexistent (navigateur et serveur) : `src/lib/paroles.ts` choisit l'adresse selon
    l'endroit où il s'exécute ;
  - le statut 200 pour une personne inconnue est faux au sens de HTTP ; sans effet sur l'indexation (`noindex`) ;
  - ⚠️ la pile Docker complète (`make up-full`) n'a pas pu être vérifiée sur la machine du mainteneur : le conteneur
    de l'API y est refusé par la base. `API_INTERNAL_URL: http://api:8000` n'est couvert que par un test de
    configuration ;
  - chaque vue interroge l'API : aucun cache. À revoir avec la charge réelle (S17).
- Suivi (conditions pour réviser cette décision) :
  - si une version de Next change le rendu bloquant ou rend `notFound()` lisible sans JavaScript, reprendre le
    statut 404 ;
  - à S16–S17, vérifier `API_INTERNAL_URL` dans la pile déployée.
