# 0042. Refonte éditoriale : la recherche pour accueil, un annuaire des personnes couvertes, une police servie par le site (S36)

- Statut : proposed
- Date : 2026-12-25
- Décideur(s) : mainteneur (choix de l'étape S36, sur une maquette)
- Précise : [ADR-0010](0010-resultat-avec-synthese-et-conclusion.md) (colonnes et conclusion), [ADR-0023](0023-page-de-recherche-retours-flux-composants-et-tests-de-bout-en-bout.md) (composants maison), [ADR-0028](0028-observabilite-couts-et-securite.md) (politique de sécurité du contenu)

## Contexte

Avant S36, l'accueil ne contenait qu'un bouton vers le formulaire ; un profil ne s'atteignait qu'en tapant un nom ; sur un
résultat, chaque passage portait jusqu'à quatre boutons et plusieurs étiquettes autour des mots ; sur un téléphone, la
colonne « Contre » venait après tous les passages « Pour ». Contraintes : les deux colonnes et la conclusion calculée par
l'API (ADR-0010), les textes dans `fr.ts`, aucun style écrit dans la page et rien qui vienne d'un autre site (ADR-0028).

## Options envisagées

**D1. Étendue**
1. **Nouveau style partout, nouvelle disposition des seules pages de lecture** (accueil, annuaire, résultat, profil, prise
   de parole) : ce que voit un lecteur change ; les pages de contribution, de compte et de modération gardent leur parcours.
2. Le style seul : les défauts ci-dessus restent.
3. Toutes les pages : beaucoup plus long, pour des écrans que peu de personnes voient.

**D2. Accueil**
1. **Le formulaire de recherche**, des exemples d'hypothèses et les personnes les plus couvertes.
2. La recherche et un fil des derniers propos : une route de plus, et un fil dominé par le dernier import.
3. L'annuaire d'abord : un clic de plus avant la recherche.

**D3. Résultat** (S36b)
1. **Une barre, puis deux colonnes légères**, et un choix Pour/Contre sur un téléphone.
2. Une seule chronologie : elle supprime les deux colonnes, donc contredit ADR-0010.

**D4. Police**
1. **Newsreader, un fichier du dépôt** (sous-ensemble latin, 132 Ko, SIL OFL 1.1) chargé par `next/font/local`.
2. `next/font/google` : le même fichier, mais téléchargé à chaque construction (CI et image Docker dépendent d'un tiers).
3. Les polices du système : rien à charger, mais un rendu différent sur chaque machine et pas d'identité.

**D5. Qui est couvert**
1. **Une route `GET /v1/persons/covered`** : les personnes actives dont la recherche par défaut trouve quelque chose.
2. Rendre `q` facultatif sur `GET /v1/persons` : une même route pour deux sens (chercher un nom, lister), et des personnes
   sans aucun propos dans la liste.

## Décision

D1.1, D2.1, D3.1, D4.1 et D5.1.

- **Couleurs** : encre sur papier, un seul accent, une couleur pour chaque côté d'un résultat (`for`, `against`) ; un mot
  dit toujours de quel côté on est, la couleur ne le dit jamais seule. `tests/unit/theme.test.ts` lit `globals.css` et
  vérifie chaque paire de couleurs, en clair et en sombre (4,5 pour un texte, 3 pour le bord d'un champ).
- **Accueil** : le formulaire est dans la page envoyée ; les six personnes arrivent ensuite, et manquent sans bruit si l'API
  ne répond pas. Un exemple remplit l'hypothèse sans lancer la recherche. `/recherche` redirige vers `/` (307) avec sa
  personne (`?personne=`) ; un résultat garde son adresse.
- **Annuaire** : `/personnes`, rendu par le serveur, lisible sans JavaScript ; 200 personnes au plus, et la page dit combien
  il en manque. Le compte est celui du profil (même règle, `_LISTED`).
- **Résultat** : l'hypothèse, puis la conclusion et sa barre. La barre dessine le pourcentage de l'API, « pour » à gauche ; elle
  est en SVG (la politique de sécurité refuse une largeur dans un attribut `style`) et cachée aux lecteurs d'écran, qui ont
  les mêmes chiffres en toutes lettres.
- **Carte d'un passage** : les mots d'abord ; toujours visibles, sans clic : la date, la source, le moment d'un enregistrement,
  la vérification, le contributeur et les réserves (« Propos rapportés »…). Derrière « Plus » : le contexte, la prise de
  parole, le retour sur le classement, le signalement, puis le type, l'éditeur et la licence de la source et la confiance du
  classement. Le panneau reste dans la page une fois fermé : rien de saisi n'est perdu.
- **Téléphone** (moins de 768 px) : deux boutons montrent un côté à la fois, chacun avec son compte ; les deux colonnes
  restent dans la page, et un lien vers un passage du côté caché montre ce côté.
- **Prise de parole et profil** : la source et la vérification à côté des mots ; les thèmes et la période à côté de la
  chronologie (à partir de 1 024 px).
- **Méthode** : l'avis sur la méthode reste en haut de chaque page (S12).
- **Aucune dépendance** ni migration ; shadcn/ui reste écarté (ADR-0023).

## Conséquences

- Positives : une recherche commence à la première page ; on voit qui est couvert ; le contraste est tenu par un test, plus
  par un commentaire.
- Négatives / dettes : la route compte les prises de parole à chaque visite de l'accueil. Mesure du 25 décembre 2026 sur la
  base de développement (14 152 prises de parole, 20 personnes) : 11 ms, par un index seul ; ⚠️ non mesuré à plus grande
  échelle. Une lettre hors du sous-ensemble latin (« ć ») s'affiche dans une police du système. L'annuaire n'a pas de pages.
  Le contexte d'un passage est à deux clics au lieu d'un.
- Suivi (conditions pour réviser cette décision) : garder le compte en mémoire quelques minutes si la requête dépasse
  50 ms ; paginer l'annuaire au-delà de 200 personnes.
