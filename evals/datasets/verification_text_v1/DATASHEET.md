# Fiche du jeu d'évaluation de la vérification des citations, verification_text_v1 (*datasheet*)

Modèle : Gebru et al., « Datasheets for Datasets ». Rempli le 17 décembre 2026, au moment d'écrire le jeu, avant le
code qu'il mesure (S21, ADR-0034 point 20).

## Motivation

- **Pourquoi ce jeu ?** Mesurer la vérification automatique d'une contribution : les mots proposés comme citation
  d'une personne sont-ils, tels quels, ses mots sur la page donnée en source ? La vérification répond `pass`
  (publiable), `review` (un humain doit regarder), `fail` (contredit : absent d'une page lue en entier) ou `error`
  (la page ne peut pas être lue). La mesure qui compte le plus est le **taux de faux positifs** : des mots qui ne
  sont pas ceux de la personne, tels quels, et qui passeraient quand même.
- **Qui l'a créé ?** Le projet, sans financement. Les pages et les cas ont été écrits par des agents (Claude) à
  partir d'une description des catégories, **sans voir le code de vérification**, qui n'existait pas encore ; chaque
  lot a été relu par un autre agent, qui a corrigé les cas hors de leur définition.

## Composition

- **Pages** (`pages/<id>.html` et `pages/<id>.json`) : 33 pages **entièrement inventées**, en français, de sites
  fictifs (domaines en `.example`) : 6 articles de presse, 2 articles réservés aux abonnés, 2 brèves, 2 murs de
  cookies, 2 coquilles d'application JavaScript, 2 pages anti-robot, 2 entretiens questions-réponses, 2 tribunes,
  2 directs, 3 textes officiels (discours, conférences de presse), 2 comptes rendus de séance d'une assemblée fictive,
  6 tweets (le code HTML qu'oEmbed renvoie pour un tweet). Les pages ressemblent à de vraies pages : menu, bandeau de
  cookies, commentaires de lecteurs, publications intégrées, exergues, données JSON-LD.
- **Cas** : 288 cas écrits à la main, chacun avec une **catégorie**, qui fixe le résultat attendu et son rôle dans la
  mesure (table `CATEGORIES` de `backend/src/paroles/domain/eval_verification.py`) :
  - les mots de la personne, tels quels, sous une forme acceptée (phrase entière entre guillemets, citation entière,
    plusieurs phrases d'une même citation, exergue, texte officiel, tweet…) : doivent passer ;
  - les mots de la personne sous une autre forme (incise retirée, phrase coupée, réponse d'entretien sans guillemets,
    tribune, ellipse, trop court, coquille) : vont en relecture ;
  - ce qui n'est pas ses mots tels quels (incise gardée, coupe qui inverse le sens, texte du journaliste, question,
    commentaire, publication intégrée, paraphrase, phrase absente) : ne doivent jamais passer ;
  - deux **limites connues** d'une vérification mot pour mot : la phrase d'un autre orateur, une traduction entre
    guillemets. Mesurées, jamais comptées dans les seuils ;
  - les pages qu'on ne peut pas lire, ou en partie seulement (abonnés, brève, mur de cookies, coquille, anti-robot).
- **Cas générés** : `paroles eval verification-split` ajoute, pour chaque cas « doit passer » d'une page lue en entier,
  jusqu'à quatre variantes qui changent le sens : un mot intérieur remplacé (jamais par une simple coquille), une
  négation ajoutée ou retirée, un nombre changé, un mot intérieur retiré. Aucune n'est une suite de mots de la page.
  Version du générateur : `mutations/1` (dans `LOCK.json`).
- **Moitiés** : `dev.jsonl` et `test.jsonl` (**verrouillée**), une page par ligne avec son code HTML et ses cas. Une
  page est entière d'un seul côté ; chaque sorte de page et chaque catégorie est des deux côtés. `LOCK.json` garde
  l'empreinte de `test.jsonl` et les pages de chaque moitié.
- **Personnes** : toutes inventées (Solène Vartigny, Inès Dalmazure, Nadia Oudinval…). Aucune personne réelle, aucun
  parti, journal ou entreprise réels ; un test vérifie qu'aucune personne du registre n'est nommée. Les seules
  adresses réelles sont celles du format oEmbed (twitter.com, t.co, platform.twitter.com), avec des comptes et des
  numéros inventés. Aucune donnée personnelle.

## Collecte

- **Écriture** : six lots écrits en parallèle (articles, pages partielles, entretiens-tribunes-directs, textes
  officiels et comptes rendus, tweets), chacun relu par un second agent qui avait la même description et la consigne
  de corriger les cas hors définition. Un vérificateur commun refusait un cas dont les mots étaient (ou n'étaient pas)
  une suite de mots de la page, contrairement à sa catégorie, et une page trop courte pour sa sorte.
- **Aucun système évalué n'a choisi les cas** : le code de vérification a été écrit ensuite, à partir des seuls tests
  unitaires, sans lire les pages.

## Usages

- **Prévus** : `paroles eval verification` sur `dev` pour régler la vérification ; une seule mesure sur `test`, dont
  le résultat est conservé dans `evals/results/` (critère d'acceptation de S21). Seuils dans
  `evals/thresholds.yaml` : taux de faux positifs au plus 0,01, rappel des vraies citations « dans le périmètre » au
  moins 0,90.
- **À éviter** :
  - régler quoi que ce soit sur `test`, ou lire ses pages pour corriger un défaut ;
  - y voir la mesure sur de vraies pages : les pages sont synthétiques, la mesure réelle vient avec S08b.

## Distribution et licence

- Publié dans le dépôt, sous `evals/datasets/verification_text_v1/`. Textes inventés pour le projet, sous
  **CC BY-SA 4.0** (ADR-0008).

## Maintenance

- La moitié `test` ne change jamais. Les moitiés sont produites une fois par le découpage : une page corrigée (même de
  `dev`), un cas ajouté ou un générateur modifié font un nouveau jeu (`verification_text_v2`).
