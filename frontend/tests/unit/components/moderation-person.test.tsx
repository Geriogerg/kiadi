import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModerationPerson } from "@/components/moderation-person";
import { fr } from "@/i18n/fr";
import type { PersonPreview, ProposedPerson } from "@/lib/paroles";
import { forgetSession } from "@/lib/session";
import {
  CONTRIBUTOR,
  DECISION_ID,
  json,
  moderationAppeal,
  PERSON_ID,
  personPreview,
  problem,
  PROPOSED_PERSON_ID,
  PROPOSED_QID,
  proposedPerson,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const { moderation } = fr;
const { person: texts, item } = moderation;
const BASE = `http://api.test/v1/moderation/persons/${PROPOSED_PERSON_ID}`;
const FACTS = "L’élément Wikidata est celui de la maire que la page de la commune montre.";
const GROUND = "Règles de contribution, point 4 : une personne publique, avec sa source.";
const DECIDED = {
  contribution_id: PROPOSED_PERSON_ID,
  status: "published",
  person_id: PERSON_ID,
  decision_id: "66666666-6666-4666-8666-666666666666",
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

interface Answers {
  item?: ProposedPerson | (() => ProposedPerson);
  preview?: PersonPreview | Response;
  acceptance?: Response;
  rejection?: Response;
}

/** The API of the moderation of persons, as these tests need it. */
function api(answers: Answers = {}): Sent[] {
  return stubFetch((request) => {
    if (request.method === "GET") {
      const found = answers.item ?? proposedPerson();
      return json(typeof found === "function" ? found() : found);
    }
    if (request.url.endsWith("/preview")) {
      const read = answers.preview ?? personPreview();
      return read instanceof Response ? read.clone() : json(read);
    }
    if (request.url.endsWith("/acceptance")) return (answers.acceptance ?? json(DECIDED)).clone();
    if (request.url.endsWith("/rejection")) {
      return (
        answers.rejection ?? json({ ...DECIDED, status: "rejected", person_id: null })
      ).clone();
    }
    throw new Error(`unexpected request ${request.url}`);
  });
}

const posts = (sent: Sent[]) => sent.filter((request) => request.method === "POST");

function write(facts: string, ground: string): void {
  fireEvent.change(screen.getByRole("textbox", { name: item.facts }), {
    target: { value: facts },
  });
  fireEvent.change(screen.getByRole("textbox", { name: item.ground }), {
    target: { value: ground },
  });
}

async function readItem(): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole("button", { name: texts.read }));
  return screen.findByRole("region", { name: texts.item });
}

function choose(name: string): void {
  fireEvent.click(screen.getByRole("radio", { name }));
}

describe("ModerationPerson", () => {
  it("shows the proposed person: the name, the role, the page that shows them, the item, who sent it", async () => {
    api();
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);

    const proposal = await screen.findByRole("region", { name: item.proposal });
    expect(proposal.textContent).toContain("Personne B");
    expect(proposal.textContent).toContain("Maire d’une commune fictive.");
    const page = within(proposal).getByRole("link", { name: "https://commune.example/maire" });
    expect(page.getAttribute("href")).toBe("https://commune.example/maire");
    expect(within(proposal).getByRole("link", { name: PROPOSED_QID }).getAttribute("href")).toBe(
      `https://www.wikidata.org/wiki/${PROPOSED_QID}`,
    );
    expect(screen.getByText(item.proposedBy(CONTRIBUTOR, "18 décembre 2026"))).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe(fr.contribution.person.waiting);
    // The field of the item starts with the one the contributor proposed.
    const qid = screen.getByRole("textbox", { name: texts.qid }) as HTMLInputElement;
    expect(qid.value).toBe(PROPOSED_QID);
  });

  it("reads the item the field names, and shows its names, countries and parties", async () => {
    const sent = api();
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);

    const read = await readItem();

    expect(posts(sent)).toEqual([
      { url: `${BASE}/preview`, method: "POST", body: { wikidata_qid: PROPOSED_QID } },
    ]);
    const names = within(read).getByRole("group", { name: texts.displayName });
    expect(
      within(names)
        .getAllByRole("radio")
        .map((radio) => radio.getAttribute("value")),
    ).toEqual(["Personne B", "Personne B. Exemple"]);
    // The name the contributor proposed is chosen when it is one of the item's.
    expect(
      (within(names).getByRole("radio", { name: "Personne B" }) as HTMLInputElement).checked,
    ).toBe(true);
    expect(read.textContent).toContain("P. B.");
    expect(read.textContent).toContain("FR");
    expect(read.textContent).toContain(`Parti fictif${fr.profile.period("2016", null)}`);
  });

  it("accepts under the name and the kind chosen, with both reasons, then links to the person", async () => {
    const sent = api();
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);
    await readItem();

    choose("Personne B. Exemple");
    choose(texts.kinds.politician);
    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("button", { name: texts.accept }));

    expect(await screen.findByText(texts.accepted)).toBeTruthy();
    const added = screen.getByRole("link", { name: texts.seePerson });
    expect(added.getAttribute("href")).toBe(`/personne/${PERSON_ID}`);
    expect(posts(sent).slice(1)).toEqual([
      {
        url: `${BASE}/acceptance`,
        method: "POST",
        body: {
          facts: FACTS,
          ground: GROUND,
          wikidata_qid: PROPOSED_QID,
          display_name: "Personne B. Exemple",
          kind: "politician",
          an_actor_ref: null,
        },
      },
    ]);
  });

  // Third review of S25b: the acceptance names the Assembly reference read, the one kept.
  it("sends the Assembly reference read with the acceptance", async () => {
    const sent = api({ preview: personPreview({ an_actor_ref: "PA999001" }) });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);
    await readItem();
    choose("Personne B");
    choose(texts.kinds.other);
    write(FACTS, GROUND);

    fireEvent.click(screen.getByRole("button", { name: texts.accept }));

    await screen.findByRole("link", { name: texts.seePerson });
    expect(posts(sent).at(-1)?.body).toMatchObject({ an_actor_ref: "PA999001" });
  });

  it("forgets the reading when Wikidata changed the reference since, and says to read it again", async () => {
    const changed = { loc: ["body", "an_actor_ref"], msg: "item_changed", type: "item_changed" };
    const sent = api({ acceptance: problem(409, { errors: [changed] }) });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);
    await readItem();
    choose(texts.kinds.other);
    write(FACTS, GROUND);

    fireEvent.click(screen.getByRole("button", { name: texts.accept }));

    expect((await screen.findByRole("alert")).textContent).toBe(texts.itemChanged);
    expect(screen.queryByRole("region", { name: texts.item })).toBeNull();
    expect(screen.queryByText(item.conflict)).toBeNull();
    expect(sent.filter((request) => request.method === "GET")).toHaveLength(1);
  });

  it("sends no acceptance before both reasons, a name and a kind", async () => {
    const sent = api({ preview: personPreview({ names: ["Personne B. Exemple"] }) });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);
    await readItem();

    fireEvent.click(screen.getByRole("button", { name: texts.accept }));
    expect((await screen.findByRole("alert")).textContent).toBe(item.missingReasons);
    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("button", { name: texts.accept }));
    expect((await screen.findByRole("alert")).textContent).toBe(texts.missingChoice);
    choose("Personne B. Exemple");
    fireEvent.click(screen.getByRole("button", { name: texts.accept }));
    expect((await screen.findByRole("alert")).textContent).toBe(texts.missingChoice);

    expect(posts(sent).map((request) => request.url)).toEqual([`${BASE}/preview`]);
  });

  it("forgets the reading when the item is changed, and reads only a well-formed one", async () => {
    const sent = api();
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);
    await readItem();

    fireEvent.change(screen.getByRole("textbox", { name: texts.qid }), {
      target: { value: "Q0" },
    });
    expect(screen.queryByRole("region", { name: texts.item })).toBeNull();
    expect(screen.queryByRole("button", { name: texts.accept })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: texts.read }));
    expect((await screen.findByRole("alert")).textContent).toBe(texts.badQid);

    fireEvent.change(screen.getByRole("textbox", { name: texts.qid }), {
      target: { value: " q100000003 " },
    });
    fireEvent.click(screen.getByRole("button", { name: texts.read }));
    await screen.findByRole("region", { name: texts.item });
    expect(posts(sent).map((request) => request.body)).toEqual([
      { wikidata_qid: PROPOSED_QID },
      { wikidata_qid: "Q100000003" },
    ]);
  });

  it("drops a reading of the item that comes back after the field was changed", async () => {
    let release: (answer: Response) => void = () => undefined;
    stubFetch((request) => {
      if (request.method === "GET") return json(proposedPerson());
      if (request.url.endsWith("/preview")) {
        return new Promise<Response>((resolve) => {
          release = resolve;
        });
      }
      throw new Error(`unexpected request ${request.url}`);
    });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);
    fireEvent.click(await screen.findByRole("button", { name: texts.read }));
    const field = screen.getByRole("textbox", { name: texts.qid }) as HTMLInputElement;

    fireEvent.change(field, { target: { value: "Q100000003" } });
    release(json(personPreview()));

    await waitFor(() =>
      expect(screen.getByRole("button", { name: texts.read }).getAttribute("aria-disabled")).toBe(
        "false",
      ),
    );
    expect(screen.queryByRole("region", { name: texts.item })).toBeNull();
    expect(screen.queryByRole("button", { name: texts.accept })).toBeNull();
    expect(field.value).toBe("Q100000003");
  });

  it.each([
    [personPreview({ in_wikidata: false, human: false, names: [] }), texts.notInWikidata],
    [personPreview({ human: false }), texts.notHuman],
    [personPreview({ known: { id: PERSON_ID, name: "Personne A" } }), texts.knownOnSite],
    [personPreview({ names: [] }), texts.noName],
    [
      personPreview({
        an_actor_ref: "PA999001",
        reference_known: { id: PERSON_ID, name: "Personne A" },
      }),
      texts.referenceKnown,
    ],
  ])(
    "says why the item read cannot be accepted, and offers only the refusal (%#)",
    async (read, why) => {
      api({ preview: read });
      render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);

      const shown = await readItem();

      expect(shown.textContent).toContain(why);
      expect(screen.queryByRole("button", { name: texts.accept })).toBeNull();
      expect(screen.getByRole("button", { name: item.reject })).toBeTruthy();
    },
  );

  // Review of S25b: the Assembly reference an acceptance keeps is shown, with what it does, so
  // that the moderator checks it on the item; none is said when Wikidata gives none.
  it("shows the Assembly reference an acceptance keeps, and says what it is for", async () => {
    api({ preview: personPreview({ an_actor_ref: "PA999001" }) });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);

    const shown = await readItem();

    expect(shown.textContent).toContain(texts.reference("PA999001"));
    expect(shown.textContent).toContain(texts.referenceHelp);
    // Checked where it comes from: the Assembly's own page of that reference.
    expect(
      within(shown).getByRole("link", { name: texts.referencePage }).getAttribute("href"),
    ).toBe("https://www.assemblee-nationale.fr/dyn/deputes/PA999001");
    cleanup();
    api();
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);
    expect((await readItem()).textContent).not.toContain(texts.referenceHelp);
  });

  it("links to the person who already holds the item", async () => {
    api({ preview: personPreview({ known: { id: PERSON_ID, name: "Personne A" } }) });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);

    const shown = await readItem();

    expect(within(shown).getByRole("link", { name: "Personne A" }).getAttribute("href")).toBe(
      `/personne/${PERSON_ID}`,
    );
  });

  it.each([
    [
      problem(422, {
        errors: [{ loc: ["body", "display_name"], msg: "no", type: "not_a_wikidata_label" }],
      }),
      texts.refusals.not_a_wikidata_label,
    ],
    [
      problem(422, { errors: [{ loc: ["body", "wikidata_qid"], msg: "no", type: "not_a_human" }] }),
      texts.refusals.not_a_human,
    ],
    [problem(409, { existing_id: PERSON_ID }), texts.knownOnSite],
    [problem(503), texts.unreachable],
    [problem(500), item.failed],
  ])("says in words why the acceptance was refused (%#)", async (answer, message) => {
    api({ acceptance: answer });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);
    await readItem();
    choose(texts.kinds.other);
    write(FACTS, GROUND);

    fireEvent.click(screen.getByRole("button", { name: texts.accept }));

    expect((await screen.findByRole("alert")).textContent).toContain(message);
  });

  it("links to the person the site already shows when the acceptance meets them", async () => {
    api({ acceptance: problem(409, { existing_id: PERSON_ID }) });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);
    await readItem();
    choose(texts.kinds.other);
    write(FACTS, GROUND);

    fireEvent.click(screen.getByRole("button", { name: texts.accept }));

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByRole("link").getAttribute("href")).toBe(`/personne/${PERSON_ID}`);
  });

  it.each([PERSON_ID, null])(
    "says the item's Assembly reference is another person's, and keeps the proposal (%s)",
    async (holder) => {
      const taken = { loc: ["body", "wikidata_qid"], msg: "an_reference_taken" };
      const sent = api({
        acceptance: problem(409, {
          existing_id: holder,
          errors: [{ ...taken, type: "an_reference_taken" }],
        }),
      });
      render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);
      await readItem();
      choose(texts.kinds.other);
      write(FACTS, GROUND);

      fireEvent.click(screen.getByRole("button", { name: texts.accept }));

      const alert = await screen.findByRole("alert");
      expect(alert.textContent).toContain(texts.referenceTaken);
      expect(alert.textContent).not.toContain(texts.knownOnSite);
      const links = within(alert).queryAllByRole("link");
      expect(links.map((each) => each.getAttribute("href"))).toEqual(
        holder === null ? [] : [`/personne/${holder}`],
      );
      expect(screen.queryByText(item.conflict)).toBeNull();
      expect(sent.filter((request) => request.method === "GET")).toHaveLength(1);
    },
  );

  it.each([
    [problem(503), texts.unreachable],
    [problem(500), texts.readFailed],
  ])("says the item could not be read (%#)", async (answer, message) => {
    api({ preview: answer });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);

    fireEvent.click(await screen.findByRole("button", { name: texts.read }));

    expect((await screen.findByRole("alert")).textContent).toBe(message);
  });

  it("refuses with both reasons, and says the contributor is told", async () => {
    const sent = api();
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);

    await screen.findByRole("button", { name: item.reject });
    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("button", { name: item.reject }));

    expect(await screen.findByText(item.rejected)).toBeTruthy();
    expect(posts(sent)).toEqual([
      { url: `${BASE}/rejection`, method: "POST", body: { facts: FACTS, ground: GROUND } },
    ]);
  });

  it("shows the contributor's appeal, the decision it contests, and that the answer is final", async () => {
    api({
      item: proposedPerson({
        decisions: [
          {
            id: DECISION_ID,
            action: "reject",
            facts: "Les mots ne sont qu’une partie d’une phrase.",
            ground: "Règles, point 3.",
            attestations: [],
            decided_at: "2026-12-19T09:00:00Z",
          },
        ],
        appeal: moderationAppeal(),
      }),
    });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);

    const appeal = await screen.findByRole("region", { name: moderation.appeal.title });
    expect(appeal.textContent).toContain(moderation.appeal.contests("19 décembre 2026"));
    expect(appeal.textContent).toContain(moderation.appeal.sentOn("20 décembre 2026"));
    expect(appeal.textContent).toContain(moderation.appeal.answer);
    // The contributor's line breaks are kept, as the moderator's are.
    expect(within(appeal).getByText(/deuxième paragraphe/).className).toContain(
      "whitespace-pre-line",
    );
  });

  it("offers only the refusal for the proposal of a deleted account", async () => {
    api({ item: proposedPerson({ account_deleted: true }) });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);

    expect(await screen.findByText(moderation.queue.accountDeleted)).toBeTruthy();
    expect(screen.queryByRole("button", { name: texts.read })).toBeNull();
    expect(screen.getByRole("button", { name: item.reject })).toBeTruthy();
  });

  it("shows the decisions taken, and nothing to decide once decided", async () => {
    api({
      item: proposedPerson({
        status: "rejected",
        decisions: [
          {
            id: "77777777-7777-4777-8777-777777777777",
            action: "reject",
            facts: "Aucune source ne la montre.",
            ground: "Les règles, point 4.",
            attestations: [],
            decided_at: "2026-12-19T09:00:00Z",
          },
        ],
      }),
    });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);

    const decisions = await screen.findByRole("region", { name: item.decisions });
    expect(decisions.textContent).toContain("Aucune source ne la montre.");
    expect(decisions.textContent).toContain(moderation.actions.reject);
    expect(screen.getByText(item.notWaiting)).toBeTruthy();
    expect(screen.queryByRole("button", { name: item.reject })).toBeNull();
  });

  it("reads the proposal again when it changed since, and says so", async () => {
    let reads = 0;
    const sent = api({
      item: () => (++reads === 1 ? proposedPerson() : proposedPerson({ status: "withdrawn" })),
      acceptance: problem(409),
    });
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);
    await readItem();
    choose(texts.kinds.other);
    write(FACTS, GROUND);

    fireEvent.click(screen.getByRole("button", { name: texts.accept }));

    expect(await screen.findByText(item.conflict)).toBeTruthy();
    expect(await screen.findByText(item.notWaiting)).toBeTruthy();
    expect(sent.filter((request) => request.method === "GET")).toHaveLength(2);
  });

  it.each([
    [problem(401), moderation.signedOut],
    [problem(403), moderation.forbidden],
    [problem(404), texts.notFound],
    [problem(503), moderation.unavailable],
  ])("says why the proposal cannot be shown (%#)", async (answer, message) => {
    stubFetch(() => answer.clone());
    render(<ModerationPerson contributionId={PROPOSED_PERSON_ID} />);

    expect(await screen.findByText(message)).toBeTruthy();
  });
});
