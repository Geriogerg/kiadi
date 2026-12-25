import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { isValidElement, type ReactElement, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as resultPage from "@/app/recherche/[id]/page";
import ReportPage, * as reportPage from "@/app/signaler/page";
import TermsPage, * as termsPage from "@/app/cgu/page";
import PrivacyPage, * as privacyPage from "@/app/confidentialite/page";
import ContactPage, * as contactPage from "@/app/contact-dsa/page";
import LegalNoticePage, * as legalNoticePage from "@/app/mentions-legales/page";
import MethodologyPage, * as methodologyPage from "@/app/methodologie/page";
import * as statementPage from "@/app/parole/[id]/page";
import ProfilePage, * as profilePage from "@/app/personne/[id]/page";
import PersonsPage, * as personsPage from "@/app/personnes/page";
import ReplyPage, * as replyPage from "@/app/droit-de-reponse/page";
import SignUpPage, * as signUpPage from "@/app/inscription/page";
import LoginPage, * as loginPage from "@/app/connexion/page";
import LinkPage, * as linkPage from "@/app/connexion/lien/page";
import AccountPage, * as accountPage from "@/app/compte/page";
import ContributePage, * as contributePage from "@/app/contribuer/page";
import MyContributionsPage, * as myContributionsPage from "@/app/compte/contributions/page";
import * as contributionPage from "@/app/compte/contributions/[id]/page";
import RulesPage, * as rulesPage from "@/app/contribuer/regles/page";
import PersonProposalPage, * as personProposalPage from "@/app/contribuer/personne/page";
import ImportPage, * as importPage from "@/app/importer/page";
import ModerationPage, * as moderationPage from "@/app/moderation/page";
import * as moderationItemPage from "@/app/moderation/contribution/[id]/page";
import * as moderationImportPage from "@/app/moderation/import/[id]/page";
import * as moderationBatchPage from "@/app/moderation/lot/[id]/page";
import * as moderationPersonPage from "@/app/moderation/personne/[id]/page";
import * as moderationAppealPage from "@/app/moderation/recours/[id]/page";
import * as moderationReportPage from "@/app/moderation/signalement/[id]/page";
import * as moderationReportsPage from "@/app/moderation/signalements/page";
import * as moderationFeedbackPage from "@/app/moderation/retours/page";
import { ContributionWizard } from "@/components/contribution-wizard";
import { ImportForm } from "@/components/import-form";
import { PersonProposalForm } from "@/components/person-proposal-form";
import { fr } from "@/i18n/fr";
import {
  covered,
  json,
  METHODOLOGY,
  passageId,
  PERSON,
  PERSON_ID,
  problem,
  STATEMENT_ID,
  timeline,
  timelineItem,
  TOPICS,
} from "./support/fixtures";
import { stubFetch, type Sent } from "./support/fetch";

vi.mock("next/server", () => ({ connection: () => Promise.resolve() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  window.history.replaceState(null, "", "/");
});

describe("the result page", () => {
  // A page title ends up in the history, in bookmarks and in shared previews.
  it("never puts the hypothesis in its title", () => {
    expect(resultPage.metadata.title).toBe(fr.result.title);
    expect("generateMetadata" in resultPage).toBe(false);
  });
});

// S36: who the site covers.
describe("the directory of persons", () => {
  const show = async () => render(await PersonsPage());

  it("lists every person covered, and leads to the form that proposes one", async () => {
    const sent = stubFetch(() =>
      json({ persons: [covered(PERSON_ID, "Personne A", 12)], total: 1 }),
    );
    await show();

    expect(personsPage.metadata.title).toBe(fr.persons.title);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.persons.title);
    expect(screen.getByRole("link", { name: "Personne A" })).toBeDefined();
    expect(screen.getByRole("link", { name: fr.persons.propose }).getAttribute("href")).toBe(
      "/contribuer/personne",
    );
    expect(screen.queryByText(fr.persons.cut(1, 1))).toBeNull();
    expect(sent.map((request) => request.url)).toEqual(["http://api.test/v1/persons/covered"]);
  });

  it("says how many persons it leaves out", async () => {
    stubFetch(() => json({ persons: [covered(PERSON_ID, "Personne A", 12)], total: 240 }));
    await show();

    expect(screen.getByText(fr.persons.cut(1, 240))).toBeDefined();
  });

  it("says so when nobody is covered yet, or when the API cannot be reached", async () => {
    stubFetch(() => json({ persons: [], total: 0 }));
    await show();
    expect(screen.getByText(fr.persons.empty)).toBeDefined();

    cleanup();
    stubFetch(() => problem(503));
    await show();
    expect(screen.getByRole("alert").textContent).toBe(fr.persons.error);
  });
});

describe("the methodology page", () => {
  it("shows the methodology document and the method in use", async () => {
    stubFetch(() => json(METHODOLOGY));
    const { container } = render(<MethodologyPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.methodology.title);
    // The conclusion of a search links here ("Voir la formule").
    expect(container.querySelector("h2#conclusion")).not.toBeNull();
    expect(
      screen.getByRole("heading", { level: 2, name: fr.methodology.live.title }),
    ).toBeDefined();
    expect(await screen.findByText("0123456789ab")).toBeDefined();
    expect(methodologyPage.metadata.title).toBe(fr.methodology.title);
  });
});

describe("the statement page", () => {
  // The words of a person never go into a page title either.
  it("has a fixed title", () => {
    expect(statementPage.metadata.title).toBe(fr.statement.title);
    expect("generateMetadata" in statementPage).toBe(false);
  });
});

describe("the right of reply page", () => {
  it("shows the form for the statement of the address, and where the procedure is told", () => {
    window.history.replaceState(null, "", `/droit-de-reponse?parole=${STATEMENT_ID}`);
    render(<ReplyPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.reply.title);
    expect(screen.getByText(fr.reply.intro)).toBeDefined();
    expect(screen.getByRole("button", { name: fr.reply.submit })).toBeDefined();
    expect(screen.getByRole("link", { name: fr.reply.procedure }).getAttribute("href")).toBe(
      "/cgu#droit-de-reponse",
    );
    expect(screen.getByRole("link", { name: fr.reply.privacy }).getAttribute("href")).toBe(
      "/confidentialite#droit-de-reponse",
    );
    expect(replyPage.metadata.title).toBe(fr.reply.title);
    expect("generateMetadata" in replyPage).toBe(false);
  });
});

describe("the report page", () => {
  it("shows the form for the content of the address, and where the procedure is told", () => {
    window.history.replaceState(null, "", `/signaler?passage=${passageId(1)}`);
    render(<ReportPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.report.title);
    expect(screen.getByText(fr.report.intro)).toBeDefined();
    expect(screen.getByText(fr.report.target.passage)).toBeDefined();
    expect(screen.getByRole("button", { name: fr.report.submit })).toBeDefined();
    expect(screen.getByRole("link", { name: fr.report.procedure }).getAttribute("href")).toBe(
      "/contact-dsa",
    );
    expect(screen.getByRole("link", { name: fr.report.privacy }).getAttribute("href")).toBe(
      "/confidentialite#signalement",
    );
    // A fixed title: nothing of the content reported goes into it.
    expect(reportPage.metadata.title).toBe(fr.report.title);
    expect("generateMetadata" in reportPage).toBe(false);
  });
});

describe("the account pages", () => {
  // Nothing typed (an address, a handle) and no token ever goes into a title.
  it.each([
    ["/inscription", signUpPage, fr.account.signUp.title],
    ["/connexion", loginPage, fr.account.login.title],
    ["/connexion/lien", linkPage, fr.account.link.title],
    ["/compte", accountPage, fr.account.page.title],
  ] as const)("%s has a fixed title", (_, module, title) => {
    expect(module.metadata.title).toBe(title);
    expect("generateMetadata" in module).toBe(false);
  });

  it("the sign-up page sends the version of the CGU the site shows", async () => {
    const sent = stubFetch(() => json({ valid_for_s: 900 }, 202));
    render(<SignUpPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.account.signUp.title);
    expect(screen.getByText(fr.account.signUp.intro)).toBeDefined();
    expect(
      screen.getByRole("link", { name: fr.account.signUp.signInInstead }).getAttribute("href"),
    ).toBe("/connexion");
    fireEvent.change(screen.getByRole("textbox", { name: fr.account.emailLabel }), {
      target: { value: "camille@example.org" },
    });
    fireEvent.change(screen.getByRole("textbox", { name: fr.account.signUp.handleLabel }), {
      target: { value: "camille" },
    });
    fireEvent.click(screen.getByRole("checkbox", { name: fr.account.signUp.terms }));
    fireEvent.click(screen.getByRole("button", { name: fr.account.signUp.submit }));

    await screen.findByRole("status");
    // docs/legal/pages/cgu.md: "Version du 23 décembre 2026."
    expect(sent[0]?.body).toMatchObject({ terms_version: "2026-12-23" });
  });

  it("the sign-in page shows the form under one heading", () => {
    render(<LoginPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.account.login.title);
    expect(screen.getByText(fr.account.login.intro)).toBeDefined();
    expect(screen.getByRole("textbox", { name: fr.account.emailLabel })).toBeDefined();
  });

  it("the page of a mailed link waits for its button", () => {
    const sent = stubFetch(() => json({}));
    window.history.replaceState(null, "", "/connexion/lien#jeton-de-test");
    render(<LinkPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.account.link.title);
    expect(screen.getByRole("button", { name: fr.account.link.submit })).toBeDefined();
    expect(sent).toEqual([]);
  });

  it("the account page asks for the account", async () => {
    stubFetch(() => problem(401));
    render(<AccountPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.account.page.title);
    expect(await screen.findByText(fr.account.page.signedOut)).toBeDefined();
  });
});

/** The element of `component` in the tree a page returns (not rendered). */
function wizardOf(
  node: ReactNode,
  component: unknown,
): ReactElement<{ termsVersion: string }> | null {
  if (Array.isArray(node)) {
    return node.map((child: ReactNode) => wizardOf(child, component)).find(Boolean) ?? null;
  }
  if (!isValidElement<{ children?: ReactNode; termsVersion: string }>(node)) return null;
  if (node.type === component) return node;
  return wizardOf(node.props.children, component);
}

describe("the contribution pages", () => {
  // Nothing typed (an address, words, a name) ever goes into a title.
  it.each([
    ["/contribuer", contributePage, fr.contribution.wizard.title],
    ["/compte/contributions", myContributionsPage, fr.contribution.mine.title],
    ["/compte/contributions/[id]", contributionPage, fr.contribution.panel.title],
    ["/contribuer/regles", rulesPage, fr.contribution.rules.title],
    ["/contribuer/personne", personProposalPage, fr.contribution.personForm.title],
  ] as const)("%s has a fixed title", (_, module, title) => {
    expect(module.metadata.title).toBe(title);
    expect("generateMetadata" in module).toBe(false);
  });

  it("the contribution page shows the wizard and links to its rules", async () => {
    stubFetch(() => json({ account: null }));
    render(<ContributePage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
      fr.contribution.wizard.title,
    );
    expect(screen.getByText(fr.contribution.wizard.intro)).toBeDefined();
    expect(
      screen.getByRole("link", { name: fr.contribution.wizard.rules }).getAttribute("href"),
    ).toBe("/contribuer/regles");
    expect(await screen.findByText(fr.contribution.wizard.signedOut)).toBeDefined();
  });

  it("the page of the account's contributions asks for them", async () => {
    const sent = stubFetch(() => json({ items: [], next_cursor: null }));
    render(<MyContributionsPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.contribution.mine.title);
    expect(await screen.findByText(fr.contribution.mine.empty)).toBeDefined();
    expect(sent.map((request) => request.url)).toEqual(["http://api.test/v1/contributions"]);
  });

  it("the rules page shows the document of the rules, and leads back to the wizard", () => {
    const { container } = render(<RulesPage />);

    // docs/contribuer.md: its title is the title of the page.
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.contribution.rules.title);
    expect(container.querySelector("h2#verification")).not.toBeNull();
    expect(
      screen.getByRole("link", { name: fr.contribution.rules.start }).getAttribute("href"),
    ).toBe("/contribuer");
  });

  it("the page to propose a person shows its form, with the CGU of this build", async () => {
    stubFetch(() => json({ account: null }));
    render(<PersonProposalPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
      fr.contribution.personForm.title,
    );
    expect(screen.getByText(fr.contribution.personForm.intro)).toBeDefined();
    expect(await screen.findByText(fr.contribution.personForm.signedOut)).toBeDefined();
    const form = wizardOf(PersonProposalPage(), PersonProposalForm);
    expect(form?.props.termsVersion).toBe("2026-12-23");
  });

  // S37-a82: the upload page of an importer, with the CGU of this build.
  it("the upload page shows its form, with the CGU of this build", async () => {
    stubFetch(() => json({ account: null }));
    render(<ImportPage />);

    expect(importPage.metadata.title).toBe(fr.importer.title);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.importer.title);
    expect(await screen.findByText(fr.importer.signedOut)).toBeDefined();
    expect(wizardOf(ImportPage(), ImportForm)?.props.termsVersion).toBe("2026-12-23");
  });

  it("the account page links to the account's contributions", () => {
    stubFetch(() => problem(401));
    render(<AccountPage />);

    expect(
      screen.getByRole("link", { name: fr.contribution.mine.title }).getAttribute("href"),
    ).toBe("/compte/contributions");
  });

  it("the contribution page accepts again the version of the CGU the site shows", () => {
    // docs/legal/pages/cgu.md: "Version du 23 décembre 2026."
    expect(wizardOf(ContributePage(), ContributionWizard)?.props.termsVersion).toBe("2026-12-23");
  });
});

describe("the moderation pages", () => {
  // A moderator reads words and names there: none ever goes into a title.
  it.each([
    ["/moderation", moderationPage, fr.moderation.title],
    ["/moderation/contribution/[id]", moderationItemPage, fr.moderation.item.title],
    ["/moderation/import/[id]", moderationImportPage, fr.moderation.import.title],
    ["/moderation/lot/[id]", moderationBatchPage, fr.moderation.batch.title],
    ["/moderation/personne/[id]", moderationPersonPage, fr.moderation.person.title],
    ["/moderation/recours/[id]", moderationAppealPage, fr.moderation.statementAppeal.title],
    ["/moderation/signalements", moderationReportsPage, fr.moderation.reports.title],
    ["/moderation/retours", moderationFeedbackPage, fr.moderation.feedback.title],
    ["/moderation/signalement/[id]", moderationReportPage, fr.moderation.report.title],
  ] as const)("%s has a fixed title", (_, module, title) => {
    expect(module.metadata.title).toBe(title);
    expect("generateMetadata" in module).toBe(false);
  });

  it("the moderation page asks for the counts and each list it shows", async () => {
    const counts = {
      held: 0,
      persons: 0,
      statement_appeals: 0,
      open_reports: 0,
      priority_reports: 0,
      unreviewed_feedback: 0,
      held_imports: 0,
      waiting_replies: 0,
      batches: 0,
    };
    const sent = stubFetch((request) =>
      request.url.endsWith("/queue") ? json(counts) : json({ items: [], next_cursor: null }),
    );
    render(<ModerationPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.moderation.title);
    expect(await screen.findByText(fr.moderation.queue.empty)).toBeDefined();
    expect(await screen.findByText(fr.moderation.appeals.empty)).toBeDefined();
    expect(await screen.findByRole("list", { name: fr.moderation.summary.title })).toBeDefined();
    expect(sent.map((request) => request.url).sort()).toEqual([
      "http://api.test/v1/moderation/appeals",
      "http://api.test/v1/moderation/batches",
      "http://api.test/v1/moderation/contributions",
      "http://api.test/v1/moderation/imports",
      "http://api.test/v1/moderation/persons",
      "http://api.test/v1/moderation/queue",
    ]);
  });
});

describe("the legal pages", () => {
  const DRAFT = "Projet de texte, à relire par un juriste avant la mise en ligne.";

  it.each([
    ["mentions-legales", LegalNoticePage, legalNoticePage],
    ["confidentialite", PrivacyPage, privacyPage],
    ["cgu", TermsPage, termsPage],
    ["contact-dsa", ContactPage, contactPage],
  ] as const)(
    "each legal page shows its draft notice and the publisher from the configuration (%s)",
    (name, Page, module) => {
      const blank = render(<Page />);

      expect(
        screen.getAllByRole("heading", { level: 1 }).map((title) => title.textContent),
      ).toEqual([fr.legal.titles[name]]);
      expect(module.metadata.title).toBe(fr.legal.titles[name]);
      expect(screen.getByText(DRAFT)).toBeDefined();
      // Who publishes the site is not written in the repository: unset, the page says so.
      expect(blank.container.textContent).toContain(fr.legal.missing);
      expect(screen.getByRole("link", { name: fr.legal.backHome }).getAttribute("href")).toBe("/");

      cleanup();
      vi.stubEnv("SITE_PUBLISHER", "Association Exemple");
      const configured = render(<Page />);

      expect(configured.container.textContent).toContain("Association Exemple");
      expect(screen.getByText(DRAFT)).toBeDefined();
    },
  );
});

describe("the profile page", () => {
  type Query = Record<string, string | string[] | undefined>;
  const API = `http://api.test/v1/persons/${PERSON_ID}`;

  /** An API that knows "Personne A"; `page` answers the request of the timeline. */
  function api(page: () => Response = () => json(timeline([timelineItem(1)], "next_1"))): Sent[] {
    return stubFetch((request) => {
      if (request.url.startsWith(`${API}/timeline`)) return page();
      if (request.url === `${API}/topics`) return json({ topics: TOPICS });
      return request.url === API ? json(PERSON) : problem(404);
    });
  }

  async function show(query: Query = {}, id = PERSON_ID): Promise<void> {
    const props = { params: Promise.resolve({ id }), searchParams: Promise.resolve(query) };
    render(await ProfilePage(props));
  }

  it("shows who the person is, their themes and their timeline", async () => {
    const sent = api();
    await show();

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Personne A");
    expect(screen.getByRole("link", { name: fr.profile.search }).getAttribute("href")).toBe(
      `/?personne=${PERSON_ID}`,
    );
    const topics = screen.getByRole("region", { name: fr.profile.topics.title });
    expect(within(topics).getAllByRole("listitem")).toHaveLength(2);
    const statements = screen.getByRole("region", { name: fr.profile.timeline.title });
    expect(within(statements).getAllByRole("article")).toHaveLength(1);
    expect(screen.getByRole("link", { name: fr.profile.timeline.next }).getAttribute("href")).toBe(
      `/personne/${PERSON_ID}?curseur=next_1`,
    );
    expect(sent.map((request) => request.url)).toEqual([API, `${API}/topics`, `${API}/timeline`]);
  });

  it("asks the API for the filters of the address", async () => {
    const sent = api();
    await show({ theme: "retraites", du: "2026-01-01", au: "2026-03-10", curseur: "abc" });

    expect(sent.at(-1)!.url).toBe(
      `${API}/timeline?topic=retraites&from=2026-01-01&to=2026-03-10&cursor=abc`,
    );
    expect(screen.getByRole("link", { name: /Retraites/ }).getAttribute("aria-current")).toBe(
      "true",
    );
    expect((screen.getByLabelText(fr.profile.filters.from) as HTMLInputElement).value).toBe(
      "2026-01-01",
    );
  });

  it("ignores a theme the person never talked about", async () => {
    const sent = api();
    await show({ theme: "inconnu", du: "pas-une-date" });

    expect(sent.at(-1)!.url).toBe(`${API}/timeline`);
    expect(screen.queryByRole("link", { name: fr.profile.filters.reset })).toBeNull();
  });

  // The name of a public person may be in a title; their words never are.
  it("has the name of the person as its title, and a fixed one otherwise", async () => {
    api();
    const known = await profilePage.generateMetadata({
      params: Promise.resolve({ id: PERSON_ID }),
    });
    const unknown = await profilePage.generateMetadata({ params: Promise.resolve({ id: "x" }) });

    expect(known.title).toBe(fr.profile.title("Personne A"));
    expect(unknown.title).toBe(fr.profile.fallbackTitle);
  });

  it("says so for a person the API does not show", async () => {
    const sent = api();
    await show({}, "33333333-3333-4333-8333-333333333333");

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.profile.fallbackTitle);
    expect(screen.getByRole("alert").textContent).toBe(fr.profile.notFound);
    expect(screen.getByRole("link", { name: fr.profile.backToSearch }).getAttribute("href")).toBe(
      "/",
    );
    // Nothing else is asked about a person who is not shown.
    expect(sent).toHaveLength(1);
  });

  it("says so when the API cannot be reached", async () => {
    stubFetch(() => {
      throw new TypeError("fetch failed");
    });
    await show();

    expect(screen.getByRole("alert").textContent).toBe(fr.profile.error);
  });

  it("keeps the profile when a page of the timeline is refused", async () => {
    api(() => problem(422));
    await show({ curseur: "perime" });

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Personne A");
    expect(screen.getByRole("alert").textContent).toBe(fr.profile.timeline.error);
    expect(screen.getByRole("link", { name: fr.profile.timeline.first }).getAttribute("href")).toBe(
      `/personne/${PERSON_ID}`,
    );
  });

  // Rendered whole by the server before it answers: the page reads without JavaScript.
  it("is allowed to wait for its data on the server", () => {
    expect(profilePage.instant).toBe(false);
  });
});
