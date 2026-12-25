import { expect, test } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { signIn, WEB } from "./accounts";
import { accessible } from "./contributions";
import { breaches, column, HYPOTHESIS, onPage, openMore, search } from "./support";

// Readers' feedback on stance labels, reviewed on the site (roadmap S25c, Q11): a reader finds a
// label wrong; the moderator account of the test API reads it with the search's hypothesis and
// keeps it for the evaluation; it is then listed with the kept ones. Invented comment.
const MODERATOR_EMAIL = "moderation-e2e@example.org";
const texts = fr.moderation.feedback;

test("a reader's feedback is read by a moderator, kept for the evaluation, and listed as kept", async ({
  page,
  request,
  browser,
}) => {
  // Unique to this test: the database outlives a run, and other tests send feedback too.
  const comment = `Retour de test ${Date.now().toString(36)} : ce passage parle d'autre chose.`;
  await search(page, "Personne A");
  const card = column(page, fr.columns.contradicts).getByRole("article").first();
  await openMore(card);
  await card.getByRole("button", { name: fr.feedback.open }).click();
  await card.getByRole("radio", { name: fr.feedback.labels.off_topic }).check();
  await card.getByRole("textbox", { name: fr.feedback.commentLabel }).fill(comment);
  await card.getByRole("button", { name: fr.feedback.submit }).click();
  await expect(card.getByRole("status")).toHaveText(fr.feedback.sent);

  const context = await browser.newContext({ baseURL: WEB });
  const desk = await context.newPage();
  const watched = await breaches(desk);
  await signIn(desk, request, MODERATOR_EMAIL);
  await desk.goto("/moderation/retours");
  const waiting = desk.getByRole("list", { name: texts.waitingTitle });
  const entry = waiting.locator(":scope > li").filter({ hasText: comment });
  await expect(entry).toHaveCount(1);
  await expect(entry).toContainText(HYPOTHESIS);
  await expect(entry).toContainText(fr.feedback.labels.contradicts);
  await expect(entry).toContainText(fr.feedback.labels.off_topic);
  await accessible(desk);
  await entry.getByRole("button", { name: texts.keep }).click();
  await expect(entry).toContainText(onPage(texts.outcomes.kept));
  await expect(entry.getByRole("button")).toHaveCount(0);

  await desk
    .getByRole("group", { name: texts.views })
    .getByRole("button", { name: texts.kept })
    .click();
  const kept = desk
    .getByRole("list", { name: texts.keptTitle })
    .locator(":scope > li")
    .filter({ hasText: comment });
  await expect(kept).toContainText(onPage(texts.outcomes.kept));
  await accessible(desk);
  expect(watched).toEqual([]);
  await context.close();
});
