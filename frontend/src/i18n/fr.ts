// Every user-facing string lives here (French UI). Everything shown rests on sourced quotes
// (ADR-0010).
export const fr = {
  app: {
    name: "paroles",
    tagline:
      "Des passages de prises de parole publiques, présentés avec leur source, pour confronter une hypothèse aux textes.",
    skipToContent: "Aller au contenu",
  },
  months: [
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
  ],
  firstDay: "1er",
  colon: "\u00a0: ",
  separator: " · ",
  nav: {
    label: "Navigation principale",
    persons: "Personnes",
    contribute: "Contribuer",
    importBatch: "Importer un jeu",
    methodology: "Méthodologie",
  },
  footer: {
    label: "Informations sur le site",
    methodology: "Méthodologie",
  },
  home: {
    title: "Qu’ont-ils vraiment dit\u00a0?",
    intro:
      "Choisissez une personne, écrivez une hypothèse, puis lisez ses propos pour et contre, chacun avec sa source.",
    persons: "Personnes couvertes",
    allPersons: (total: number) =>
      total === 1 ? "Voir la personne couverte" : `Voir les ${total} personnes`,
  },
  // The directory (S36).
  persons: {
    title: "Personnes couvertes",
    intro:
      "Les personnes dont le site contient au moins une prise de parole, en commençant par celles qui en ont le plus.",
    statements: (count: number) =>
      count === 1 ? "1 prise de parole" : `${count.toLocaleString("fr-FR")} prises de parole`,
    cut: (listed: number, total: number) =>
      `Les ${listed} premières sur ${total}. Pour une autre, cherchez son nom depuis l’accueil.`,
    empty: "Aucune prise de parole n’est publiée pour le moment.",
    error: "La liste n’a pas pu être chargée. Vérifiez votre connexion, puis rechargez la page.",
    propose: "Proposer une personne",
  },
  banner: {
    label: "Méthode",
    text: "Les passages sont des propos publics cités mot pour mot, avec leur source. Leur classement « pour » ou « contre » est automatique et peut se tromper.",
    link: "Lire la méthodologie",
  },
  methodology: {
    title: "Méthodologie",
    backHome: "Retour à l’accueil",
    live: {
      title: "Méthode en service",
      intro:
        "Les modèles et les réglages utilisés en ce moment par la recherche. Chaque résultat garde la version de la méthode qui l’a produit.",
      loading: "Chargement de la méthode en service…",
      error: "La méthode en service n’a pas pu être chargée.",
      unavailable: "La recherche par hypothèse n’est pas disponible sur ce serveur.",
      version: "Version de la méthode",
      retrieval: "Recherche des passages",
      embedder: "Modèle de vecteurs",
      reranker: "Reclassement des passages",
      passages: "Passages examinés par recherche",
      minWords: "Longueur minimale d’une prise de parole",
      words: (count: number) => `${count} mots`,
      stance: "Classement des passages",
      minConfidence: "Seuil de confiance du classement",
      conclusion: "Formule de la conclusion",
      conclusionMinimum: "Passages « pour » ou « contre » requis pour conclure",
      summary: "Rédaction de la synthèse",
      system: (engine: string, version: string, prompt: string) =>
        `${version} (${engine}), consigne ${prompt}`,
      nli: (version: string, thresholds: string) =>
        `${version} (modèle NLI, sur le serveur), seuils ${thresholds}`,
      none: "aucun",
    },
  },
  search: {
    personLabel: "Personne",
    personHint: "Tapez au moins deux lettres de son nom.",
    personPlaceholder: "Nom de la personne",
    personLoading: "Recherche en cours…",
    personNone: "Aucune personne trouvée.",
    personError: "La recherche de personnes a échoué. Réessayez.",
    personOption: (name: string, party: string) => `${name} — ${party}`,
    personCount: (count: number) =>
      count === 1 ? "1 personne trouvée." : `${count} personnes trouvées.`,
    hypothesisLabel: "Hypothèse",
    hypothesisHint: (min: number, max: number) =>
      `Une phrase affirmative, de ${min} à ${max} caractères.`,
    hypothesisCount: (count: number, max: number) => `${count} / ${max} caractères`,
    examplesLabel: "Exemples d’hypothèses",
    examples: [
      "Il faut repousser l’âge de départ à la retraite.",
      "Il faut construire de nouveaux réacteurs nucléaires.",
      "Il faut augmenter le salaire minimum.",
    ],
    includeUnverifiable: "Inclure les contributions non vérifiées",
    includeUnverifiableHint:
      "Des propos ajoutés par des contributeurs dont la source n’a pas pu être vérifiée automatiquement. Chacun est signalé comme non vérifiable.",
    submit: "Chercher les passages",
    submitting: "Recherche en cours…",
    errors: {
      person: "Choisissez une personne dans la liste.",
      hypothesis: (min: number, max: number) =>
        `L’hypothèse doit compter de ${min} à ${max} caractères.`,
      invalid:
        "Cette hypothèse n’a pas pu être lue. Vérifiez sa longueur et retirez les caractères invisibles.",
      personGone: "Cette personne n’est plus disponible. Choisissez-en une autre.",
      rateLimited: (minutes: number) =>
        minutes <= 1
          ? "Trop de recherches. Réessayez dans une minute."
          : `Trop de recherches. Réessayez dans ${minutes} minutes.`,
      unavailable: "La recherche n’est pas disponible pour le moment. Réessayez plus tard.",
      network: "Le service ne répond pas. Vérifiez votre connexion, puis réessayez.",
    },
  },
  result: {
    title: "Résultat d’une recherche",
    hypothesisLabel: "Hypothèse testée",
    personLabel: "Personne",
    personUnknown: "Personne inconnue",
    personLoading: "…",
    hypothesisQuoted: (hypothesis: string) => `«\u00a0${hypothesis}\u00a0»`,
    loading: "Chargement de la recherche…",
    newSearch: "Nouvelle recherche",
    progress: (classified: number, total: number) => `${classified} passages classés sur ${total}…`,
    progressDone: (total: number) =>
      total === 1 ? "1 passage examiné." : `${total} passages examinés.`,
    notFound:
      "Cette recherche est introuvable ou a expiré. Les recherches sont conservées douze mois.",
    methodChanged:
      "La méthode de recherche a changé depuis cette recherche. Voici le résultat tel qu’il a été enregistré ; relancez la recherche pour un résultat à jour.",
    rateLimited: (minutes: number) =>
      minutes <= 1
        ? "Trop de recherches : le classement reprendra dans une minute. Rechargez alors la page."
        : `Trop de recherches : le classement pourra reprendre dans ${minutes} minutes. Rechargez alors la page.`,
    unavailable: "La recherche n’est pas disponible pour le moment. Réessayez plus tard.",
    streamErrors: {
      classifier_refused:
        "Le classement automatique s’est arrêté : le service de classement refuse les demandes. Les passages déjà classés restent affichés.",
      internal:
        "Le classement s’est interrompu à cause d’une erreur. Les passages déjà classés restent affichés ; rechargez la page pour reprendre.",
      connection:
        "La connexion s’est interrompue pendant le classement. Les passages déjà reçus restent affichés ; rechargez la page pour reprendre.",
    },
  },
  columns: {
    supports: "Pour",
    contradicts: "Contre",
    nuanced: "Nuancé",
    unclassified: "Non classés",
    empty: "Aucun passage trouvé dans les sources couvertes",
    count: (count: number) => (count === 1 ? "1 passage" : `${count} passages`),
    // The two buttons of a phone, which shows one side at a time (S36).
    switchLabel: "Passages affichés",
    side: (name: string, count: number) => `${name} (${count})`,
    help: {
      supports: "Passages qui vont dans le sens de l’hypothèse.",
      contradicts: "Passages qui vont à l’encontre de l’hypothèse.",
      nuanced: "Passages qui portent sur l’hypothèse sans la soutenir ni la contredire nettement.",
      unclassified: "Passages trouvés, mais sans classement.",
    },
  },
  passage: {
    heading: (rank: number) => `Passage n°\u00a0${rank}`,
    dateUnknown: "date inconnue",
    evidenceLabel: "Extrait retenu pour le classement",
    source: "Source",
    sourceLicense: (license: string) => `licence ${license}`,
    sourceKinds: {
      speech_text: "Texte de discours",
      parliament_record: "Compte rendu parlementaire",
      audio: "Enregistrement audio",
      video: "Enregistrement vidéo",
      press_article: "Article de presse",
      social_post: "Publication sur un réseau social",
    },
    // A social post at the address of a tweet on X (ADR-0034 point 14).
    tweet: "Tweet",
    verification: {
      official: "Source officielle",
      auto_verified: "Citation vérifiée automatiquement",
      quote_found_unrated_source: "Citation retrouvée, source non évaluée",
      unverifiable: "Non vérifiable",
      human_verified: "Vérifiée par un relecteur",
      sample_checked: "Vérifiée sur un échantillon",
      pending: "Vérification en attente",
      rejected: "Rejetée",
    },
    verificationLabel: "Vérification",
    community: (handle: string | null) =>
      handle === null ? "Contribution de la communauté" : `Contribution de @${handle}`,
    confidence: (percent: string) => `Confiance du classement : ${percent}`,
    flagsLabel: "À noter",
    flags: {
      reported_speech: "Propos rapportés",
      irony_suspected: "Ironie possible",
      conditional: "Au conditionnel",
      question: "Question",
      negation_scope: "Négation à lire avec attention",
    },
    unclassified: {
      budget: "Non classé : le budget mensuel de classement est atteint.",
      error: "Non classé : le classement automatique a échoué pour ce passage.",
      unavailable: "Non classé : le classement automatique n’est pas disponible.",
      pending: "En attente de classement…",
    },
    // What a card keeps behind one button (S36).
    more: "Plus",
    moreLabel: (rank: number) => `Plus d’actions sur le passage n°\u00a0${rank}`,
    less: "Moins",
    lessLabel: (rank: number) => `Moins d’actions sur le passage n°\u00a0${rank}`,
    statementLink: "Voir la prise de parole",
    statementLinkLabel: (rank: number) => `Voir la prise de parole du passage n°\u00a0${rank}`,
    report: "Signaler",
    reportLabel: (rank: number) => `Signaler le passage n°\u00a0${rank}`,
  },
  // The moment of words in an audio or a video (S22): written, and a link that opens the
  // recording there when its host allows it.
  recording: {
    moment: "Moment",
    range: (start: string, end: string) => `${start} – ${end}`,
    openAt: (start: string) => `Ouvrir l’enregistrement à ${start}`,
  },
  context: {
    show: "Voir le contexte",
    hide: "Masquer le contexte",
    showLabel: (rank: number) => `Voir le contexte du passage n°\u00a0${rank}`,
    loading: "Chargement du contexte…",
    error: "Le contexte n’a pas pu être chargé.",
    before: "Juste avant",
    after: "Juste après",
    none: "Aucun propos avant ni après dans la source.",
    speaker: (name: string) => `${name} :`,
  },
  feedback: {
    open: "Ce classement me semble faux",
    openLabel: (rank: number) => `Ce classement me semble faux (passage n°\u00a0${rank})`,
    legend: "Selon vous, ce passage est plutôt :",
    labels: {
      supports: "Pour l’hypothèse",
      contradicts: "Contre l’hypothèse",
      nuanced: "Nuancé",
      off_topic: "Hors sujet",
    },
    commentLabel: "Commentaire (facultatif)",
    commentHint: (max: number) =>
      `${max} caractères au plus. N’y mettez aucune donnée personnelle : il est lu par l’équipe de modération, conservé douze mois au plus, effacé aussitôt s’il reste sans suite, et n’est jamais publié.`,
    submit: "Envoyer",
    sending: "Envoi…",
    cancel: "Annuler",
    sent: "Merci : votre retour est enregistré. Il servira à mesurer et à corriger le classement.",
    errors: {
      choose: "Choisissez le classement qui vous semble juste.",
      full: "Ce classement a déjà reçu de nombreux retours ; le vôtre n’a pas été enregistré.",
      gone: "Ce classement n’existe plus ; rechargez la page.",
      invalid:
        "Ce commentaire n’a pas pu être lu. Raccourcissez-le ou retirez les caractères invisibles.",
      other: "Votre retour n’a pas pu être envoyé. Réessayez.",
    },
  },
  conclusion: {
    title: "Conclusion",
    pending: "La conclusion s’affichera quand tous les passages seront classés.",
    none: "Trop peu de passages « pour » ou « contre » pour conclure.",
    majority: {
      supports: (percent: string) => `${percent} pour`,
      contradicts: (percent: string) => `${percent} contre`,
    },
    tie: (percent: string) => `${percent} : autant de passages pour que contre`,
    share: (count: number, total: number) => `${count} passages sur ${total}`,
    sides: "Passages de chaque côté",
    side: (name: string, count: number) => `${name}\u00a0: ${count}`,
    nuanced: (count: number) =>
      count === 1
        ? "Et 1 passage nuancé, qui ne compte pas dans le pourcentage."
        : `Et ${count} passages nuancés, qui ne comptent pas dans le pourcentage.`,
    computed: "Calculée à partir des étiquettes des passages affichés, sans modèle de langage.",
    formulaLink: "Voir la formule",
  },
  summary: {
    title: "Synthèse",
    generated:
      "Rédigée automatiquement à partir des seuls passages affichés ; chaque phrase renvoie aux passages sur lesquels elle repose.",
    pending: "La synthèse s’affichera après le classement des passages.",
    reference: (rank: number) => `Passage n°\u00a0${rank}`,
    referenceMark: (rank: number) => `[${rank}]`,
    reasons: {
      no_passages: "Pas de synthèse : aucun passage ne porte sur l’hypothèse.",
      budget: "Pas de synthèse : le budget mensuel est atteint.",
      invalid: "Pas de synthèse : le texte généré n’a pas passé les contrôles de citation.",
      error: "Pas de synthèse : la rédaction automatique a échoué.",
      outdated: "Pas de synthèse : un passage qu’elle citait n’est plus affiché.",
      unavailable: "Pas de synthèse : la rédaction automatique n’est pas disponible.",
    },
    none: "Pas de synthèse pour cette recherche.",
  },
  stats: {
    title: "Ce qui a été examiné",
    examined: (count: number) => (count === 1 ? "1 passage examiné" : `${count} passages examinés`),
    offTopic: (count: number) =>
      count === 1 ? "1 jugé hors sujet (non affiché)" : `${count} jugés hors sujet (non affichés)`,
    unclassified: {
      budget: (count: number) => `${count} non classés (budget mensuel atteint)`,
      error: (count: number) => `${count} non classés (échec du classement)`,
      unavailable: (count: number) => `${count} non classés (classement indisponible)`,
      pending: (count: number) => `${count} en attente de classement`,
    },
    missing: (count: number) =>
      count === 1
        ? "1 passage de cette recherche n’est plus affiché (masqué ou redécoupé depuis)"
        : `${count} passages de cette recherche ne sont plus affichés (masqués ou redécoupés depuis)`,
    methodVersion: "Version de la méthode",
    methodLink: "Ce que cette version recouvre",
  },
  statement: {
    title: "Prise de parole",
    heading: (name: string) => `Prise de parole de ${name}`,
    // The same heading, written around the name when it is a link to the person's profile.
    headingBefore: "Prise de parole de ",
    loading: "Chargement de la prise de parole…",
    notFound: "Cette prise de parole n’existe pas ou n’est plus publique.",
    error:
      "La prise de parole n’a pas pu être chargée. Vérifiez votre connexion, puis rechargez la page.",
    backToSearch: "Tester une hypothèse",
    date: "Date des propos",
    textTitle: "Propos",
    contextTitle: "Contexte dans la source",
    sourceTitle: "Source",
    sourceLink: "Voir la source d’origine",
    tweetLink: "Voir le tweet sur X",
    source: {
      kind: "Type",
      publisher: "Éditeur",
      title: "Titre",
      published: "Date de publication",
      license: "Licence",
      record: "Repère dans la source",
    },
    archivesTitle: "Copies archivées",
    archive: (day: string | null) =>
      day === null ? "Copie de la Wayback Machine" : `Copie de la Wayback Machine du ${day}`,
    noArchive: "Aucune copie archivée pour l’instant.",
    verificationTitle: "Vérification",
    verificationHelp: {
      official:
        "Le propos vient du document officiel d’une institution (compte rendu d’une assemblée, texte publié par une administration).",
      auto_verified:
        "La citation a été retrouvée automatiquement dans la source ; la source est archivée et son éditeur est connu.",
      quote_found_unrated_source:
        "La citation a été retrouvée automatiquement dans la source, mais son éditeur n’est pas évalué.",
      unverifiable:
        "La source n’a pas pu être lue automatiquement. Ce propos est écarté de la recherche, sauf demande explicite.",
      human_verified: "Une personne a comparé le propos à sa source.",
      sample_checked:
        "Ce propos vient d’un jeu de données apporté par un contributeur. Une personne de l’équipe a accepté le jeu entier après la vérification automatique d’un échantillon tiré au hasard : ce propos n’a pas été comparé à sa source un par un.",
      pending: "La vérification de ce propos n’est pas terminée.",
      rejected: "Le contrôle de la source a rejeté ce propos.",
    },
    layer: {
      curated: "Propos collecté par nos imports.",
      community: "Propos ajouté par un contributeur.",
    },
    contributor: {
      bot: (handle: string) => `Ajouté par le robot d’import ${handle}.`,
      human: (handle: string) => `Ajouté par @${handle}.`,
      // The same sentence, around the link to the profile of the handle.
      humanBefore: "Ajouté par ",
      humanAfter: ".",
    },
    historyTitle: "Historique des versions",
    historyLoading: "Chargement de l’historique…",
    historyError: "L’historique n’a pas pu être chargé.",
    repliesTitle: "Réponse à ces propos",
    repliesNote:
      "Texte publié au titre du droit de réponse. Ce n’est pas une citation tirée de la source.",
    replyBy: {
      person: "Réponse de la personne à qui ces propos sont attribués",
      representative:
        "Réponse transmise par une personne qui représente celle à qui ces propos sont attribués",
    },
    replyPublished: ", publiée le ",
    actionsLabel: "Demandes",
    reply: "Droit de réponse",
    report: "Signaler",
  },
  profile: {
    title: (name: string) => `Profil de ${name}`,
    fallbackTitle: "Profil d’une personne",
    notFound: "Cette personne n’existe pas ou n’est pas publiée sur ce site.",
    error: "Le profil n’a pas pu être chargé. Vérifiez votre connexion, puis rechargez la page.",
    backToSearch: "Tester une hypothèse",
    party: (label: string) => `Parti actuel\u00a0: ${label}`,
    affiliations: "Partis et fonctions",
    period: (start: string | null, end: string | null) =>
      start === null && end === null
        ? ""
        : start === null
          ? ` (jusqu’à ${end})`
          : end === null
            ? ` (depuis ${start})`
            : ` (${start} – ${end})`,
    wikidata: "Fiche Wikidata",
    xAccounts: {
      title: "Comptes sur X",
      handle: (handle: string) => `@${handle}`,
      unchecked: " (d’après Wikidata, non vérifié par nos soins)",
      help: "Seuls les tweets d’un compte vérifié par nos soins peuvent être publiés sans relecture.",
      method: "Comment les tweets sont vérifiés",
    },
    identitySource: "Identité, partis et fonctions\u00a0: Wikidata.",
    coverage: (statements: number, passages: number, first: string | null, last: string | null) => {
      const count =
        statements === 1 ? "1 prise de parole indexée" : `${statements} prises de parole indexées`;
      const cut = passages === 1 ? "1 passage" : `${passages} passages`;
      const period =
        first === null || last === null
          ? ""
          : first === last
            ? `, ${first}`
            : `, de ${first} à ${last}`;
      return `${count} (${cut})${period}.`;
    },
    coverageHelp:
      "Ce profil ne montre que les prises de parole présentes dans notre corpus, pas tout ce que la personne a dit.",
    noCoverage: "Aucune prise de parole de cette personne n’est indexée pour le moment.",
    search: "Tester une hypothèse sur cette personne",
    topics: {
      title: "Thèmes abordés",
      count: (passages: number) => (passages === 1 ? "(1 passage)" : `(${passages} passages)`),
      automatic: "Les thèmes sont attribués automatiquement aux passages et peuvent être inexacts.",
      method: "Comment les thèmes sont attribués",
      definition: (label: string, definition: string) => `${label}\u00a0: ${definition}`,
      all: "Tous les thèmes",
      none: "Aucun thème n’est attribué aux passages de cette personne pour le moment.",
    },
    filters: {
      title: "Période",
      from: "Du",
      to: "Au",
      submit: "Filtrer",
      reset: "Effacer les filtres",
    },
    timeline: {
      title: "Chronologie des prises de parole",
      undated: "Date inconnue",
      cut: "[…]",
      read: "Lire la prise de parole",
      next: "Page suivante",
      first: "Revenir au début",
      empty: "Aucune prise de parole à afficher.",
      emptyFiltered: "Aucune prise de parole ne correspond à ces filtres.",
      error: "Cette page de la chronologie n’a pas pu être chargée.",
    },
  },
  history: {
    version: (number: number) => `Version n°\u00a0${number}`,
    created: "Création",
    changed: "Modification",
    author: {
      bot: (handle: string) => `par le robot d’import ${handle}`,
      human: (handle: string) => `par @${handle}`,
      moderation: "par la modération",
    },
    reason: "Motif",
    textChanged: "Texte modifié",
    inserted: "ajouté",
    deleted: "supprimé",
    fields: {
      spoken_date: "Date des propos",
      verification_level: "Vérification",
      language: "Langue",
    },
    arrow: " → ",
    technical:
      "Modification technique : ni le texte, ni la date, ni le niveau de vérification n’ont changé.",
    withheld:
      "Le détail de cette version n’est pas public : la prise de parole n’était pas publiée à ce moment-là.",
  },
  reply: {
    title: "Droit de réponse",
    intro:
      "Des propos vous sont attribués sur ce site, ou vous représentez la personne à qui ils le sont : vous pouvez demander la publication d’une réponse. Une personne de l’équipe vérifie qui fait la demande avant toute publication.",
    procedure: "Comment une réponse est publiée",
    privacy: "Ce que le site enregistre quand vous demandez un droit de réponse",
    target: "Vous demandez un droit de réponse à une prise de parole.",
    targetLink: "Relire cette prise de parole",
    noTarget:
      "Aucune prise de parole n’est indiquée. Ouvrez la page de la prise de parole concernée, puis suivez son lien « Droit de réponse ».",
    start: "Tester une hypothèse",
    required: "Tous les champs sont obligatoires.",
    nameLabel: "Votre nom",
    capacityLegend: "Vous êtes",
    capacities: {
      person: "La personne à qui ces propos sont attribués",
      representative: "Une personne qui la représente",
    },
    emailLabel: "Votre adresse électronique",
    emailHint:
      "Elle sert à vous répondre et à vérifier qui fait la demande. Elle n’est jamais publiée.",
    textLabel: "Votre réponse",
    textHint: (max: number) =>
      `${max} caractères au plus. Une fois publiée, la réponse est affichée sur la page de la prise de parole, à part des propos cités.`,
    submit: "Envoyer la demande",
    sending: "Envoi…",
    sent: "Votre demande est enregistrée. Avant toute publication, une personne de l’équipe vérifie qui la fait.",
    acknowledged: "Un accusé de réception vient d’être envoyé à votre adresse.",
    acknowledgedLater:
      "L’accusé de réception n’a pas pu être envoyé, mais votre demande est bien enregistrée. Conservez cette référence.",
    errors: {
      name: "Indiquez votre nom.",
      capacity: "Indiquez si ces propos vous sont attribués ou si vous représentez la personne.",
      email: "Indiquez votre adresse électronique.",
      text: (max: number) => `Écrivez votre réponse, en ${max} caractères au plus.`,
      invalid:
        "Cette demande n’a pas pu être lue. Vérifiez l’adresse électronique et la longueur de la réponse, et retirez les caractères invisibles.",
      gone: "Cette prise de parole n’existe pas ou n’est plus publique.",
      limited: (minutes: number) =>
        minutes <= 1
          ? "Trop de demandes envoyées depuis votre connexion. Réessayez dans une minute."
          : `Trop de demandes envoyées depuis votre connexion. Réessayez dans ${minutes} minutes.`,
      unavailable:
        "Les demandes de droit de réponse ne sont pas disponibles sur ce serveur pour le moment.",
      other: "Votre demande n’a pas pu être envoyée. Vérifiez votre connexion, puis réessayez.",
    },
  },
  legal: {
    // The title of each page, which is also the title of its document (docs/legal/pages).
    titles: {
      "mentions-legales": "Mentions légales",
      confidentialite: "Confidentialité",
      cgu: "Conditions d’utilisation",
      "contact-dsa": "Signalements et point de contact",
    },
    backHome: "Retour à l’accueil",
    // In a legal page, what the configuration of the site does not give yet.
    missing: "[à compléter]",
  },
  // What the report and the request for a right of reply share.
  intake: {
    reference: "Référence",
    // Shown by the browser itself when it runs no script: the forms are made in the browser.
    noScript:
      "Ce formulaire a besoin de JavaScript. Activez-le dans votre navigateur, puis rechargez la page.",
  },
  report: {
    title: "Signaler un contenu",
    intro:
      "Ce formulaire sert à signaler une prise de parole ou un passage qui pose problème : propos mal attribué, sorti de son contexte, contenu illicite… Chaque signalement est décidé par une personne de l’équipe, jamais par un programme.",
    procedure: "Ce qui se passe après un signalement",
    privacy: "Ce que le site enregistre quand vous signalez un contenu",
    target: {
      passage: "Vous signalez un passage d’une prise de parole.",
      statement: "Vous signalez une prise de parole.",
    },
    targetLink: "Relire cette prise de parole",
    noTarget:
      "Aucun contenu à signaler n’est indiqué. Ouvrez un résultat de recherche ou la page d’une prise de parole, puis suivez son lien « Signaler ».",
    start: "Tester une hypothèse",
    categoryLabel: "Motif du signalement",
    categoryChoose: "Choisissez un motif",
    categories: {
      wrong_attribution: "Propos attribué à la mauvaise personne",
      out_of_context: "Propos sorti de son contexte",
      not_a_quote: "Texte qui n’est pas une citation de la personne",
      private_person: "Personne qui n’est pas une personnalité publique",
      fake_or_deepfake: "Contenu truqué ou fabriqué",
      defamation: "Diffamation",
      privacy: "Atteinte à la vie privée",
      copyright: "Atteinte au droit d’auteur",
      other_illegal: "Autre contenu illicite",
      other: "Autre problème",
    },
    explanationLabel: "Explication",
    explanationHint: (min: number, max: number) =>
      `De ${min} à ${max} caractères. Dites ce qui pose problème et pourquoi, le plus précisément possible.`,
    nameLabel: "Votre nom",
    emailLabel: "Votre adresse électronique",
    required: "Le motif, l’explication et la déclaration sont obligatoires.",
    identityHint: {
      unknown:
        "Selon le motif choisi, votre nom et votre adresse électronique sont nécessaires ou facultatifs.",
      required: "Pour ce motif, votre nom et votre adresse électronique sont nécessaires.",
      optional:
        "Facultatifs pour ce motif. Avec une adresse électronique, vous recevez un accusé de réception.",
    },
    goodFaith: "Je déclare que ce signalement est exact et fait de bonne foi.",
    submit: "Envoyer le signalement",
    sending: "Envoi…",
    sent: "Votre signalement est enregistré. Une personne de l’équipe décidera de la suite à lui donner.",
    keepReference:
      "Conservez cette référence : sans adresse électronique, aucun accusé de réception n’est envoyé.",
    acknowledged: "Un accusé de réception vient d’être envoyé à votre adresse.",
    acknowledgedLater:
      "L’accusé de réception n’a pas pu être envoyé pour le moment ; il le sera plus tard. Conservez cette référence.",
    errors: {
      category: "Choisissez le motif du signalement.",
      explanation: (min: number, max: number) =>
        `L’explication doit compter de ${min} à ${max} caractères.`,
      identity: "Pour ce motif, indiquez votre nom et votre adresse électronique.",
      goodFaith: "Cochez la déclaration de bonne foi pour envoyer le signalement.",
      invalid:
        "Ce signalement n’a pas pu être lu. Vérifiez la longueur de l’explication et l’adresse électronique, et retirez les caractères invisibles.",
      gone: "Ce contenu n’existe pas ou n’est plus public : il ne peut pas être signalé.",
      limited: (minutes: number) =>
        minutes <= 1
          ? "Trop de signalements envoyés depuis votre connexion. Réessayez dans une minute."
          : `Trop de signalements envoyés depuis votre connexion. Réessayez dans ${minutes} minutes.`,
      unavailable: "Les signalements ne sont pas disponibles sur ce serveur pour le moment.",
      other: "Votre signalement n’a pas pu être envoyé. Vérifiez votre connexion, puis réessayez.",
    },
  },
  // Accounts (S19, ADR-0032): a link sent by mail, no password.
  account: {
    nav: {
      signIn: "Se connecter",
      moderation: "Modération",
      account: (handle: string) => `@${handle}`,
      // Starts with the text the link shows (WCAG 2.5.3, label in name).
      accountLabel: (handle: string) => `@${handle}, mon compte`,
    },
    emailLabel: "Votre adresse électronique",
    privacy: "Ce que le site enregistre pour un compte",
    sending: "Envoi…",
    // The same answer whatever the address: the site never says whether it has an account.
    sent: (minutes: number) =>
      `Si cette adresse peut recevoir un compte, un lien vient d’y être envoyé. Il est valable ${minutes} minutes et ne sert qu’une fois. Pensez à regarder dans les courriers indésirables.`,
    errors: {
      email: "Indiquez une adresse électronique valide, écrite sans accent ni caractère spécial.",
      invalid:
        "Cette demande n’a pas pu être lue. Vérifiez l’adresse électronique et le pseudonyme.",
      gone: "La demande n’a pas pu être envoyée. Vérifiez votre connexion, puis réessayez.",
      limited: (minutes: number) =>
        minutes <= 1
          ? "Trop de liens demandés. Réessayez dans une minute."
          : `Trop de liens demandés. Réessayez dans ${minutes} minutes.`,
      unavailable: "Les comptes ne sont pas disponibles sur ce serveur pour le moment.",
      other: "La demande n’a pas pu être envoyée. Vérifiez votre connexion, puis réessayez.",
    },
    signUp: {
      title: "Créer un compte",
      intro:
        "Un compte sert à contribuer au site. Vous recevez un lien par courriel : votre compte est créé quand vous l’ouvrez. Il n’y a pas de mot de passe.",
      emailHint: "Le lien y est envoyé. Votre adresse n’est jamais affichée sur le site.",
      handleLabel: "Pseudonyme",
      handleHint:
        "De 2 à 31 caractères : lettres minuscules sans accent, chiffres, « - » et « _ ». Il est affiché avec vos contributions : n’y mettez pas votre nom si vous ne voulez pas qu’il soit public.",
      terms: "J’ai lu et j’accepte les conditions générales d’utilisation.",
      termsLink: "Lire les conditions générales d’utilisation",
      submit: "Recevoir le lien d’inscription",
      signInInstead: "Vous avez déjà un compte ? Se connecter",
      errors: {
        handle:
          "Le pseudonyme doit compter de 2 à 31 caractères (lettres minuscules sans accent, chiffres, « - » et « _ ») et commencer par une lettre ou un chiffre.",
        terms: "Cochez l’acceptation des conditions générales d’utilisation pour créer un compte.",
        taken: "Ce pseudonyme est déjà pris. Choisissez-en un autre.",
        reserved: "Ce pseudonyme est réservé au site. Choisissez-en un autre.",
        stale:
          "Les conditions générales d’utilisation ont changé depuis l’ouverture de cette page. Rechargez la page pour lire la nouvelle version.",
      },
    },
    login: {
      title: "Se connecter",
      intro:
        "Indiquez l’adresse électronique de votre compte : un lien de connexion y est envoyé. Il n’y a pas de mot de passe.",
      submit: "Recevoir un lien de connexion",
      signUpInstead: "Pas encore de compte ? En créer un",
      // The form has one field: a refusal of the API is about the address.
      invalid: "Cette adresse électronique n’a pas pu être lue. Vérifiez-la, puis réessayez.",
    },
    link: {
      title: "Connexion",
      intro: "Appuyez sur le bouton pour vous connecter. Le lien ne sert qu’une fois.",
      submit: "Me connecter",
      sending: "Connexion…",
      noToken:
        "Ce lien est incomplet. Ouvrez le lien entier reçu par courriel, ou demandez-en un nouveau.",
      gone: "Ce lien n’est plus valable : il a déjà servi, ou il a expiré. Demandez-en un nouveau.",
      taken:
        "Ce pseudonyme a été pris entre-temps par quelqu’un d’autre. Recommencez l’inscription avec un autre pseudonyme.",
      askAgain: "Demander un nouveau lien",
      signUpAgain: "Recommencer l’inscription",
    },
    page: {
      title: "Mon compte",
      loading: "Chargement du compte…",
      signedOut: "Vous n’êtes pas connecté.",
      handle: "Pseudonyme",
      email: "Adresse électronique",
      createdAt: "Compte créé le",
      terms: "Conditions générales acceptées",
      termsVersion: (date: string) => `version du ${date}`,
      export: "Télécharger mes données",
      exportHint:
        "Un fichier JSON avec tout ce que le site garde de votre compte : adresse, sessions, liens demandés, conditions acceptées, contributions et leurs vérifications, actions.",
      exporting: "Préparation du fichier…",
      exportFile: "compte-paroles.json",
      logout: "Se déconnecter",
      // S25: the profile is public by default (ADR-0035); a contributor may hide it.
      profile: {
        title: "Profil public",
        explanation:
          "Votre profil public montre votre pseudonyme, le mois de votre inscription, les propos que vous avez fait publier et le nombre de ceux que la modération a masqués ou retirés. Masqué, il n’est plus montré à personne. Vos propos publiés restent sur le site et nomment toujours votre pseudonyme : un propos est publié avec la personne qui l’a proposé.",
        label: "Montrer mon profil public",
        see: "Voir mon profil public",
        saving: "Enregistrement…",
        shown: "Votre profil public est affiché.",
        hidden: "Votre profil public est masqué.",
      },
      deletion: {
        title: "Supprimer mon compte",
        explanation:
          "Votre adresse est effacée et vos sessions sont fermées. Ce que vous avez contribué reste publié, sous un pseudonyme anonyme (deleted-user-…). La suppression est définitive.",
        confirmLabel: "Pour confirmer, tapez votre pseudonyme",
        submit: "Supprimer définitivement mon compte",
        deleting: "Suppression…",
        done: "Votre compte est supprimé.",
      },
      errors: {
        mismatch: "Le pseudonyme tapé n’est pas celui de ce compte.",
        unavailable: "Les comptes ne sont pas disponibles sur ce serveur pour le moment.",
        other: "La demande n’a pas abouti. Vérifiez votre connexion, puis réessayez.",
      },
      backHome: "Retour à l’accueil",
    },
  },
  // The public profile of a contributor (roadmap S24).
  contributor: {
    title: "Profil d’un contributeur",
    handle: (handle: string) => `@${handle}`,
    since: (month: string) => `Contribue depuis ${month}.`,
    deleted:
      "Ce compte a été supprimé : ses contributions publiées restent affichées sous ce pseudonyme anonyme.",
    counts: "Contributions",
    published: (count: number) => (count === 1 ? "1 propos publié" : `${count} propos publiés`),
    moderated: (count: number) =>
      count === 1
        ? "1 propos masqué ou retiré par la modération"
        : `${count} propos masqués ou retirés par la modération`,
    statements: "Propos publiés",
    none: "Aucun propos publié pour le moment.",
    open: "Voir le propos",
    next: "Propos plus anciens",
    first: "Retour aux plus récents",
    notFound: "Ce contributeur n’existe pas, ou son profil n’est pas public.",
    staleCursor:
      "Le lien de cette page de la liste n’est plus valable : voici les propos les plus récents.",
    error: "Le profil n’a pas pu être chargé. Vérifiez votre connexion, puis rechargez la page.",
    backHome: "Retour à l’accueil",
  },
  // A contribution (roadmap S24): the API says a refusal, a check and a status in a fixed word
  // (ProposalRefusal, PublicCheckCode, ContributionStatus); the site says each one here.
  contribution: {
    // The page "Contribuer": a statement proposed in three steps.
    wizard: {
      title: "Proposer un propos",
      intro:
        "Ajoutez au site les mots exacts d’une personne publique, avec la page où ils sont publiés. Votre proposition est vérifiée automatiquement, puis publiée ou relue par une personne.",
      rules: "Lire les règles des contributions",
      loading: "Chargement…",
      signedOut:
        "Connectez-vous pour proposer un propos. Un compte se crée en quelques instants, sans mot de passe.",
      signUp: "Créer un compte",
      // The session ended (or could not be checked) while a form was filled: it stays as typed.
      sessionLost:
        "Votre session n’est plus reconnue. Ce que vous avez saisi reste sur cette page : connectez-vous dans un nouvel onglet, puis revenez ici pour envoyer la proposition.",
      signInNewTab: "Se connecter (nouvel onglet)",
      stepCount: (step: number, total: number) => `Étape ${step} sur ${total}`,
      steps: {
        source: "La source",
        words: "Les mots",
        person: "La personne",
      },
      urlLabel: "Adresse de la source",
      urlHint:
        "L’adresse de la page où les mots sont publiés : un article, un compte rendu, une vidéo, un tweet…",
      kindLabel: "Type de source",
      kindChoose: "Choisissez un type",
      tweet: "C’est un tweet : son auteur et sa date seront lus dans le tweet lui-même.",
      textLabel: "Les mots exacts de la personne",
      textHint:
        "Copiez-les tels qu’ils sont dans la source, sans les mots du journaliste ni ceux d’autres personnes.",
      languageLabel: "Langue des mots",
      languages: {
        fr: "Français",
        en: "Anglais",
        de: "Allemand",
        es: "Espagnol",
        it: "Italien",
      },
      dateLabel: "Date des propos (facultatif)",
      dateHint:
        "Telle que la source la donne : 2026, 2026-12 ou 2026-12-01. Laissez vide si elle n’en donne pas.",
      momentHint:
        "Où les mots sont prononcés, en minutes et secondes (12:05), ou avec les heures (1:02:03).",
      startLabel: "Début du moment",
      endLabel: "Fin du moment",
      personLabel: "Personne qui a dit ces mots",
      personHint: "Tapez au moins deux lettres de son nom.",
      proposePerson: "Elle n’est pas sur le site ? Proposez-la",
      summary: "Récapitulatif",
      rows: {
        source: "Source",
        kind: "Type",
        text: "Mots",
        language: "Langue",
        date: "Date",
        moment: "Moment",
        person: "Personne",
      },
      tweetKind: "Tweet",
      noDate: "Non indiquée",
      noPerson: "À choisir",
      momentRange: (start: string, end: string) => `${start} – ${end}`,
      previous: "Précédent",
      next: "Suivant",
      submit: "Envoyer la proposition",
      sending: "Envoi…",
      terms: {
        title: "Les conditions d’utilisation ont changé",
        explanation:
          "Pour contribuer, acceptez d’abord la nouvelle version des conditions générales d’utilisation : elle dit comment vos contributions sont publiées, et sous quelle licence.",
        read: "Lire les conditions générales d’utilisation (nouvel onglet)",
        accept: "J’ai lu et j’accepte les nouvelles conditions générales d’utilisation.",
        required:
          "Cochez l’acceptation des conditions générales d’utilisation pour envoyer votre proposition.",
        stale:
          "Les conditions générales d’utilisation ont encore changé depuis l’ouverture de cette page. Rechargez la page pour lire la nouvelle version.",
      },
      errors: {
        url: "Indiquez l’adresse de la source.",
        kind: "Choisissez le type de la source.",
        text: "Copiez les mots exacts de la personne.",
        moment: "Indiquez le début et la fin du moment en minutes et secondes, par exemple 12:05.",
        date: "Indiquez la date comme 2026, 2026-12 ou 2026-12-01, ou laissez-la vide.",
        person: "Choisissez la personne dans la liste.",
        limited: (minutes: number) =>
          minutes <= 1
            ? "Vous avez atteint la limite de propositions. Réessayez dans une minute."
            : minutes < 60
              ? `Vous avez atteint la limite de propositions. Réessayez dans ${minutes} minutes.`
              : Math.ceil(minutes / 60) === 1
                ? "Vous avez atteint la limite de propositions. Réessayez dans une heure."
                : `Vous avez atteint la limite de propositions. Réessayez dans ${Math.ceil(minutes / 60)} heures.`,
        unavailable: "Les contributions ne sont pas disponibles sur ce serveur pour le moment.",
        notAContributor:
          "Ce compte est un compte de modération : il ne propose rien. Connectez-vous avec votre compte de contributeur.",
        other: "La proposition n’a pas pu être envoyée. Vérifiez votre connexion, puis réessayez.",
      },
    },
    // One contribution of the account, its status followed live.
    panel: {
      title: "Ma contribution",
      loading: "Chargement de la contribution…",
      signedOut: "Vous n’êtes pas connecté. Connectez-vous pour voir vos contributions.",
      notFound: "Cette contribution n’existe pas, ou elle n’est pas la vôtre.",
      unavailable: "Les contributions ne sont pas disponibles sur ce serveur pour le moment.",
      error:
        "La contribution n’a pas pu être chargée. Vérifiez votre connexion, puis rechargez la page.",
      proposedOn: (day: string) => `Proposée le ${day}.`,
      decidedOn: (day: string) => `Décidée le ${day}.`,
      proposal: "Ce que vous avez proposé",
      rows: {
        person: "Personne",
        text: "Mots",
        source: "Source",
        kind: "Type",
        date: "Date des propos",
        moment: "Moment",
      },
      noDate: "Non indiquée",
      checks: "Vérifications",
      check: (kind: string, result: string) => `${kind} : ${result}.`,
      published: "Voir le propos publié",
      withdraw: "Retirer ma proposition",
      withdrawing: "Retrait…",
      withdrawHint:
        "Tant que la vérification n’a pas commencé, ou qu’un relecteur ne l’a pas décidée, vous pouvez retirer la proposition : elle ne sera pas publiée.",
      tooLate:
        "La vérification ou un relecteur a déjà pris la proposition : elle ne peut plus être retirée.",
      withdrawFailed:
        "La proposition n’a pas pu être retirée. Vérifiez votre connexion, puis réessayez.",
      all: "Toutes mes contributions",
      another: "Proposer un autre propos",
      // A moderator's decision (S25): what it did, the facts written for the contributor, the
      // rule it applied, who took it and when.
      decision: {
        title: "Décision de la modération",
        actions: {
          approve: "Publiée après relecture.",
          reject: "Refusée après relecture.",
          hide: "Masquée par la modération.",
          restore: "Rendue publique de nouveau par la modération.",
          remove_legal: "Retirée par la modération pour un motif légal.",
          uphold: "Maintenue après votre recours.",
        },
        facts: "Les faits",
        ground: "La règle appliquée",
        byPerson: "Décision prise par une personne de la modération, pas de façon automatique.",
        automated: "Décision prise de façon automatique.",
        on: (day: string) => `Le ${day}.`,
        contest:
          "Ce retrait pour une raison légale ne se conteste pas sur le site : pour le contester, écrivez à l’adresse de la page « Contact DSA », dans les six mois qui suivent la décision. Vous pouvez aussi saisir un organisme certifié de règlement extrajudiciaire des litiges, ou le juge.",
        contestLink: "Contact DSA",
        late: "Le délai pour contester cette décision est passé. Vous pouvez encore saisir un organisme certifié de règlement extrajudiciaire des litiges, ou le juge.",
      },
    },
    // S25c: a contributor contests a moderator's decision once, from this page, until its last
    // day; a person of the moderation reads it again. Never for an automatic refusal.
    appeal: {
      title: "Contester la décision",
      until: (day: string) =>
        `Vous pouvez contester cette décision une fois, jusqu’au ${day} inclus. Une personne de la modération l’examinera de nouveau.`,
      outside:
        "Vous pouvez aussi saisir un organisme certifié de règlement extrajudiciaire des litiges, ou le juge.",
      label: "Pourquoi contestez-vous cette décision ?",
      hint: "Dites ce que la décision n’a pas vu : par exemple, où se trouvent les mots sur la page. Ce texte est lu par la modération seulement.",
      counter: (count: number, max: number) => `${count} / ${max} caractères`,
      send: "Envoyer mon recours",
      sending: "Envoi…",
      errors: {
        empty: "Dites en quelques mots pourquoi vous contestez la décision.",
        tooLong: (max: number) => `Votre explication doit compter ${max} caractères au plus.`,
        invalid:
          "Votre explication n’a pas pu être lue. Retirez les caractères invisibles, puis réessayez.",
        failed: "Votre recours n’a pas pu être envoyé. Vérifiez votre connexion, puis réessayez.",
      },
      // Why the API refused the appeal (409), in its word; the page is read again after it.
      refusals: {
        changed:
          "Une autre décision a été prise entre-temps : la page vient d’être mise à jour. Lisez-la avant de contester.",
        already_appealed: "Cette décision a déjà fait l’objet d’un recours : un seul est possible.",
        too_late: "Le délai pour contester cette décision est passé.",
        final:
          "Cette décision répond à votre recours : elle ne peut plus être contestée sur le site.",
        not_appealable: "Cette décision ne peut pas être contestée sur le site.",
      },
      yours: {
        title: "Votre recours",
        sentOn: (day: string) => `Envoyé le ${day}.`,
        decidedOn: (day: string) => `Examiné le ${day}.`,
        statuses: {
          open: "En cours d’examen",
          reversed: "Accepté : la décision a été changée",
          upheld: "Rejeté : la décision est maintenue",
          withdrawn: "Retiré",
        },
      },
      waiting: "Recours en cours d’examen",
      waitingHelp:
        "Une personne de la modération examine de nouveau la décision. La réponse vous sera envoyée par courriel ; rechargez cette page pour la voir.",
      final:
        "Cette décision répond à votre recours : elle est définitive sur le site. Vous pouvez encore saisir un organisme certifié de règlement extrajudiciaire des litiges, ou le juge. La façon de nous joindre est décrite sur la page",
      contactLink: "Contact DSA",
      automatic:
        "Ce refus a été décidé de façon automatique, par les vérifications décrites plus bas, en application des règles de contribution. Il ne peut pas être contesté sur le site : si sa raison se corrige, envoyez une nouvelle proposition. Vous pouvez aussi saisir un organisme certifié de règlement extrajudiciaire des litiges, ou le juge ; la façon de nous joindre est décrite sur la page",
    },
    // "Mes contributions": the account's proposals, newest first.
    mine: {
      title: "Mes contributions",
      loading: "Chargement de vos contributions…",
      signedOut: "Vous n’êtes pas connecté. Connectez-vous pour voir vos contributions.",
      unavailable: "Les contributions ne sont pas disponibles sur ce serveur pour le moment.",
      error:
        "Vos contributions n’ont pas pu être chargées. Vérifiez votre connexion, puis rechargez la page.",
      empty: "Vous n’avez encore rien proposé.",
      start: "Proposer un propos",
      proposePerson: "Proposer une personne",
      statement: (person: string) => `Propos de ${person}`,
      statementNoPerson: "Propos d’une personne retirée du site",
      person: (name: string) => `Personne proposée : ${name}`,
      batch: (entries: number) => (entries === 1 ? "Lot de 1 propos" : `Lot de ${entries} propos`),
      proposedOn: (day: string) => `proposée le ${day}`,
      more: "Voir les contributions plus anciennes",
      loadingMore: "Chargement…",
      moreError: "La suite de la liste n’a pas pu être chargée. Réessayez.",
    },
    // The rules of the contributions: their text is docs/contribuer.md.
    rules: {
      title: "Règles des contributions",
      start: "Proposer un propos",
    },
    // "Proposer une personne": a public figure the site does not show yet.
    personForm: {
      title: "Proposer une personne",
      intro:
        "Une personne publique que le site ne présente pas encore. Un relecteur examine la proposition avant qu’elle apparaisse ; ses propos pourront ensuite être proposés.",
      signedOut:
        "Connectez-vous pour proposer une personne. Un compte se crée en quelques instants, sans mot de passe.",
      required: "Les champs sans la mention « facultatif » sont obligatoires.",
      nameLabel: "Nom de la personne",
      roleLabel: "Pourquoi est-ce une personne publique ?",
      roleHint: "Sa fonction ou son rôle public, par exemple « Maire de … » ou « Députée de … ».",
      urlLabel: "Page qui le montre",
      urlHint:
        "L’adresse d’une page publique qui présente cette fonction : site officiel, encyclopédie, article…",
      qidLabel: "Identifiant Wikidata (facultatif)",
      qidHint: "S’il existe : la lettre Q suivie de chiffres, par exemple Q42.",
      submit: "Envoyer la proposition",
      sending: "Envoi…",
      known: "Cette personne est déjà présentée sur le site.",
      knownLink: "Voir sa page",
      errors: {
        name: "Indiquez le nom de la personne.",
        role: "Dites en quelques mots pourquoi c’est une personne publique.",
        url: "Indiquez l’adresse d’une page qui le montre.",
        qid: "Un identifiant Wikidata s’écrit Q suivi de chiffres, par exemple Q42. Laissez-le vide si vous ne le connaissez pas.",
      },
    },
    // A person proposed: a moderator decides (S25).
    person: {
      waiting: "En attente de relecture",
      waitingHelp:
        "Un relecteur examinera la personne proposée. Elle n’est pas présentée sur le site en attendant.",
      // S25: what a moderator's decision did with the person.
      publishedHelp:
        "La personne est ajoutée au site : on peut la chercher et proposer ses propos.",
      rejectedHelp:
        "Un relecteur a refusé la personne, pour les raisons données plus bas. Rien n’est publié à son sujet.",
      seePerson: "Voir la page de la personne",
      rows: {
        name: "Nom",
        role: "Rôle public",
        page: "Page qui le montre",
        qid: "Identifiant Wikidata",
      },
    },
    // Why a proposal is refused, next to the field it is about: what to change.
    refusals: {
      empty: "Ce champ est vide. Remplissez-le.",
      too_long: "Ce texte est trop long. Raccourcissez-le : gardez seulement le passage utile.",
      hidden_character:
        "Ce texte contient un caractère invisible, souvent ajouté par un copier-coller. Retapez le passage concerné.",
      malformed: "Cette valeur n’a pas pu être lue. Vérifiez-la, puis réessayez.",
      not_a_page:
        "Indiquez l’adresse complète d’une page web, qui commence par https:// ou http://.",
      not_public:
        "Indiquez l’adresse d’une page d’un site public, avec son nom de domaine : pas d’adresse de machine, pas de port, pas de réseau privé.",
      credentials: "Retirez de l’adresse le nom d’utilisateur ou le mot de passe qu’elle contient.",
      not_a_tweet:
        "Une adresse de X doit être celle d’un tweet, de la forme https://x.com/compte/status/numéro. Copiez le lien du tweet lui-même.",
      copy_of_x:
        "Cette page est une copie d’une page de X. Indiquez plutôt l’adresse du tweet sur x.com.",
      tweet_kind:
        "Un tweet est une publication sur un réseau social : choisissez ce type de source.",
      tweet_date: "La date d’un tweet est lue dans le tweet lui-même : laissez la date vide.",
      recording_kind:
        "Cette adresse est celle d’une vidéo ou d’un son : choisissez le type vidéo ou audio, puis indiquez le moment où les mots sont prononcés.",
      moment_not_allowed:
        "Seuls un audio ou une vidéo ont un moment : retirez-le, ou choisissez le type audio ou vidéo.",
      moment_missing:
        "Indiquez le moment où les mots sont prononcés dans l’audio ou la vidéo : son début et sa fin.",
      moment_negative: "Le début du moment ne peut pas être avant 0:00. Corrigez-le.",
      moment_beyond_a_day:
        "Le moment doit se trouver dans les 24 premières heures de l’enregistrement. Corrigez-le.",
      moment_reversed: "La fin du moment doit venir après son début. Corrigez l’un des deux.",
      unknown_person:
        "Cette personne n’est pas présentée sur le site. Choisissez-en une dans la liste, ou proposez-la.",
    },
    // Where a proposal is in its life, as a short label and in a sentence.
    statuses: {
      submitted: "Vérification en cours",
      auto_checking: "Vérification en cours",
      auto_rejected: "Refusée par la vérification",
      awaiting_review: "En attente de relecture",
      published: "Publiée",
      rejected: "Refusée par un relecteur",
      under_dispute: "Contestée",
      hidden_moderated: "Masquée par la modération",
      withdrawn: "Retirée",
    },
    statusHelp: {
      submitted:
        "Votre proposition attend le vérificateur automatique. Cette page se met à jour seule.",
      auto_checking: "Le vérificateur automatique lit la source. Cette page se met à jour seule.",
      auto_rejected:
        "La vérification automatique a refusé la proposition, pour la raison donnée plus bas. Si cette raison se corrige (l’adresse, les mots), vous pouvez envoyer une nouvelle proposition.",
      awaiting_review:
        "La vérification automatique n’a pas pu tout confirmer : un relecteur de la modération décidera. Elle n’est pas publique en attendant. La décision vous sera envoyée par courriel ; rechargez cette page pour la voir.",
      published: "La proposition est publiée sur le site.",
      rejected: "Un relecteur a refusé la proposition, pour les raisons données plus bas.",
      under_dispute: "Ce propos publié est contesté ; la contestation est en cours d’examen.",
      hidden_moderated: "La modération a masqué ce propos : il n’est plus public.",
      withdrawn: "Vous avez retiré cette proposition : elle ne sera pas publiée.",
    },
    // S37: a batch of entries an importer uploaded, as they follow it. Never its sample.
    batch: {
      ofBatch: "Voir le lot qui a publié ce propos",
      licences: {
        "etalab-2.0": "Licence ouverte Etalab 2.0",
        "cc-by-4.0": "Creative Commons Attribution 4.0 (CC BY 4.0)",
        "cc-by-sa-4.0":
          "Creative Commons Attribution, partage dans les mêmes conditions 4.0 (CC BY-SA 4.0)",
        "cc0-1.0": "Creative Commons Zéro 1.0 (CC0 1.0)",
        "all-rights-reserved": "Tous droits réservés : de courtes citations seulement",
      },
      rows: {
        licence: "Licence déclarée",
        entries: "Lignes",
        skipped: "Déjà publiées",
        published: "Publication",
      },
      entries: (count: number) => (count === 1 ? "1 ligne gardée" : `${count} lignes gardées`),
      entriesWaiting: (count: number) =>
        count === 1
          ? "1 ligne gardée, à décider en bloc"
          : `${count} lignes gardées, à décider en bloc`,
      skipped: (lines: number[]) =>
        lines.length === 1
          ? `La ligne ${lines[0]} a été laissée de côté à l’envoi : ses mots sont déjà publiés.`
          : `Les lignes ${lines.join(", ")} ont été laissées de côté à l’envoi : leurs mots sont déjà publiés.`,
      // A long list is counted; its numbers stay folded.
      skippedCount: (count: number) =>
        `${count} lignes ont été laissées de côté à l’envoi : leurs mots sont déjà publiés.`,
      skippedNumbers: "Voir leurs numéros",
      // The decisions on a batch, said of the batch (it is decided on its sample, never read whole).
      decisions: {
        approve: "Lot accepté sur son échantillon.",
        reject: "Lot refusé par la modération.",
        hide: "Lot retiré par la modération.",
        restore: "Lot rétabli par la modération.",
        remove_legal: "Lot retiré par la modération pour un motif légal.",
        uphold: "Retrait du lot maintenu après votre recours.",
      },
      published: (published: number, leftOut: number) =>
        `${published === 1 ? "1 ligne publiée" : `${published} lignes publiées`}, ${leftOut === 1 ? "1 ligne non publiée" : `${leftOut} lignes non publiées`}. Une ligne n’est pas publiée quand sa vérification ou la base l’écartent.`,
      statuses: {
        submitted: "Échantillon en vérification",
        auto_checking: "Échantillon en vérification",
        auto_rejected: "Refusé par la vérification",
        awaiting_review: "En attente d’un modérateur",
        published: "Accepté",
        rejected: "Refusé par un modérateur",
        under_dispute: "Contesté",
        hidden_moderated: "Retiré par la modération",
        withdrawn: "Retiré",
      },
      statusHelp: {
        submitted:
          "Le vérificateur automatique relit une partie des lignes du lot sur leurs sources. Cette page se met à jour seule.",
        auto_checking:
          "Le vérificateur automatique termine sa relecture. Cette page se met à jour seule.",
        auto_rejected: "La vérification automatique a refusé le lot.",
        awaiting_review:
          "Un modérateur va lire le lot et le résultat de la vérification, puis l’accepter ou le refuser en entier. Rien n’est public en attendant. La décision vous sera envoyée par courriel.",
        published:
          "Le lot est accepté : ses lignes sont publiées, avec la mention « Vérifiée sur un échantillon ».",
        rejected:
          "Un modérateur a refusé le lot, pour les raisons données plus bas : rien n’est publié.",
        under_dispute: "Le lot est contesté ; la contestation est en cours d’examen.",
        hidden_moderated:
          "La modération a retiré le lot : les propos qu’il a publiés ne sont plus publics, pour les raisons données plus bas.",
        withdrawn: "Vous avez retiré ce lot : rien n’en sera publié.",
      },
    },
    // S25c: the statement a contribution published, hidden or removed by the moderation since.
    moderated: {
      hidden: "Propos masqué par la modération",
      removed: "Propos retiré pour un motif légal",
      help: "Le propos publié n’est plus visible sur le site, pour les raisons données plus bas.",
    },
    checks: {
      // What a check looked at.
      kinds: {
        schema_valid: "Forme de la proposition",
        url_reachable: "Accès à la page",
        text_match: "Mots retrouvés dans la source",
        asr_match: "Mots retrouvés dans l’enregistrement",
        archive_created: "Copie de la page",
        duplicate: "Déjà sur le site",
        publisher_allowlist: "Éditeur de la source",
        speaker_identity: "Auteur des mots",
        public_figure: "Personne publique",
      },
      results: {
        pass: "Réussie",
        fail: "Échouée",
        needs_review: "À relire",
        error: "Erreur",
      },
      // What it found, in plain words.
      codes: {
        verbatim: "Les mots ont été retrouvés à l’identique dans la source.",
        not_found: "Les mots n’ont pas été retrouvés dans la page, lue en entier.",
        not_found_partial_page:
          "Les mots n’ont pas été retrouvés, mais la page n’a été lue qu’en partie : un relecteur regardera.",
        near_match:
          "Des mots très proches ont été trouvés, mais pas exactement les mêmes : un relecteur comparera.",
        accents: "Les mots ont été trouvés, mais avec d’autres accents : un relecteur comparera.",
        too_short: "Le passage est trop court pour être reconnu seul : un relecteur regardera.",
        partial_sentence: "Le passage commence ou s’arrête au milieu d’une phrase.",
        outside_quotation_marks:
          "Les mots sont dans la page, mais hors des guillemets : ils pourraient être ceux du journaliste.",
        across_quotations: "Le passage réunit deux citations distinctes de la page.",
        incise: "Le passage contient une incise du journaliste, comme « a-t-il dit ».",
        incise_removed:
          "Le passage a été trouvé une fois retirée une incise du journaliste : un relecteur vérifiera.",
        question_turn:
          "Dans la page, ces mots sont une question posée à la personne, pas sa réponse.",
        elided:
          "Des mots ont été coupés dans le passage (« … ») : un relecteur vérifiera que le sens est gardé.",
        final_mark: "Le passage finit par une question là où la source affirme, ou l’inverse.",
        outside_article:
          "Les mots sont sur la page, mais hors de l’article : dans un encadré, un menu ou un commentaire.",
        paywalled: "La page est réservée aux abonnés : elle n’a pas pu être lue en entier.",
        unreadable: "La page n’a pas pu être lue.",
        no_text: "La page ne contient pas de texte lisible.",
        extraction_timeout: "La lecture de la page a pris trop de temps.",
        page_not_found: "Aucune page n’a été trouvée à cette adresse.",
        could_not_be_checked:
          "La source n’a pas pu être vérifiée après plusieurs essais : un relecteur regardera.",
        transcription_not_connected:
          "La transcription des audios et des vidéos n’est pas encore en service : un relecteur écoutera le moment indiqué.",
        tweet_reader_not_connected:
          "La lecture des tweets n’était pas encore en service : un relecteur regardera.",
        reachable: "La page a pu être ouverte.",
        forbidden: "Le site a refusé l’accès à la page.",
        http_status: "Le site a répondu par une erreur.",
        robots_disallow:
          "Le site demande aux robots de ne pas lire cette page : elle n’a pas été lue.",
        redirected_elsewhere: "La page renvoie vers un autre site.",
        too_many_redirects: "La page renvoie vers trop d’adresses successives.",
        not_text: "L’adresse ne mène pas à une page de texte, mais à un fichier ou à une image.",
        too_large: "La page est trop lourde pour être lue.",
        bad_encoding: "Le texte de la page n’a pas pu être décodé.",
        private_address: "L’adresse mène à un réseau privé : elle n’a pas été ouverte.",
        unsupported_address: "Le site ne sait pas ouvrir ce type d’adresse.",
        x_address:
          "Une page de X n’est jamais lue comme une page web : seul un tweet l’est, par son adresse.",
        valid: "La proposition est bien formée.",
        x_address_not_a_tweet: "L’adresse de X n’est pas celle d’un tweet.",
        recording_address_not_a_recording:
          "L’adresse est celle d’une vidéo ou d’un son, proposée comme un texte : elle n’est jamais lue.",
        registered: "La source est publiée par un éditeur connu du site.",
        unknown_publisher: "L’éditeur de la source n’est pas encore connu du site.",
        plain_http: "La page n’est pas servie en https.",
        staged: "Une copie de la page a été gardée pour la relecture.",
        not_staged: "Aucune copie de la page n’a pu être gardée.",
        active_person: "La personne est présentée sur le site.",
        person_not_active: "La personne n’est plus présentée sur le site.",
        already_present: "Ces mots sont déjà publiés sur le site, avec cette source.",
        tweet_not_found: "Ce tweet n’existe pas, ou plus.",
        tweet_forbidden: "Ce tweet n’est pas public : son compte est protégé.",
        tweet_no_embed: "X ne permet pas d’afficher ce tweet ailleurs que sur X.",
        tweet_day_unread: "Le jour du tweet n’a pas pu être lu.",
        tweet_day_disagrees: "Le jour affiché par le tweet ne correspond pas à son numéro.",
        tweet_unavailable: "X n’a pas pu fournir le tweet : un relecteur regardera.",
        checked_account: "Le tweet vient d’un compte que l’équipe a vérifié pour cette personne.",
        wikidata_account:
          "Le tweet vient du compte que Wikidata donne pour cette personne, que l’équipe n’a pas encore vérifié : un relecteur regardera.",
        other_account: "Le tweet vient d’un autre compte que ceux connus pour cette personne.",
        retweet: "C’est un retweet : les mots ne sont pas ceux de la personne.",
        author_not_established: "L’auteur du tweet n’a pas pu être établi.",
        quoted_in_tweet: "Ces mots sont cités dans le tweet : ce ne sont pas ceux de son auteur.",
      },
    },
  },
  // S25: a moderator decides on the site the contributions the checks held.
  // "Importer un jeu" (roadmap S37, ADR-0037): an importer sends a file of entries; it becomes
  // a batch, which a moderator decides whole once a sample of it is checked.
  importer: {
    title: "Importer un jeu de propos",
    intro:
      "Envoyez un fichier d’entrées déjà préparé : une entrée par ligne, au format décrit dans les règles. Le fichier est lu tel quel ; une seule erreur le refuse en entier, avec la liste des erreurs. Accepté, il devient un lot : une partie de ses lignes est vérifiée sur ses sources, puis un modérateur accepte ou refuse le lot entier.",
    rules: "Lire les règles et le format des entrées",
    signedOut: "Connectez-vous avec un compte d’importateur pour envoyer un fichier.",
    notAnImporter:
      "Votre compte n’a pas le rôle d’importateur : c’est l’équipe du site qui le donne. Vous pouvez proposer des propos un par un.",
    contributeLink: "Proposer un propos",
    required: "Tous les champs sont obligatoires.",
    licenceLabel: "Licence des sources",
    licenceHint: "Toutes les lignes du fichier déclarent cette licence pour leur source.",
    licenceChoose: "Choisissez une licence",
    declaration: "Je déclare avoir le droit de reprendre ces sources sous cette licence.",
    fileLabel: "Fichier d’entrées (.jsonl)",
    fileHint: (megabytes: number, lines: number) =>
      `Au plus ${megabytes} Mo et ${lines} lignes, en UTF-8. Le site ne garde pas le fichier : il garde les entrées qu’il a validées.`,
    submit: "Envoyer le fichier",
    sending: "Envoi et lecture du fichier…",
    errors: {
      licence: "Choisissez la licence des sources.",
      declaration: "Cochez la déclaration pour envoyer le fichier.",
      file: "Choisissez le fichier à envoyer.",
      tooLarge: (megabytes: number) =>
        `Le fichier dépasse ${megabytes} Mo : découpez-le en plusieurs fichiers.`,
      limited: (minutes: number) =>
        `Vous avez envoyé aujourd’hui le nombre de fichiers permis. Réessayez dans ${minutes} min.`,
      notAnImporter: "Votre compte n’a plus le rôle d’importateur : le fichier n’a pas été envoyé.",
      unavailable: "L’envoi de fichiers n’est pas disponible sur ce serveur pour le moment.",
      other: "Le fichier n’a pas pu être envoyé. Vérifiez votre connexion, puis réessayez.",
    },
    report: {
      title: "Le fichier est refusé",
      intro: (count: number) =>
        count === 1
          ? "Une erreur a été trouvée. Corrigez-la, puis envoyez de nouveau le fichier : rien n’a été gardé."
          : `${count} erreurs ont été trouvées. Corrigez-les, puis envoyez de nouveau le fichier : rien n’a été gardé.`,
      whole: "Le fichier",
      line: (line: number) => `Ligne ${line}`,
      field: (line: number, field: string) => `Ligne ${line}, champ ${field}`,
      other: "Cette valeur ne suit pas le format des entrées.",
      // Why a file or one of its lines is refused (entry_format.EntryErrorCode).
      codes: {
        file_too_large: "Le fichier est trop gros.",
        line_too_long: "La ligne est trop longue.",
        byte_order_mark:
          "Le fichier commence par une marque d’ordre des octets (BOM) : enregistrez-le en UTF-8 sans BOM.",
        not_utf8: "Le texte n’est pas en UTF-8.",
        not_json: "La ligne n’est pas un objet JSON valide.",
        too_deep: "La ligne imbrique trop d’objets les uns dans les autres.",
        missing: "Ce champ obligatoire manque.",
        unknown_field: "Ce champ n’existe pas dans le format.",
        not_allowed: "Cette valeur n’est pas dans la liste des valeurs permises.",
        empty: "Ce champ est vide.",
        too_long: "Ce texte est trop long.",
        hidden_character:
          "Ce texte contient un caractère invisible, qui peut changer ce qu’il semble dire.",
        invalid: "Cette valeur n’est pas valide.",
        unknown_person: "Cette personne n’est pas présentée sur le site.",
        not_a_page: "Cette adresse n’est pas celle d’une page web.",
        not_public: "Cette adresse n’est pas celle d’un site public.",
        credentials: "Cette adresse contient un identifiant ou un mot de passe.",
        x_address: "Un tweet se propose seul, par son adresse, depuis la page Contribuer.",
        kind_not_in_batch:
          "Un enregistrement audio ou vidéo, ou une publication sur un réseau social, se propose seul, depuis la page Contribuer.",
        field_not_in_batch:
          "Un fichier ne donne ni le titre ni la date de publication de la source, ni un moment d’un enregistrement (start_ms, end_ms) : retirez ce champ.",
        licence_differs: "La licence de cette ligne n’est pas celle déclarée pour le fichier.",
        source_licence_differs: "Le site montre déjà cette source sous une autre licence.",
        source_kind_differs:
          "Le site montre déjà cette page comme une source d’une autre nature (une vidéo, un enregistrement, un tweet…).",
        publisher_differs: "Cet éditeur n’est pas celui de l’adresse de la source.",
        source_elsewhere: "Le site connaît déjà cette source à une autre adresse.",
        source_elsewhere_in_file:
          "Une ligne plus haut donne cet identifiant de source à une autre adresse.",
        repeated_in_file: "Les mêmes mots, de la même source, sont déjà sur une ligne plus haut.",
        too_many_entries: "Le fichier a plus de lignes que permis.",
        no_entry:
          "Aucune ligne du fichier n’est à garder : le fichier est vide, ou leurs mots sont déjà publiés.",
        too_many_errors:
          "Le rapport s’arrête ici : corrigez ces lignes, puis envoyez de nouveau le fichier pour lire la suite.",
      },
    },
  },
  moderation: {
    title: "Modération",
    signedOut: "Vous n’êtes pas connecté. Connectez-vous avec un compte de modération.",
    forbidden: "Ce compte n’est pas un compte de modération : seule la modération décide.",
    unavailable: "La modération n’est pas disponible sur ce serveur pour le moment.",
    // S25c: what waits in each section of the desk, counted; the reports and the feedback have
    // pages of their own.
    summary: {
      title: "Ce qui attend la modération",
      loading: "Décompte en cours…",
      error:
        "Le décompte n’a pas pu être chargé. Les listes ci-dessous restent à jour ; rechargez la page pour le décompte.",
      held: (count: number) =>
        count === 0
          ? "Aucune contribution retenue"
          : count === 1
            ? "1 contribution retenue"
            : `${count} contributions retenues`,
      persons: (count: number) =>
        count === 0
          ? "Aucune personne proposée"
          : count === 1
            ? "1 personne proposée"
            : `${count} personnes proposées`,
      appeals: (count: number) =>
        count === 0
          ? "Aucun recours contre un masquage"
          : count === 1
            ? "1 recours contre un masquage"
            : `${count} recours contre un masquage`,
      batches: (count: number) =>
        count === 0
          ? "Aucun lot d’entrées à décider"
          : count === 1
            ? "1 lot d’entrées à décider"
            : `${count} lots d’entrées à décider`,
      imports: (count: number) =>
        count === 0
          ? "Aucun élément d’import à décider"
          : count === 1
            ? "1 élément d’import à décider"
            : `${count} éléments d’import à décider`,
      reports: (count: number, priority: number) =>
        (count === 0
          ? "Aucun signalement ouvert"
          : count === 1
            ? "1 signalement ouvert"
            : `${count} signalements ouverts`) +
        (priority === 0
          ? ""
          : priority === 1
            ? ", dont 1 prioritaire"
            : `, dont ${priority} prioritaires`),
      feedback: (count: number) =>
        count === 0
          ? "Aucun retour sur un classement à relire"
          : count === 1
            ? "1 retour sur un classement à relire"
            : `${count} retours sur un classement à relire`,
    },
    queue: {
      title: "Contributions en attente de décision",
      intro:
        "Les propositions que la vérification automatique n’a pas pu confirmer, les plus anciennes d’abord. Aucune n’est publique tant qu’une personne de la modération ne l’a pas décidée.",
      loading: "Chargement des contributions en attente…",
      error: "La liste n’a pas pu être chargée. Vérifiez votre connexion, puis rechargez la page.",
      empty: "Aucune contribution n’attend de décision.",
      statement: (name: string) => `Propos de ${name}`,
      statementNoPerson: "Propos d’une personne inconnue",
      proposedOn: (day: string) => `Proposé le ${day}`,
      by: (handle: string) => `par @${handle}`,
      accountDeleted: "Compte supprimé depuis : la proposition ne peut qu’être refusée.",
      appealed: "Recours du contributeur : la décision prise est à examiner de nouveau.",
      heldFor: "Retenu parce que :",
      waitingReplies: (count: number) =>
        count === 1
          ? "1 demande de droit de réponse attend (en ligne de commande : moderation reply)."
          : `${count} demandes de droit de réponse attendent (en ligne de commande : moderation reply).`,
      more: "Afficher les suivantes",
      loadingMore: "Chargement…",
      moreError: "La suite n’a pas pu être chargée. Vérifiez votre connexion, puis réessayez.",
    },
    // S37: the batches of entries an importer uploaded, each decided as a whole on its sample.
    batches: {
      title: "Lots d’entrées à décider",
      intro:
        "Les fichiers d’entrées envoyés par les comptes d’import, une fois leur échantillon vérifié, les plus anciens d’abord. Un lot est accepté ou refusé en entier ; rien n’en est public avant.",
      loading: "Chargement des lots…",
      error:
        "La liste des lots n’a pas pu être chargée. Vérifiez votre connexion, puis rechargez la page.",
      empty: "Aucun lot n’attend de décision.",
      batch: (entries: number) => (entries === 1 ? "Lot d’une ligne" : `Lot de ${entries} lignes`),
      contradicted: (count: number) =>
        count === 1
          ? "1 ligne de l’échantillon contredite par sa page"
          : `${count} lignes de l’échantillon contredites par leur page`,
    },
    batch: {
      title: "Lot à décider",
      loading: "Chargement du lot…",
      error: "Le lot n’a pas pu être chargé. Vérifiez votre connexion, puis rechargez la page.",
      notFound: "Ce lot n’existe pas.",
      sentBy: (handle: string, day: string) => `Envoyé par @${handle} le ${day}.`,
      contradictedAlert:
        "Des lignes de l’échantillon sont contredites par leur page : leurs mots ne s’y trouvent pas. Lisez-les avant de décider.",
      sample: "L’échantillon vérifié",
      sampleIntro:
        "Les lignes tirées au hasard que la vérification a relues à leur source, les contredites d’abord. Le lot entier est accepté ou refusé sur elles.",
      line: (line: number) => `Ligne ${line}`,
      personItem: (qid: string) => `(Wikidata ${qid})`,
      personGone: (qid: string) =>
        `${qid} : le site ne présente pas cette personne. Cette ligne ne sera pas publiée.`,
      verdicts: {
        contradicted: "Contredite : les mots ne sont pas sur la page lisible.",
        held: "Retenue : la vérification n’a pas pu confirmer ces mots.",
        unread: "Non lue : la source n’a pas pu être lue.",
        found: "Trouvée : les mots sont sur la page.",
      },
      entries: "Les lignes du lot",
      entriesIntro: "Toutes les lignes du fichier, dans son ordre.",
      more: "Afficher les lignes suivantes",
      loadingMore: "Chargement…",
      moreError: "La suite n’a pas pu être chargée. Vérifiez votre connexion, puis réessayez.",
      earlier: "Autres lots de ce compte",
      earlierItem: (day: string, status: string) => `Envoyé le ${day} : ${status}`,
      earlierContradicted: (count: number) =>
        count === 1
          ? "1 ligne de son échantillon contredite"
          : `${count} lignes de son échantillon contredites`,
      sampling:
        "L’échantillon est en cours de vérification : le lot ne peut pas encore être décidé.",
      notWaiting: "Ce lot n’attend pas de décision.",
      decide: "Décider",
      acceptHint:
        "Accepter publie, au nom du compte d’import et avec la mention « Vérifiée sur un échantillon », chaque ligne que les règles permettent ; une ligne contredite, retenue ou non lue dans l’échantillon, ou déjà sur le site, reste de côté.",
      withdrawHint:
        "Retirer masque chaque propos que ce lot a publié. Le compte d’import peut contester ce retrait une fois.",
      // A withdrawal closes the open reports on the batch's statements, its restore tells their
      // notifiers again: the ground goes to them, the facts to the importer; neither names one.
      notifierFactsHint:
        "Ce que vous avez constaté. Ils sont envoyés à la personne qui a envoyé le lot, jamais aux personnes qui ont signalé ses propos : ne nommez pas une personne qui a signalé et ne donnez pas son adresse.",
      notifierGroundHint:
        "Le point des règles de contribution, des CGU ou de la loi sur lequel la décision repose. Il est envoyé à la personne qui a envoyé le lot et à chaque personne qui a signalé un de ses propos : ne nommez personne.",
      accept: "Accepter le lot",
      accepting: "Acceptation…",
      refuse: "Refuser le lot",
      refusing: "Refus…",
      withdraw: "Retirer le lot",
      withdrawing: "Retrait…",
      restore: "Rétablir le lot",
      restoring: "Rétablissement…",
      uphold: "Maintenir le retrait",
      upholding: "Envoi…",
      accepted: (published: number, leftOut: number) =>
        `Accepté : ${published === 1 ? "1 propos publié" : `${published} propos publiés`}, ${leftOut === 1 ? "1 ligne laissée de côté" : `${leftOut} lignes laissées de côté`}. Le compte d’import reçoit la décision par courriel.`,
      refused: "Refusé : rien n’est publié. Le compte d’import reçoit la décision par courriel.",
      withdrawn: (count: number) =>
        `Retiré : ${count === 1 ? "1 propos masqué" : `${count} propos masqués`}. Le compte d’import reçoit la décision par courriel.`,
      restored: (count: number) =>
        `Rétabli : ${count === 1 ? "1 propos public de nouveau" : `${count} propos publics de nouveau`}. Le compte d’import reçoit la décision par courriel.`,
      upheld: "Retrait maintenu. Le compte d’import reçoit la décision par courriel.",
      conflict: "Le lot a changé, ou une autre décision l’a pris : il vient d’être relu.",
      reloadFailed:
        "Le lot n’a pas pu être relu : ce qui est affiché n’est peut-être plus à jour. Rechargez la page.",
      invalid: "La décision a été refusée : vérifiez les deux raisons.",
      namesANotifier:
        "Les raisons nomment une personne qui a signalé un propos du lot, ou donnent son adresse : écrivez-les sans son nom ni son adresse.",
      appealAnswer:
        "Votre décision répond à ce recours : rétablir le lot change la décision contestée, maintenir le retrait la garde. Elle sera définitive sur le site et envoyée au compte d’import.",
      back: "Retour à la file",
    },
    // S35b: the entries an import held, each decided on its own page.
    imports: {
      title: "Éléments d’import à décider",
      intro:
        "Ce que les imports ont mis de côté, les plus anciens d’abord. Rien n’en est écrit sur le site avant une décision. Si beaucoup viennent du même éditeur officiel, ajoutez-le au registre des éditeurs puis relancez l’import : il les publiera sans décision une par une.",
      loading: "Chargement des éléments d’import…",
      error:
        "Les éléments d’import n’ont pas pu être chargés. Vérifiez votre connexion, puis rechargez la page.",
      empty: "Aucun élément d’import n’attend de décision.",
      item: (kind: "new_statement" | "correction" | "source_change", name: string) =>
        ({
          new_statement: `Nouveau propos de ${name}`,
          correction: `Correction d’un propos de ${name}`,
          source_change: `Changement de la source d’un propos de ${name}`,
        })[kind],
      heldBy: (handle: string, day: string) => `Mis de côté par l’import de ${handle} le ${day}.`,
      heldFor: {
        refused_before:
          "La modération a déjà refusé ce propos : l’import en apporte une autre version.",
        publisher_unknown: "L’éditeur de la source n’est pas dans le registre des éditeurs.",
        publisher_not_official:
          "L’éditeur de la source est dans le registre, mais pas comme éditeur officiel.",
      },
    },
    import: {
      title: "Élément d’import à décider",
      loading: "Chargement de l’élément…",
      error: "L’élément n’a pas pu être chargé. Vérifiez votre connexion, puis rechargez la page.",
      kinds: {
        new_statement:
          "Nouveau propos : il n’est pas public. L’approuver le publie, avec la mention « Vérifiée par une personne ».",
        correction:
          "Correction d’un propos du site : l’approuver l’applique, la refuser laisse le propos tel qu’il est.",
        source_change:
          "Seule la source change : les mots du propos restent les mêmes, et il n’y a rien à attester.",
      },
      hidden:
        "Ce propos est masqué par la modération : approuver la correction ne le rend pas public.",
      changes: "Ce qui change",
      sourceChanges: "Ce qui change sur la source déjà connue",
      before: "Aujourd’hui",
      after: "Selon l’import",
      none: "Aucun",
      notShown: "La position dans la source change.",
      unchanged: "Plus rien ne change : le site dit déjà ce que dit cet élément.",
      sharedBy: (count: number) =>
        count === 1
          ? "1 propos public montre cette source : ce qui change sur elle y changera."
          : `${count} propos publics montrent cette source : ce qui change sur elle changera pour tous.`,
      proposal: "Le propos selon l’import",
      compared: {
        person: "Personne",
        text: "Texte",
        language: "Langue",
        spoken_at: "Date",
        moment: "Moment dans l’enregistrement",
        record: "Position dans la source",
        source_title: "Titre de la source",
        source_url: "Adresse de la source",
        source_published_at: "Date de publication de la source",
        source_publisher: "Éditeur",
        source_licence: "Licence",
        source_record: "Référence de la source",
      },
      refusals: {
        removed_legal:
          "Ces mots ont été retirés pour une raison légale : rien ne peut les publier. L’élément ne peut qu’être refusé.",
        person_not_active:
          "Le site ne présente plus cette personne : l’élément ne peut qu’être refusé.",
      },
      factsHint: "Ce que vous avez constaté. Ils restent dans le journal de la modération.",
      groundHint: "Le point des règles de contribution ou des CGU sur lequel la décision repose.",
      published:
        "Approuvé : le propos est public sur la page de la personne. La recherche le trouvera après « paroles index embed » puis « paroles topics assign ».",
      stillHidden: "Approuvé : la correction est appliquée, et le propos reste masqué.",
      sourceUpdated: "Approuvé : la source est à jour.",
      refusedNew:
        "Refusé : le propos ne sera pas publié, et le même élément ne reviendra pas au prochain import.",
      refusedChange:
        "Refusé : rien ne change sur le site, et le même élément ne reviendra pas au prochain import.",
      notWaiting: "Cet élément n’attend plus de décision.",
      conflict:
        "Le propos ou sa source a changé, ou une autre décision a été prise : l’élément vient d’être relu.",
      reloadFailed:
        "L’élément n’a pas pu être relu : ce qui est affiché n’est peut-être plus à jour. Rechargez la page.",
    },
    // S25c: a contributor's appeal of a refusal; the next decision answers it, once and for all.
    appeal: {
      title: "Recours du contributeur",
      contests: (day: string) => `Il conteste la décision du ${day}.`,
      sentOn: (day: string) => `Recours envoyé le ${day}.`,
      answer:
        "Votre décision répond à ce recours : publier ou accepter change la décision contestée, refuser la maintient. Elle sera définitive sur le site et envoyée au contributeur.",
    },
    // S25c: the appeals of hidden statements, each answered on its own page.
    appeals: {
      title: "Recours contre un masquage",
      intro:
        "Les propos masqués par la modération dont la personne contributrice conteste le masquage, les plus anciens d’abord. Le propos reste masqué tant que le recours n’a pas de réponse.",
      loading: "Chargement des recours…",
      error:
        "Les recours n’ont pas pu être chargés. Vérifiez votre connexion, puis rechargez la page.",
      empty: "Aucun recours n’attend de réponse.",
      statement: (name: string) => `Propos masqué de ${name}`,
      statementNoPerson: "Propos masqué d’une personne inconnue",
      hiddenOn: (day: string) => `Masqué le ${day},`,
      sentOn: (day: string) => `recours envoyé le ${day}.`,
    },
    // S25c: the appeal of a hidden statement, read and answered once by a moderator.
    statementAppeal: {
      title: "Recours à examiner",
      loading: "Chargement du recours…",
      error: "Le recours n’a pas pu être chargé. Vérifiez votre connexion, puis rechargez la page.",
      notFound: "Ce recours n’existe pas, ou ce n’est pas le recours contre un masquage.",
      statuses: {
        open: "Recours en attente de réponse",
        reversed: "Recours accepté : le propos a été rétabli",
        upheld: "Recours rejeté : le masquage a été maintenu",
        withdrawn: "Recours retiré : le compte de la personne contributrice a été supprimé",
      },
      statement: "Le propos",
      of: (name: string) => `Propos de ${name}`,
      noPerson: "Propos d’une personne inconnue",
      visibility: "Sur le site :",
      explanation: "Ce que la personne contributrice écrit",
      sentOn: (day: string) => `Recours envoyé le ${day}.`,
      answer:
        "Votre réponse est définitive sur le site. Elle est envoyée à la personne contributrice ; si vous rétablissez le propos, chaque personne qui l’avait signalé et a laissé son adresse en est informée.",
      // D4: the facts go to the contributor, the ground to the notifiers too: neither names them.
      factsHint:
        "Ce que vous avez constaté. Ils sont envoyés à la personne contributrice : ne nommez pas une personne qui a signalé le propos et ne donnez pas son adresse.",
      groundHint:
        "Le point des règles de contribution ou des CGU sur lequel la réponse repose. Elle est envoyée à la personne contributrice et, si vous rétablissez le propos, aux personnes qui l’avaient signalé : ne nommez personne.",
      reverse: "Rétablir le propos",
      reversing: "Rétablissement…",
      uphold: "Maintenir le masquage",
      upholding: "Envoi…",
      reversed:
        "Le propos est de nouveau public. La personne contributrice reçoit la décision par courriel, si son compte existe encore.",
      upheld:
        "Le masquage est maintenu. La personne contributrice reçoit la décision par courriel, si son compte existe encore.",
      seeStatement: "Voir le propos rétabli",
      closed: "Ce recours a déjà reçu une réponse : il vient d’être relu.",
      batchWithdrawn:
        "Ce propos vient d’un lot retiré en entier : il ne redevient public qu’avec son lot. Rétablissez d’abord le lot depuis sa fiche, ou maintenez le masquage.",
      openBatch: "Ouvrir la fiche du lot",
      namesANotifier:
        "Les raisons nomment une personne qui a signalé le propos, ou donnent son adresse : écrivez-les sans son nom ni son adresse.",
      refused: "La décision a été refusée : vérifiez les deux raisons.",
    },
    // S25c: the open reports, each read, then decided, on its own page.
    reports: {
      title: "Signalements à examiner",
      intro:
        "Les signalements ouverts, ceux des motifs prioritaires d’abord, puis les plus anciens. La liste ne dit ni qui a signalé, ni ce qui a été écrit : ouvrez un signalement pour le lire.",
      loading: "Chargement des signalements…",
      error:
        "Les signalements n’ont pas pu être chargés. Vérifiez votre connexion, puis rechargez la page.",
      empty: "Aucun signalement n’attend de décision.",
      statement: (name: string) => `Propos de ${name}`,
      statementNoPerson: "Propos d’une personne inconnue",
      statementUnknown: "Propos qui n’est plus connu",
      priority: "Motif prioritaire",
      receivedOn: (day: string) => `Reçu le ${day}`,
      passage: "Il signale un passage de ce propos.",
      statuses: {
        received: "Reçu",
        acknowledged: "Accusé de réception envoyé",
        in_review: "En cours d’examen",
        actioned: "Clos : une mesure a été prise sur le propos",
        rejected: "Clos : le signalement a été rejeté",
      },
    },
    // S25c: readers' feedback on stance labels, reviewed once: kept for the evaluation, or
    // dismissed, which erases its comment. Nobody is told: the reader left no address.
    feedback: {
      title: "Retours sur les classements",
      views: "Retours à afficher",
      waiting: "À relire",
      kept: "Gardés",
      waitingTitle: "Retours à relire",
      keptTitle: "Retours gardés pour l’évaluation",
      intro:
        "Les retours des lecteurs qui trouvent un classement faux, les plus anciens d’abord. Relisez chacun une fois : gardez-le pour l’évaluation, ou classez-le sans suite, ce qui efface son commentaire aussitôt. Personne n’en est informé : le lecteur n’a pas laissé d’adresse.",
      keptIntro:
        "Les retours gardés pour l’évaluation, les plus anciens d’abord. Un cas de l’évaluation reprend le passage et le classement corrigé, jamais les mots du lecteur ; le commentaire est effacé douze mois après l’envoi.",
      loading: "Chargement des retours…",
      error:
        "Les retours n’ont pas pu être chargés. Vérifiez votre connexion, puis rechargez la page.",
      empty: "Aucun retour n’attend de relecture.",
      keptEmpty: "Aucun retour n’a été gardé.",
      of: (name: string) => `Passage de ${name}`,
      seeStatement: "Voir la prise de parole",
      visibility: "Sur le site :",
      hypothesis: "Hypothèse cherchée :",
      noHypothesis:
        "L’hypothèse n’est plus conservée : les recherches sont effacées douze mois après.",
      shown: "Classement affiché :",
      method: (engine: string, version: string, prompt: string) =>
        `(méthode ${engine}, ${version}, ${prompt})`,
      suggested: "Classement proposé par le lecteur :",
      noSuggestion: "Aucun classement proposé",
      comment: "Commentaire du lecteur :",
      noComment: "Pas de commentaire.",
      sentOn: (day: string) => `Envoyé le ${day}.`,
      keep: "Garder pour l’évaluation",
      dismiss: "Sans suite",
      sending: "Envoi…",
      outcomes: {
        kept: "Gardé pour l’évaluation",
        dismissed: "Classé sans suite : le commentaire est effacé",
      },
      reviewedOn: (day: string) => `Relu le ${day}.`,
      already: "Ce retour a déjà été relu : rechargez la page pour voir la relecture.",
      gone: "Ce retour n’existe plus : il a été effacé.",
      failed: "La relecture n’a pas pu être envoyée. Vérifiez votre connexion, puis réessayez.",
    },
    // S25c: one report, read (each reading is recorded), then decided once.
    report: {
      title: "Signalement à examiner",
      loading: "Lecture du signalement…",
      error: "Le signalement n’a pas pu être lu. Vérifiez votre connexion, puis réessayez.",
      notFound: "Ce signalement n’existe pas.",
      read: "Lire le signalement",
      readHint:
        "Chaque lecture est enregistrée dans le journal de la modération : qui a lu, jamais ce qui a été lu. Un signalement lu passe « en cours d’examen ».",
      category: "Motif :",
      sender: "Ce que la personne qui signale a écrit",
      name: (name: string) => `Nom indiqué : ${name}`,
      anonymous: "Aucun nom indiqué.",
      address: "Une adresse a été laissée : la décision y sera envoyée par courriel.",
      noAddress: "Aucune adresse n’a été laissée : la décision ne pourra pas être envoyée.",
      unreadable:
        "Une adresse a été laissée, mais la clé de ce serveur ne la lit plus : la décision ne pourra pas être envoyée.",
      statement: "Le propos signalé",
      passage: "Le passage signalé",
      unknown: "Ce propos n’est plus connu : seul un rejet du signalement est possible.",
      seeStatement: "Voir le propos sur le site",
      others: "Autres signalements ouverts sur ce propos",
      measures:
        "Masquer ou retirer le propos clôt ce signalement et tous les autres signalements ouverts sur ce propos ; la personne contributrice et chaque personne qui a signalé avec une adresse reçoivent la décision. Rejeter le signalement laisse le propos visible ; seule la personne qui l’a signalé en est informée.",
      // D4: the facts go to the contributor, the ground to the notifiers too: neither names them.
      factsHint:
        "Ce que vous avez constaté. Pour un masquage ou un retrait, ils sont envoyés à la personne contributrice, jamais à la personne qui a signalé : ne nommez pas une personne qui a signalé le propos et ne donnez pas son adresse.",
      groundHint:
        "Le point des règles de contribution, des CGU ou de la loi sur lequel la décision repose. Elle est envoyée à la personne qui a signalé et, pour un masquage ou un retrait, à la personne contributrice : ne nommez personne.",
      hide: "Masquer le propos",
      hiding: "Masquage…",
      remove: "Retirer pour un motif légal",
      removing: "Retrait…",
      reject: "Rejeter le signalement",
      rejecting: "Rejet…",
      hidden:
        "Le propos est masqué. Les signalements ouverts sur ce propos sont clos ; la personne contributrice et chaque personne qui a signalé avec une adresse reçoivent la décision par courriel.",
      removed:
        "Le propos est retiré pour un motif légal. Les signalements ouverts sur ce propos sont clos ; la personne contributrice et chaque personne qui a signalé avec une adresse reçoivent la décision par courriel.",
      rejected:
        "Le signalement est rejeté : le propos reste visible. La personne qui l’a signalé reçoit la décision par courriel, si elle a laissé une adresse.",
      closed: "Ce signalement est déjà clos : une autre décision vient d’être prise.",
      namesANotifier:
        "Les raisons nomment une personne qui a signalé le propos, ou donnent son adresse : écrivez-les sans son nom ni son adresse.",
      refused: "La décision a été refusée : vérifiez les deux raisons.",
      back: "Retour aux signalements",
    },
    // S25: the persons contributors proposed, decided on their Wikidata item.
    persons: {
      title: "Personnes proposées",
      loading: "Chargement des personnes proposées…",
      error:
        "La liste des personnes proposées n’a pas pu être chargée. Vérifiez votre connexion, puis rechargez la page.",
      intro:
        "Les personnes qu’un contributeur propose d’ajouter au site, les plus anciennes d’abord. Aucune n’est ajoutée sans la décision d’une personne de la modération.",
      empty: "Aucune personne proposée n’attend de décision.",
      name: (name: string) => `Personne proposée : ${name}`,
      qid: (qid: string) => `Élément Wikidata proposé : ${qid}`,
      noQid: "Aucun élément Wikidata proposé.",
      known: (name: string) => `Cet élément Wikidata est déjà celui de ${name}, sur le site.`,
    },
    // A proposed person, decided on the Wikidata item a moderator reads (S25, ADR-0036).
    person: {
      title: "Personne proposée à décider",
      loading: "Chargement de la proposition…",
      error:
        "La proposition n’a pas pu être chargée. Vérifiez votre connexion, puis rechargez la page.",
      notFound: "Cette proposition n’existe pas, ou ce n’est pas une personne proposée à décider.",
      qid: "Élément Wikidata",
      qidHint:
        "L’identifiant de l’élément qui décrit la personne, de la forme Q123. La personne n’est ajoutée que si cet élément est celui d’un être humain.",
      badQid: "Indiquez un identifiant Wikidata de la forme Q123.",
      read: "Lire l’élément Wikidata",
      reading: "Lecture de Wikidata…",
      readHint: "Wikidata est lu maintenant. Rien n’est enregistré.",
      readFailed: "L’élément n’a pas pu être lu. Vérifiez votre connexion, puis réessayez.",
      unreachable: "Wikidata ne répond pas pour le moment : réessayez plus tard.",
      item: "Ce que Wikidata en dit",
      wikidataLink: "Fiche Wikidata",
      notInWikidata: "Cet identifiant n’existe pas dans Wikidata.",
      notHuman:
        "Cet élément n’est pas celui d’un être humain : il ne peut pas être ajouté comme personne.",
      knownOnSite: "Cet élément est déjà celui d’une personne du site :",
      noName:
        "Wikidata ne donne à cet élément aucun nom en français, en anglais ni pour toutes les langues : le nom affiché sur le site doit être l’un d’eux. Ajoutez-en un dans Wikidata, puis lisez l’élément de nouveau, ou refusez la proposition.",
      referenceTaken:
        "La référence de cet élément à l’Assemblée nationale est déjà celle d’une autre personne : une référence ne désigne qu’une personne. Vérifiez l’élément dans Wikidata, ou refusez la proposition.",
      aliases: "Autres noms dans Wikidata (servent à la recherche, jamais à l’attribution)",
      countries: "Pays",
      reference: (ref: string) => `Référence de député à l’Assemblée nationale : ${ref}`,
      referenceHelp:
        "Elle est gardée avec la personne : ses interventions en séance lui seront attribuées par cette référence, sauf celles que le compte rendu donne à un autre nom que le nom affiché. Vérifiez sur la page de l’Assemblée que cette référence est bien celle de cette personne avant de l’ajouter.",
      referencePage: "Page de l’Assemblée nationale pour cette référence",
      referenceKnown:
        "Cette référence de l’Assemblée nationale est déjà celle d’une personne du site :",
      itemChanged:
        "Wikidata a changé la référence de cet élément à l’Assemblée nationale depuis votre lecture : rien n’est enregistré. Lisez l’élément de nouveau.",
      noAffiliation: "Wikidata ne connaît aucun parti ni aucune fonction à cet élément.",
      displayName: "Nom affiché sur le site",
      displayNameHint: "Un des noms que Wikidata donne à cet élément.",
      kind: "Type de personne",
      kinds: {
        politician: "Personnalité politique",
        scientist: "Scientifique",
        intellectual: "Intellectuelle ou intellectuel",
        other: "Autre personnalité publique",
      },
      missingChoice: "Choisissez le nom affiché et le type de personne.",
      accept: "Ajouter la personne au site",
      accepting: "Ajout…",
      accepted:
        "Ajoutée. La personne contributrice reçoit la décision par courriel, si son compte existe encore.",
      seePerson: "Voir la page de la personne",
      refused:
        "La décision a été refusée : vérifiez l’élément, le nom, le type et les deux raisons.",
      // Why an acceptance is refused (PersonRefusal), in words.
      refusals: {
        not_in_wikidata: "Cet identifiant n’existe pas dans Wikidata.",
        not_a_human:
          "Cet élément n’est pas celui d’un être humain : il ne peut pas être ajouté comme personne.",
        not_a_wikidata_label:
          "Ce nom n’est pas un des noms que Wikidata donne à l’élément : choisissez-en un dans la liste, après l’avoir lue de nouveau.",
      },
    },
    item: {
      title: "Contribution à décider",
      loading: "Chargement de la contribution…",
      error:
        "La contribution n’a pas pu être chargée. Vérifiez votre connexion, puis rechargez la page.",
      notFound: "Cette contribution n’existe pas, ou ce n’est pas une proposition à décider.",
      proposedBy: (handle: string, day: string) => `Proposé par @${handle} le ${day}.`,
      proposal: "La proposition",
      checks: "Dernières vérifications automatiques",
      overlaps: "Propos déjà sur le site qu’elle recouvre",
      overlapLink: "Voir le propos",
      copy: "La copie gardée de la source",
      copyRead: (day: string) => `Lue le ${day}, à l’adresse :`,
      noCopy: "Aucune copie de la source n’a été gardée.",
      decisions: "Décisions déjà prises",
      attested: "Attesté :",
      notWaiting: "Cette contribution n’attend plus de décision.",
      decide: "Décider",
      preview: "Relire la copie gardée",
      previewing: "Lecture de la copie…",
      previewHint:
        "La vérification relit la copie gardée, jamais la page telle qu’elle est aujourd’hui. Rien n’est enregistré.",
      previewFailed: "La copie n’a pas pu être relue. Vérifiez votre connexion, puis réessayez.",
      findings: "Ce que la relecture trouve",
      page: "Le texte de la copie, tel que la vérification le lit",
      toPublish: "Les mots publiés si vous approuvez",
      fromPage: "Tels que la page les écrit.",
      fromContributor:
        "Tels que la personne contributrice les a écrits : la copie ne les montre pas, ou la source est un son ou une vidéo.",
      attest: "Ce que vous attestez",
      cannotApprove: "Aucune approbation ne peut publier cette proposition.",
      facts: "Les faits",
      factsHint:
        "Ce que vous avez constaté. Ils sont envoyés à la personne contributrice avec la décision.",
      ground: "La règle appliquée",
      groundHint: "Le point des règles de contribution ou des CGU sur lequel la décision repose.",
      approve: "Approuver et publier",
      approving: "Publication…",
      reject: "Refuser",
      rejecting: "Refus…",
      missingReasons: "Écrivez les faits et la règle appliquée : une décision les porte toujours.",
      missingAttestations: "Cochez chaque attestation : sans elles, rien n’est publié.",
      approved:
        "Publiée. La personne contributrice reçoit la décision par courriel, si son compte existe encore.",
      seePublished: "Voir le propos publié",
      rejected:
        "Refusée. La personne contributrice reçoit la décision par courriel, si son compte existe encore.",
      conflict:
        "La contribution a changé, ou une autre décision l’a prise : elle vient d’être relue.",
      reloadFailed:
        "La contribution n’a pas pu être relue : ce qui est affiché n’est peut-être plus à jour. Rechargez la page.",
      refused: "La décision a été refusée : vérifiez les deux raisons et les attestations.",
      failed: "La décision n’a pas pu être envoyée. Vérifiez votre connexion, puis réessayez.",
      back: "Retour à la file",
    },
    // What the moderator attests before an approval (ADR-0036): ticked one by one.
    attestations: {
      read_at_source:
        "J’ai lu ou écouté ces mots à la source elle-même, à l’endroit ou au moment indiqué.",
      persons_words:
        "Ces mots sont bien ceux de la personne : ni ceux d’un journaliste, ni ceux d’un autre compte, ni ceux d’une personne qu’elle cite.",
    },
    // Why no approval can publish the contribution: it can only be refused.
    refusals: {
      removed_legal:
        "Ces mots recouvrent un propos retiré pour une raison légale : rien ne peut les publier.",
      moderated:
        "Ces mots recouvrent un propos masqué par la modération : seule la commande moderation restore peut le rendre public.",
      refused_check:
        "Une vérification refuse la proposition (le format, la personne ou un doublon) : elle ne peut qu’être refusée.",
      unreachable:
        "La source n’a pas pu être lue (adresse morte ou refusée) : rien ne permet de vérifier ces mots.",
      no_copy: "Aucune copie de la source n’a été gardée : rien ne permet de vérifier ces mots.",
      copy_gone:
        "La copie gardée de la source n’est plus lisible (effacée depuis, ou absente du dossier des copies) : rien ne permet de vérifier ces mots.",
      try_again:
        "La lecture de la copie a échoué pour une raison passagère : relisez-la plus tard.",
      contradicted: "La copie de la source contredit la proposition : ces mots n’y sont pas.",
      not_the_persons_words:
        "Sur la copie, ces mots mêlent ceux d’une autre personne (une incise, une question, un retweet).",
      words_differ:
        "Les mots de la copie diffèrent de ceux proposés : la proposition doit être refusée, puis envoyée de nouveau avec les mots exacts.",
    },
    // Each decision of the moderation, as the history of a contribution names it.
    actions: {
      hide: "Masqué",
      restore: "Rétabli",
      remove_legal: "Retiré pour une raison légale",
      relabel: "Étiquette corrigée",
      correct_attribution: "Attribution corrigée",
      approve: "Approuvée",
      reject: "Refusée",
      reject_report: "Signalement rejeté",
      uphold: "Décision maintenue",
    },
    // Where a statement the proposal overlaps stands.
    visibilities: {
      public: "Public",
      hidden_pending: "En attente, non public",
      hidden_moderated: "Masqué par la modération",
      removed_legal: "Retiré pour une raison légale",
    },
  },
} as const;
