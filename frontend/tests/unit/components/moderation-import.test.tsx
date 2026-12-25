import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModerationImport } from "@/components/moderation-import";
import { fr } from "@/i18n/fr";
import type { ImportSheet } from "@/lib/paroles";
import { forgetSession } from "@/lib/session";
import {
  DECISION_ID,
  IMPORT_ID,
  importSheet,
  importSide,
  json,
  problem,
  STATEMENT_ID,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const { moderation } = fr;
const { import: texts, item, attestations } = moderation;
const BASE = `http://api.test/v1/moderation/imports/${IMPORT_ID}`;
const FACTS = "Les mots sont ceux du compte rendu, lus à son adresse.";
const GROUND = "Règles de contribution : les mots exacts de la personne, à leur source.";
const DECIDED = {
  contribution_id: IMPORT_ID,
  status: "published",
  statement_id: STATEMENT_ID,
  decision_id: DECISION_ID,
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

/** The desk answers `sheets` in turn (the last one again and again), then `decided`. */
function api(sheets: (ImportSheet | Response)[] = [importSheet()], decided = json(DECIDED)) {
  let read = 0;
  return stubFetch((request) => {
    if (request.method !== "GET") return decided.clone();
    const found = sheets[Math.min(read++, sheets.length - 1)]!;
    return found instanceof Response ? found.clone() : json(found);
  });
}

const posts = (sent: Sent[]) => sent.filter((request) => request.method === "POST");

function write(): void {
  for (const [name, value] of [
    [item.facts, FACTS],
    [item.ground, GROUND],
  ] as const) {
    fireEvent.change(screen.getByRole("textbox", { name }), { target: { value } });
  }
}

describe("ModerationImport", () => {
  it("shows what a correction changes, before and after, and who shares its source", async () => {
    api();
    render(<ModerationImport contributionId={IMPORT_ID} />);

    const changes = await screen.findByRole("list", { name: texts.changes });
    const shown = [...changes.children].map((change) => change.textContent);
    expect(shown).toHaveLength(2);
    expect(shown[0]).toContain(texts.compared.text);
    expect(shown[0]).toContain(importSheet().before.text);
    expect(shown[0]).toContain(importSheet().after.text);
    expect(shown[1]).toContain(texts.compared.source_publisher);
    expect(shown[1]).toContain("Éditeur Exemple");
    expect(shown[1]).toContain(texts.none);
    expect(screen.getByText(texts.sharedBy(12))).toBeTruthy();
    expect(screen.getByText(moderation.imports.heldFor.publisher_unknown)).toBeTruthy();
    expect(screen.queryByText(texts.hidden)).toBeNull();
  });

  it("approves once both reasons and each attestation are given, with what was read", async () => {
    const sent = api([importSheet(), importSheet({ status: "published" })]);
    render(<ModerationImport contributionId={IMPORT_ID} />);

    fireEvent.click(await screen.findByRole("button", { name: item.approve }));
    expect(screen.getByRole("alert").textContent).toBe(item.missingReasons);
    write();
    fireEvent.click(screen.getByRole("button", { name: item.approve }));
    expect(screen.getByRole("alert").textContent).toBe(item.missingAttestations);
    expect(posts(sent)).toEqual([]);
    for (const attestation of Object.values(attestations)) {
      fireEvent.click(screen.getByRole("checkbox", { name: attestation }));
    }
    fireEvent.click(screen.getByRole("button", { name: item.approve }));

    expect(await screen.findByText(texts.published)).toBeTruthy();
    expect(posts(sent)).toEqual([
      {
        url: `${BASE}/approval`,
        method: "POST",
        body: {
          facts: FACTS,
          ground: GROUND,
          seen: "a".repeat(64),
          attestations: ["persons_words", "read_at_source"],
        },
      },
    ]);
    expect(screen.getByRole("link", { name: item.seePublished }).getAttribute("href")).toBe(
      `/parole/${STATEMENT_ID}`,
    );
    expect(await screen.findByText(texts.notWaiting)).toBeTruthy();
    expect(screen.queryByRole("button", { name: item.approve })).toBeNull();
  });

  it("shows a new statement in full, and refuses it without any attestation", async () => {
    const sent = api(
      [importSheet({ kind: "new_statement", changed: [], shared_by: 0 })],
      json({ ...DECIDED, status: "rejected" }),
    );
    render(<ModerationImport contributionId={IMPORT_ID} />);

    expect(await screen.findByText(importSheet().after.text)).toBeTruthy();
    expect(screen.queryByText(importSheet().before.text)).toBeNull();
    expect(screen.queryByRole("list", { name: texts.changes })).toBeNull();
    write();
    fireEvent.click(screen.getByRole("button", { name: item.reject }));

    expect(await screen.findByText(texts.refusedNew)).toBeTruthy();
    expect(posts(sent)).toEqual([
      { url: `${BASE}/rejection`, method: "POST", body: { facts: FACTS, ground: GROUND } },
    ]);
  });

  it("asks for no attestation when only the source changes", async () => {
    const sent = api([
      importSheet({
        kind: "source_change",
        after: importSide({ source_title: "Conseil de canton, séance du matin" }),
        changed: ["source_title"],
        needs: [],
      }),
    ]);
    render(<ModerationImport contributionId={IMPORT_ID} />);

    await screen.findByRole("button", { name: item.approve });
    expect(screen.queryByRole("checkbox")).toBeNull();
    write();
    fireEvent.click(screen.getByRole("button", { name: item.approve }));

    expect(await screen.findByText(texts.sourceUpdated)).toBeTruthy();
    expect(posts(sent)[0]?.body).toMatchObject({ attestations: [] });
  });

  it("says a hidden statement stays hidden, and that some entries can only be refused", async () => {
    api([importSheet({ hidden: true, refusal: "removed_legal" })]);
    render(<ModerationImport contributionId={IMPORT_ID} />);

    expect(await screen.findByText(texts.hidden)).toBeTruthy();
    expect(screen.getByText(texts.refusals.removed_legal)).toBeTruthy();
    expect(screen.queryByRole("button", { name: item.approve })).toBeNull();
    expect(screen.getByRole("button", { name: item.reject })).toBeTruthy();
  });

  // What was attested was about the entry as it was read.
  it("reads the entry again when it changed meanwhile, and forgets what was attested", async () => {
    const sent = api([importSheet()], problem(409));
    render(<ModerationImport contributionId={IMPORT_ID} />);

    await screen.findByRole("button", { name: item.approve });
    write();
    for (const box of screen.getAllByRole("checkbox")) fireEvent.click(box);
    fireEvent.click(screen.getByRole("button", { name: item.approve }));

    expect(await screen.findByText(texts.conflict)).toBeTruthy();
    await waitFor(() => expect(sent.filter((each) => each.method === "GET")).toHaveLength(2));
    for (const box of screen.getAllByRole<HTMLInputElement>("checkbox")) {
      expect(box.checked).toBe(false);
    }
  });

  it("says to sign in again when the session ended", async () => {
    api([problem(401)]);
    render(<ModerationImport contributionId={IMPORT_ID} />);

    expect(await screen.findByRole("link", { name: fr.account.nav.signIn })).toBeTruthy();
  });
});
