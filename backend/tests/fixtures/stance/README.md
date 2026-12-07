# Fixtures : classification de la position (jeu « smoke »)

Petit jeu de cas pour vérifier, sans appel réseau, que le classifieur de position de l'étape S10 fonctionne de bout en
bout (prompt, schéma de réponse, preuve retrouvée dans le passage, métriques). Ce n'est pas la mesure de la qualité :
celle-ci vient du jeu d'évaluation annoté (`evals/datasets/v1`, étape S08b).

- **Origine** : texte **synthétique** rédigé pour le projet (7 décembre 2026). « L'orateur » et les orateurs du contexte
  (« Le président de séance », « Une oratrice de l'opposition ») sont fictifs ; aucun texte n'est le propos d'une
  personne réelle ni la reprise d'un discours réel, et aucun nom de personne n'y figure. Un test vérifie qu'aucune
  personne du registre (`data/registry/persons.yaml`) n'y est nommée.
- **Licence** : celle du code du dépôt.
- **`smoke.jsonl`** : 30 lignes `{"case_id", "hypothesis_id", "hypothesis", "passage", "context_before",
  "context_after", "gold", "gold_flags"}`, 5 passages pour chacune de 6 hypothèses (cantine gratuite, éoliennes en mer,
  110 km/h sur autoroute, portables au collège, installation des jeunes médecins, heure d'été). Ces sujets diffèrent
  de ceux des exemples du prompt (`adapters/ml/prompts/stance_v1.md`), qu'un test empêche de recopier.
  - `gold` : 8 `supports`, 9 `contradicts`, 6 `nuanced`, 7 `off_topic`. Les `off_topic` sont surtout des négatifs
    difficiles : ils emploient un mot du sujet (collège, maison de santé, horaires) sans en traiter, ou en parlent
    sans prendre position.
  - `gold_flags` : deux cas pour chacun des drapeaux `reported_speech`, `irony_suspected`, `conditional`, `question`,
    `negation_scope` et `needs_context` (inclassable sans le contexte, drapeau d'annotation que le modèle ne rend pas).
  - `context_before` / `context_after` : les passages voisins, vides le plus souvent. Un passage d'un autre orateur
    commence par le nom de son orateur, comme dans le prompt.
- Les étiquettes suivent `evals/annotation/GUIDE.md`. La cassette de ces 30 cas (`tests/cassettes/stance/`) est
  enregistrée une fois avec la configuration de production, puis rejouée en CI sans clé.
