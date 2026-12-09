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
    placeholder: "Cette page est en cours de rédaction.",
    backHome: "Retour à l’accueil",
    conclusionTitle: "Comment la conclusion est calculée",
    conclusionFormula: [
      "La conclusion est calculée par le code à partir des étiquettes des passages affichés, jamais rédigée par un modèle de langage.",
      "Seuls les passages classés « pour » ou « contre » comptent. Le côté majoritaire est celui qui a le plus de passages ; sa part est son nombre de passages divisé par le total des passages « pour » et « contre », en pourcentage entier (une demie est arrondie vers le haut).",
      "À égalité, la part est de 50 % et aucun côté n’est retenu. En dessous de trois passages « pour » ou « contre », aucune conclusion n’est donnée.",
      "Les passages « nuancés » sont comptés et affichés à part ; les passages jugés hors sujet ne sont pas affichés, mais leur nombre est indiqué.",
    ],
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
  report: {
    title: "Signaler un contenu",
    placeholder:
      "Le formulaire de signalement n’est pas encore en ligne. Il sera disponible avant l’ouverture du site au public.",
    back: "Retour à la recherche",
  },
} as const;
