// Every user-facing string lives here (French UI). Everything shown rests on sourced quotes
// (ADR-0010).
export const fr = {
  app: {
    name: "paroles",
    tagline:
      "Des passages de prises de parole publiques, présentés avec leur source, pour confronter une hypothèse aux textes.",
  },
  home: {
    methodologyLink: "Méthodologie",
  },
  methodology: {
    title: "Méthodologie",
    placeholder: "Cette page est en cours de rédaction.",
    backHome: "Retour à l’accueil",
  },
} as const;
