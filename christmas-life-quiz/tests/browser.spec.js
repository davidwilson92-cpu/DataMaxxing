import { test, expect } from "@playwright/test";
import sharp from "sharp";
const baseUrl = process.env.QUIZ_URL || "http://localhost:3000";
test("mobile play, refresh recovery, six browsers, live results and TV view", async ({
  browser,
}) => {
  const hostContext = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
  });
  const host = await hostContext.newPage();
  const errors = [];
  host.on("pageerror", (e) => errors.push(e.message));
  await host.goto(baseUrl);
  await expect(
    host.getByRole("heading", { name: /A whole life/ }),
  ).toBeVisible();
  await host.waitForTimeout(1300);
  await host.screenshot({
    path: "../../work/landing-desktop.png",
    fullPage: true,
  });
  await host.getByRole("button", { name: "Host a game" }).click();
  await expect(
    host.getByRole("heading", { name: "Every good story starts together." }),
  ).toBeVisible();
  const code = new URL(host.url()).searchParams.get("room");
  const image = await sharp({
    create: { width: 100, height: 100, channels: 3, background: "#c5d7b5" },
  })
    .jpeg()
    .toBuffer();
  const contexts = [],
    pages = [];
  for (let i = 0; i < 6; i++) {
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
      isMobile: true,
      hasTouch: true,
    });
    contexts.push(context);
    const page = await context.newPage();
    pages.push(page);
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(`${baseUrl}/?room=${code}`);
    await page.getByLabel("Your name", { exact: true }).fill(`Family ${i + 1}`);
    await page
      .locator("input[type=file]")
      .first()
      .setInputFiles({
        name: "portrait.jpg",
        mimeType: "image/jpeg",
        buffer: image,
      });
    await page.getByRole("button", { name: "Join the family" }).click();
    await expect(page.getByText("You’re in.")).toBeVisible();
  }
  await expect(host.getByText("6 / 20")).toBeVisible();
  await host.screenshot({
    path: "../../work/lobby-desktop.png",
    fullPage: true,
  });
  await host.getByRole("button", { name: "Let’s begin" }).click();
  await expect(
    pages[0].getByRole("heading", { name: "Small names. Big beginnings." }),
  ).toBeVisible({ timeout: 20000 });
  await pages[0].getByLabel("Your answer", { exact: true }).fill("Mohammed");
  await pages[0].waitForTimeout(900);
  await pages[0].reload();
  await expect(pages[0].getByLabel("Your answer", { exact: true })).toHaveValue(
    "Mohammed",
  );
  await pages[0].screenshot({
    path: "../../work/question-mobile.png",
    fullPage: true,
  });
  expect(
    await pages[0].evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBeTruthy();
  for (const page of pages) {
    await page
      .getByRole("button", { name: "Question 20", exact: true })
      .click();
    await page.getByRole("button", { name: "Submit chapter" }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Submit chapter" })
      .click();
  }
  await expect(
    host.getByRole("heading", { name: "A little friendly competition." }),
  ).toBeVisible({ timeout: 20000 });
  await expect(host.locator(".score").first()).toHaveText("1");
  await expect(
    host.getByRole("button", { name: "Next chapter" }),
  ).toBeEnabled();
  await host.getByRole("button", { name: "TV view" }).click();
  await host.waitForTimeout(500);
  const screen = hostContext.pages().at(-1);
  await screen.waitForLoadState();
  await expect(screen.locator(".tv")).toBeVisible();
  await screen.screenshot({
    path: "../../work/tv-desktop.png",
    fullPage: true,
  });
  await host.reload();
  await expect(
    host.getByRole("button", { name: "Next chapter" }),
  ).toBeVisible();
  await host.getByRole("button", { name: "Next chapter" }).click();
  await expect(
    pages[0].getByRole("heading", { name: "Finding the words." }),
  ).toBeVisible({ timeout: 20000 });
  const key = await (await host.request.get(`${baseUrl}/api/rooms/${code}/bank`)).json();
  for (let round = 1; round < 5; round++) {
    const state = await (await pages[0].request.get(`${baseUrl}/api/rooms/${code}`)).json();
    const answers = Object.fromEntries(key.rounds[round].questions.map(q=>[q.id,{text:q.answer,...(q.years?{years:q.years.map(String)}:{})}]));
    await Promise.all(pages.map(async page=>{
      const r=await page.request.post(`${baseUrl}/api/rooms/${code}/submit`,{data:{epoch:state.epoch,round,answers}});
      expect(r.ok()).toBeTruthy();
    }));
    await expect(host.getByRole('button',{name:round===4?'Reveal the winners':'Next chapter'})).toBeEnabled({timeout:20000});
    await host.getByRole('button',{name:round===4?'Reveal the winners':'Next chapter'}).click();
  }
  await expect(host.getByRole('heading',{name:'Here’s to our winners.'})).toBeVisible();
  await host.waitForTimeout(4500);
  await host.screenshot({path:'../../work/finale-desktop.png',fullPage:true});
  await host.getByRole("button", { name: "Delete game", exact: true }).click();
  await host
    .getByRole("dialog")
    .getByRole("button", { name: "Delete game", exact: true })
    .click();
  await expect(
    host.getByRole("heading", { name: /A whole life/ }),
  ).toBeVisible();
  expect(errors).toEqual([]);
  for (const c of contexts) await c.close();
  await hostContext.close();
});
