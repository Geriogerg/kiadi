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
    search: "Tester une hypothèse",
    methodology: "Méthodologie",
  },
  footer: {
    label: "Informations sur le site",
    methodology: "Méthodologie",
  },
  home: {
    searchLink: "Tester une hypothèse",
    methodologyLink: "Méthodologie",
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
    title: "Tester une hypothèse",
    intro:
      "Choisissez une personne, écrivez une hypothèse sur ce qu’elle soutient, puis lisez les passages de ses prises de parole qui vont dans ce sens ou à l’encontre.",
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
      `Une phrase affirmative, de ${min} à ${max} caractères. Par exemple : « Il faut repousser l’âge de départ à la retraite. »`,
    hypothesisCount: (count: number, max: number) => `${count} / ${max} caractères`,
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
    statementLink: "Voir la prise de parole",
    statementLinkLabel: (rank: number) => `Voir la prise de parole du passage n°\u00a0${rank}`,
    report: "Signaler",
    reportLabel: (rank: number) => `Signaler le passage n°\u00a0${rank}`,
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
      `${max} caractères au plus. N’y mettez aucune donnée personnelle : il est conservé douze mois et n’est jamais publié.`,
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
    counts: (supports: number, contradicts: number, nuanced: number) =>
      `Pour : ${supports} · Contre : ${contradicts} · Nuancé : ${nuanced}`,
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
      "Ce formulaire sert à signaler une prise de parole ou un passage qui pose problème : propos mal attribué, sorti de son contexte, contenu illicite… Chaque signalement est lu par une personne de l’équipe.",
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
    sent: "Votre signalement est enregistré. Il sera lu par une personne de l’équipe.",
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
        "Un fichier JSON avec tout ce que le site garde de votre compte : adresse, sessions, liens demandés, conditions acceptées, actions.",
      exporting: "Préparation du fichier…",
      exportFile: "compte-paroles.json",
      logout: "Se déconnecter",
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
} as const;
