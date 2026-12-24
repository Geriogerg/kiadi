import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Activity } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModerationItem } from "@/components/moderation-item";
import { fr } from "@/i18n/fr";
import type { HeldContribution, Preview } from "@/lib/paroles";
import { forgetSession } from "@/lib/session";
import {
  CONTRIBUTION_ID,
  CONTRIBUTOR,
  DECISION_ID,
  json,
  moderationAppeal,
  PAGE_URL,
  preview,
  problem,
  reviewItem,
  STATEMENT_ID,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const { moderation } = fr;
const { item: texts } = moderation;
const BASE = `http://api.test/v1/moderation/contributions/${CONTRIBUTION_ID}`;
const FACTS = "La personne parle à la première personne, dans un entretien.";
const GROUND = "Règles de contribution, point 2 : les mots de la personne.";
const DECIDED = {
  contribution_id: CONTRIBUTION_ID,
  status: "published",
  statement_id: STATEMENT_ID,
  decision_id: "66666666-6666-4666-8666-666666666666",
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

interface Answers {
  item?: HeldContribution | (() => HeldContribution);
  preview?: Preview;
  approval?: Response;
  rejection?: Response;
}

/** The API of the moderation, as these tests need it. */
function api(answers: Answers = {}): Sent[] {
  return stubFetch((request) => {
    if (request.method === "GET") {
      const item = answers.item ?? reviewItem();
      return json(typeof item === "function" ? item() : item);
    }
    if (request.url.endsWith("/preview")) return json(answers.preview ?? preview());
    if (request.url.endsWith("/approval")) return (answers.approval ?? json(DECIDED)).clone();
    if (request.url.endsWith("/rejection")) {
      return (
        answers.rejection ?? json({ ...DECIDED, status: "rejected", statement_id: null })
      ).clone();
    }
    throw new Error(`unexpected request ${request.url}`);
  });
}

const posts = (sent: Sent[]) => sent.filter((request) => request.method === "POST");

function write(facts: string, ground: string): void {
  fireEvent.change(screen.getByRole("textbox", { name: texts.facts }), {
    target: { value: facts },
  });
  fireEvent.change(screen.getByRole("textbox", { name: texts.ground }), {
    target: { value: ground },
  });
}

async function readCopy(): Promise<void> {
  fireEvent.click(await screen.findByRole("button", { name: texts.preview }));
  await screen.findByRole("region", { name: texts.toPublish });
}

describe("ModerationItem", () => {
  it("shows the held contribution: its words, its source, who sent it, its checks, its copy", async () => {
    api();
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);

    const words = await screen.findByText(reviewItem().entry.text);
    expect(words.getAttribute("lang")).toBe("fr");
    expect(screen.getByRole("link", { name: "Personne A" }).getAttribute("href")).toBe(
      `/personne/${reviewItem().person?.id}`,
    );
    expect(screen.getAllByRole("link", { name: PAGE_URL })[0]?.getAttribute("href")).toBe(PAGE_URL);
    expect(screen.getByText(texts.proposedBy(CONTRIBUTOR, "18 décembre 2026"))).toBeTruthy();
    const checks = screen.getByRole("list", { name: texts.checks });
    expect(checks.textContent).toContain(fr.contribution.checks.codes.outside_quotation_marks);
    expect(checks.textContent).toContain(fr.contribution.checks.kinds.publisher_allowlist);
    const copy = screen.getByRole("region", { name: texts.copy });
    expect(copy.textContent).toContain(texts.copyRead("18 décembre 2026"));
  });

  // S22: a moderator listens to a recording at the moment the contributor gave.
  it("opens a held video at its moment, and writes the moment of any other recording", async () => {
    const video = "https://www.youtube.com/watch?v=VideoFictiv1";
    const held = (url: string) =>
      reviewItem({
        entry: { ...reviewItem().entry, source_url: url, source_kind: "video", spoken_at: null },
      });
    const moment = (url: string) => ({ ...held(url).entry, start_ms: 65_000, end_ms: 90_000 });
    api({ item: { ...held(video), entry: moment(video) } });
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);

    const listen = await screen.findByRole("link", { name: fr.recording.openAt("1:05") });
    expect(listen.getAttribute("href")).toBe(`${video}&t=65`);
    expect(screen.getByText("1:05 – 1:30")).toBeTruthy();

    cleanup();
    const elsewhere = "https://www.dailymotion.com/video/x0fictif";
    api({ item: { ...held(elsewhere), entry: moment(elsewhere) } });
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);

    expect(await screen.findByText("1:05 – 1:30")).toBeTruthy();
    expect(screen.queryByRole("link", { name: fr.recording.openAt("1:05") })).toBeNull();
  });

  it("names every reason the checks held the words for, in the checks and in the reading", async () => {
    const { codes } = fr.contribution.checks;
    const cut = {
      kind: "text_match",
      result: "needs_review",
      code: "elided",
    } as const;
    api({
      item: reviewItem({
        checks: [{ ...cut, details: { also: ["outside_quotation_marks"], method: "m/1" } }],
      }),
      preview: preview({ findings: [{ ...cut, also: ["outside_quotation_marks"] }] }),
    });
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);

    const checks = await screen.findByRole("list", { name: texts.checks });
    expect(checks.textContent).toContain(`${codes.elided} ${codes.outside_quotation_marks}`);
    await readCopy();
    const findings = screen.getByRole("region", { name: texts.findings });
    expect(findings.textContent).toContain(`${codes.elided} ${codes.outside_quotation_marks}`);
  });

  // Next keeps the page, hidden, when the moderator leaves it, and shows the same one again
  // (cacheComponents): what was read of the copy then, and attested, is read again.
  it("forgets the reading of the copy when the page is shown again", async () => {
    const sent = api();
    const page = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <ModerationItem contributionId={CONTRIBUTION_ID} />
      </Activity>
    );
    const { rerender } = render(page("visible"));
    await readCopy();
    fireEvent.click(screen.getByRole("checkbox", { name: moderation.attestations.persons_words }));

    rerender(page("hidden"));
    rerender(page("visible"));

    await waitFor(() => expect(sent.filter((each) => each.method === "GET")).toHaveLength(2));
    await waitFor(() => expect(screen.queryByRole("region", { name: texts.toPublish })).toBeNull());
    await readCopy();
    expect(
      (
        screen.getByRole("checkbox", {
          name: moderation.attestations.persons_words,
        }) as HTMLInputElement
      ).checked,
    ).toBe(false);
  });

  it("leaves nothing of the earlier reading to approve on while, or after, it is read again", async () => {
    let gets = 0;
    let release: (answer: Response) => void = () => undefined;
    stubFetch((request) => {
      if (request.method === "GET") {
        gets += 1;
        if (gets === 1) return json(reviewItem());
        return new Promise<Response>((resolve) => {
          release = resolve;
        });
      }
      if (request.url.endsWith("/preview")) return json(preview());
      throw new Error(`unexpected request ${request.url}`);
    });
    const page = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <ModerationItem contributionId={CONTRIBUTION_ID} />
      </Activity>
    );
    const { rerender } = render(page("visible"));
    await readCopy();
    fireEvent.click(screen.getByRole("checkbox", { name: moderation.attestations.persons_words }));

    rerender(page("hidden"));
    rerender(page("visible"));

    // Shown again, before the contribution is read again: no reading, no approval.
    expect(screen.queryByRole("region", { name: texts.toPublish })).toBeNull();
    expect(screen.queryByRole("button", { name: texts.approve })).toBeNull();
    await waitFor(() => expect(gets).toBe(2));
    release(problem(500));
    expect(await screen.findByText(texts.reloadFailed)).toBeTruthy();
    expect(screen.queryByRole("region", { name: texts.toPublish })).toBeNull();
    expect(screen.queryByRole("button", { name: texts.approve })).toBeNull();
  });

  it("keeps a reading of the copy asked while the contribution is read again", async () => {
    let gets = 0;
    let release: (answer: Response) => void = () => undefined;
    stubFetch((request) => {
      if (request.method === "GET") {
        gets += 1;
        if (gets === 1) return json(reviewItem());
        return new Promise<Response>((resolve) => {
          release = resolve;
        });
      }
      if (request.url.endsWith("/preview")) return json(preview());
      return problem(409); // the approval: changed since its reading
    });
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);
    await readCopy();
    fireEvent.click(screen.getByRole("checkbox", { name: moderation.attestations.persons_words }));
    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("button", { name: texts.approve }));
    expect(await screen.findByText(texts.conflict)).toBeTruthy();
    await waitFor(() => expect(gets).toBe(2));

    await readCopy(); // while the contribution is read again
    release(json(reviewItem()));

    await waitFor(() => expect(screen.queryByText(texts.loading)).toBeNull());
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.getByRole("region", { name: texts.toPublish })).toBeTruthy();
  });

  it("keeps the contribution shown when reading it again after a decision fails", async () => {
    let gets = 0;
    stubFetch((request) => {
      if (request.method === "GET") {
        gets += 1;
        return gets === 1 ? json(reviewItem()) : problem(500);
      }
      return json({ ...DECIDED, status: "rejected", statement_id: null });
    });
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);
    await screen.findByText(reviewItem().entry.text);

    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("button", { name: texts.reject }));

    expect(await screen.findByText(texts.rejected)).toBeTruthy();
    expect(await screen.findByText(texts.reloadFailed)).toBeTruthy();
    expect(screen.getByText(reviewItem().entry.text)).toBeTruthy();
  });

  it("shows the statements it overlaps, and the decisions already taken", async () => {
    api({
      item: reviewItem({
        status: "rejected",
        overlaps: [{ id: STATEMENT_ID, text: "Les petites pensions.", visibility: "public" }],
        decisions: [
          {
            id: "66666666-6666-4666-8666-666666666666",
            action: "reject",
            facts: "Des mots d’une autre personne.\nLe passage est une question.",
            ground: "Règles, point 1.",
            attestations: [],
            decided_at: "2026-12-19T09:00:00Z",
          },
        ],
      }),
    });
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);

    const overlaps = await screen.findByRole("region", { name: texts.overlaps });
    expect(overlaps.textContent).toContain(moderation.visibilities.public);
    expect(within(overlaps).getByRole("link").getAttribute("href")).toBe(`/parole/${STATEMENT_ID}`);
    const decisions = screen.getByRole("region", { name: texts.decisions });
    expect(decisions.textContent).toContain(moderation.actions.reject);
    expect(decisions.textContent).toContain("Des mots d’une autre personne.");
    // The moderator's line breaks are kept.
    const facts = within(decisions).getByText(/Le passage est une question/);
    expect(facts.className).toContain("whitespace-pre-line");
    expect(within(decisions).getByText("Règles, point 1.").className).toContain(
      "whitespace-pre-line",
    );
    expect(decisions.textContent).toContain("Règles, point 1.");
    // Decided: nothing more to decide.
    expect(screen.getByText(texts.notWaiting)).toBeTruthy();
    expect(screen.queryByRole("button", { name: texts.reject })).toBeNull();
  });

  it("reads the kept copy again, and shows what an approval would publish and what to attest", async () => {
    const sent = api();
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);

    await readCopy();

    const published = screen.getByRole("region", { name: texts.toPublish });
    expect(published.textContent).toContain(preview().basis.text);
    expect(published.textContent).toContain(texts.fromPage);
    const page = screen.getByRole("region", { name: texts.page });
    expect(page.textContent).toContain(preview().page[1]);
    expect(
      screen.getByRole("checkbox", { name: moderation.attestations.persons_words }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("checkbox", { name: moderation.attestations.read_at_source }),
    ).toBeNull();
    expect(posts(sent).map((request) => request.url)).toEqual([`${BASE}/preview`]);
  });

  it("approves with the words the preview showed, what is attested and both reasons", async () => {
    const sent = api();
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);
    await readCopy();

    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("checkbox", { name: moderation.attestations.persons_words }));
    fireEvent.click(screen.getByRole("button", { name: texts.approve }));

    const done = await screen.findByRole("link", { name: texts.seePublished });
    expect(done.getAttribute("href")).toBe(`/parole/${STATEMENT_ID}`);
    expect(posts(sent).slice(1)).toEqual([
      {
        url: `${BASE}/approval`,
        method: "POST",
        body: {
          facts: FACTS,
          ground: GROUND,
          expected_text: preview().basis.text,
          attestations: ["persons_words"],
        },
      },
    ]);
  });

  it("sends no approval before every attestation and both reasons", async () => {
    const sent = api();
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);
    await readCopy();

    fireEvent.click(screen.getByRole("button", { name: texts.approve }));
    expect((await screen.findByRole("alert")).textContent).toBe(texts.missingReasons);
    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("button", { name: texts.approve }));
    expect((await screen.findByRole("alert")).textContent).toBe(texts.missingAttestations);

    expect(posts(sent).map((request) => request.url)).toEqual([`${BASE}/preview`]);
  });

  it("says the copy could not be read again when the reading fails", async () => {
    stubFetch((request) => (request.method === "GET" ? json(reviewItem()) : problem(500)));
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);

    fireEvent.click(await screen.findByRole("button", { name: texts.preview }));

    expect((await screen.findByRole("alert")).textContent).toBe(texts.previewFailed);
  });

  it("says in words why no approval can publish it, and offers only the refusal", async () => {
    api({
      preview: preview({
        basis: {
          approvable: false,
          text: null,
          from_page: null,
          needs: [],
          refusal: "contradicted",
        },
      }),
    });
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);

    fireEvent.click(await screen.findByRole("button", { name: texts.preview }));

    expect(await screen.findByText(moderation.refusals.contradicted)).toBeTruthy();
    expect(screen.queryByRole("button", { name: texts.approve })).toBeNull();
    expect(screen.getByRole("button", { name: texts.reject })).toBeTruthy();
  });

  it("refuses with both reasons, and says the contributor is told", async () => {
    const sent = api();
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);

    await screen.findByRole("button", { name: texts.reject });
    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("button", { name: texts.reject }));

    expect(await screen.findByText(texts.rejected)).toBeTruthy();
    expect(posts(sent)).toEqual([
      { url: `${BASE}/rejection`, method: "POST", body: { facts: FACTS, ground: GROUND } },
    ]);
  });

  it("shows the contributor's appeal, the decision it contests, and that the answer is final", async () => {
    api({
      item: reviewItem({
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
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);

    const appeal = await screen.findByRole("region", { name: moderation.appeal.title });
    expect(appeal.textContent).toContain(moderation.appeal.contests("19 décembre 2026"));
    expect(appeal.textContent).toContain(moderation.appeal.sentOn("20 décembre 2026"));
    expect(appeal.textContent).toContain(moderation.appeal.answer);
    // The contributor's line breaks are kept, as the moderator's are.
    expect(within(appeal).getByText(/deuxième paragraphe/).className).toContain(
      "whitespace-pre-line",
    );
  });

  it("offers only the refusal for the contribution of a deleted account", async () => {
    api({ item: reviewItem({ account_deleted: true }) });
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);

    expect(await screen.findByText(moderation.queue.accountDeleted)).toBeTruthy();
    expect(screen.queryByRole("button", { name: texts.preview })).toBeNull();
    expect(screen.getByRole("button", { name: texts.reject })).toBeTruthy();
  });

  it("reads the contribution again when it changed since the preview, and says so", async () => {
    let reads = 0;
    const sent = api({
      item: () => (++reads === 1 ? reviewItem() : reviewItem({ status: "withdrawn" })),
      approval: problem(409),
    });
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);
    await readCopy();
    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("checkbox", { name: moderation.attestations.persons_words }));

    fireEvent.click(screen.getByRole("button", { name: texts.approve }));

    expect(await screen.findByText(texts.conflict)).toBeTruthy();
    expect(await screen.findByText(texts.notWaiting)).toBeTruthy();
    expect(sent.filter((request) => request.method === "GET")).toHaveLength(2);
  });

  it.each([
    [problem(401), moderation.signedOut],
    [problem(403), moderation.forbidden],
    [problem(404), texts.notFound],
    [problem(503), moderation.unavailable],
  ])("says why the contribution cannot be shown (%#)", async (answer, message) => {
    stubFetch(() => answer.clone());
    render(<ModerationItem contributionId={CONTRIBUTION_ID} />);

    expect(await screen.findByText(message)).toBeTruthy();
  });
});
