import { expect, test } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import {
  accessible,
  address,
  CONTRIBUTION,
  propose,
  QUOTED,
  signedUp,
  UNQUOTED,
  work,
} from "./contributions";
import { breaches, onPage } from "./support";

// Contributions (roadmap S24): a statement proposed in the three steps of /contribuer, its
// checks followed on its page, its publication on the contributor's profile (helpers and the
// fictional newspaper: ./contributions.ts).
const { wizard, statuses } = fr.contribution;

test("a valid contribution goes through the wizard to awaiting review", async ({
  page,
  request,
}) => {
  const found = await breaches(page);
  await signedUp(page, request);

  await propose(page, address("resume"), UNQUOTED);
  await page.waitForURL(CONTRIBUTION);
  const status = page.getByRole("main").getByRole("status");
  await expect(status).toContainText(statuses.submitted);
  await accessible(page);
  await work(request);

  // The page reads the contribution again while its checks run: no reload.
  await expect(status).toContainText(statuses.awaiting_review);
  await expect(
    page.getByText(onPage(fr.contribution.checks.codes.outside_quotation_marks)),
  ).toBeVisible();
  // S25: a proposal waiting for a reviewer may still be withdrawn.
  await expect(page.getByRole("button", { name: fr.contribution.panel.withdraw })).toBeVisible();
  await accessible(page);
  expect(found).toEqual([]);
});

test("a refused proposal says why in plain words, at its field", async ({ page, request }) => {
  await signedUp(page, request);

  await propose(page, "https://intranet.local/compte-rendu", QUOTED);

  // Back on the step of the source, the address refused and the reason read with it.
  await expect(page.getByRole("heading", { level: 2 })).toHaveText(wizard.steps.source);
  const url = page.getByRole("textbox", { name: wizard.urlLabel });
  // In the page: the router of the site announces in an alert of its own.
  await expect(page.getByRole("main").getByRole("alert")).toHaveText(
    onPage(fr.contribution.refusals.not_public),
  );
  await expect(url).toHaveAttribute("aria-invalid", "true");
  await expect(url).toBeFocused();
  await accessible(page);
});

test("a published contribution appears on the contributor's profile", async ({ page, request }) => {
  const who = await signedUp(page, request);

  await propose(page, address("cite"), QUOTED);
  await page.waitForURL(CONTRIBUTION);
  await work(request);
  const status = page.getByRole("main").getByRole("status");
  await expect(status).toContainText(statuses.published);
  await page.getByRole("link", { name: fr.contribution.panel.published }).click();
  await expect(page.getByRole("main")).toContainText(onPage(QUOTED));
  // The handle leads to the profile (the header names the account too: "@handle, mon compte").
  const byline = page.getByRole("main").getByRole("link", { name: `@${who.handle}`, exact: true });
  await expect(byline).toBeVisible();

  await byline.click();
  await expect(page).toHaveURL(new RegExp(`/contributeur/${who.handle}$`));
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(`@${who.handle}`);
  await expect(page.getByText(fr.contributor.published(1))).toBeVisible();
  const statements = page.getByRole("region", { name: fr.contributor.statements });
  await expect(statements.getByRole("article")).toHaveCount(1);
  await expect(statements).toContainText(onPage(QUOTED));
  await accessible(page);

  // "Mes contributions" lists it, published.
  await page.goto("/compte/contributions");
  const mine = page.getByRole("list", { name: fr.contribution.mine.title });
  await expect(mine.getByRole("listitem")).toHaveCount(1);
  await expect(mine).toContainText(statuses.published);
  await accessible(page);
});
