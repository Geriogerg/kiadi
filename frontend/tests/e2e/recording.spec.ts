import { expect, test } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { header, signIn, WEB } from "./accounts";
import { accessible, CONTRIBUTION, signedUp, work } from "./contributions";
import { breaches, onPage } from "./support";

// Words heard in a video (roadmap S22, ADR-0031): no transcription is connected and the server
// never reads a recording, so the proposal waits for a moderator, who opens the video at the
// moment the contributor gave, hears the words and approves them; the statement then shows its
// moment. The address of the video is invented and never fetched (backend/tests/e2e_server.py).
const MODERATOR_EMAIL = "moderation-e2e@example.org";
const HEARD = "Le car scolaire repassera par le hameau dès la rentrée, je m’y engage ici.";
const FACTS = "La personne prononce ces mots face caméra, de 1:05 à 1:30, avec sa propre voix.";
const GROUND = "Règles de contribution, point 2 : les mots de la personne seulement.";
const { wizard, statuses } = fr.contribution;
const { moderation } = fr;

test("a video is heard at its moment by a moderator, then published with it", async ({
  page,
  request,
  browser,
}) => {
  const found = await breaches(page);
  const who = await signedUp(page, request);
  const video = `https://www.youtube.com/watch?v=E2e${Date.now().toString(36)}`;

  await page.goto("/contribuer");
  await page.getByRole("textbox", { name: wizard.urlLabel }).fill(video);
  await page.getByRole("combobox", { name: wizard.kindLabel }).selectOption("video");
  await page.getByRole("button", { name: wizard.next }).click();
  await page.getByRole("textbox", { name: wizard.textLabel }).fill(HEARD);
  await page.getByRole("textbox", { name: wizard.startLabel }).fill("1:05");
  await page.getByRole("textbox", { name: wizard.endLabel }).fill("1:30");
  await page.getByRole("button", { name: wizard.next }).click();
  await page.getByRole("combobox", { name: wizard.personLabel }).fill("personne");
  await page.getByRole("option", { name: /^Personne A/ }).click();
  await page.getByRole("button", { name: wizard.submit }).click();
  await page.waitForURL(CONTRIBUTION);
  await work(request);
  await expect(page.getByRole("main").getByRole("status")).toContainText(statuses.awaiting_review);
  await expect(page.getByRole("main")).toContainText(
    onPage(fr.contribution.checks.codes.transcription_not_connected),
  );

  // The moderator, in a browser of their own, opens the video at the moment given.
  const context = await browser.newContext({ baseURL: WEB });
  const desk = await context.newPage();
  const watched = await breaches(desk);
  await signIn(desk, request, MODERATOR_EMAIL);
  await header(desk).getByRole("link", { name: fr.account.nav.moderation }).click();
  await desk.waitForURL(`${WEB}/moderation`);
  await desk
    .getByRole("list", { name: moderation.queue.title })
    .locator(":scope > li")
    .filter({ hasText: `@${who.handle}` })
    .getByRole("link")
    .click();
  await desk.waitForURL(/\/moderation\/contribution\/[0-9a-f-]{36}$/);
  const listen = desk.getByRole("link", { name: fr.recording.openAt("1:05") });
  await expect(listen).toHaveAttribute("href", `${video}&t=65`);
  await accessible(desk);

  // Heard there: the contributor's words, with both attestations and both reasons.
  await desk.getByRole("button", { name: moderation.item.preview }).click();
  const toPublish = desk.getByRole("region", { name: moderation.item.toPublish });
  await expect(toPublish).toContainText(HEARD);
  await expect(toPublish).toContainText(onPage(moderation.item.fromContributor));
  await desk.getByRole("checkbox", { name: moderation.attestations.read_at_source }).check();
  await desk.getByRole("checkbox", { name: moderation.attestations.persons_words }).check();
  await desk.getByRole("textbox", { name: moderation.item.facts }).fill(FACTS);
  await desk.getByRole("textbox", { name: moderation.item.ground }).fill(GROUND);
  await desk.getByRole("button", { name: moderation.item.approve }).click();
  await desk.getByRole("link", { name: moderation.item.seePublished }).click();

  // The statement: its words, and its moment, which opens the video there.
  await desk.waitForURL(/\/parole\/[0-9a-f-]{36}/);
  await expect(desk.getByRole("main")).toContainText(HEARD);
  const source = desk.getByRole("region", { name: fr.statement.sourceTitle, exact: true });
  await expect(source).toContainText("1:05 – 1:30");
  await expect(source.getByRole("link", { name: fr.recording.openAt("1:05") })).toHaveAttribute(
    "href",
    `${video}&t=65`,
  );
  await accessible(desk);
  expect(watched).toEqual([]);
  expect(found).toEqual([]);
  await context.close();
});
