import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import sharp from "sharp";
import { once } from "node:events";
import { createApp, upgradeRoom } from "../server/index.mjs";
import { markQuestion, markRound, match } from "../server/marking.mjs";
const bank = JSON.parse(
  fs.readFileSync(new URL("../server/bank.json", import.meta.url)),
);
const q = (answer) =>
  bank.rounds.flatMap((r) => r.questions).find((q) => q.answer === answer);
test("aliases, accents, transposed spelling and distinct answers", () => {
  for (const [given, answer] of [
    ["Mohammed", "Muhammad"],
    ["Sofia", "Sophia"],
    ["Zuckerbrg", "Mark Zuckerberg"],
    ["Brainrot", "Brain rot"],
    ["Synergies", "Synergy"],
    ["THUNBÉRG", "Greta Thunberg"],
  ])
    assert.equal(markQuestion(q(answer), { text: given }).score, 1, given);
  assert.equal(markQuestion(q("Ava"), { text: "Ivy" }).score, 0);
  assert.equal(
    markQuestion(q("George H. W. Bush"), { text: "George W Bush" }).score,
    0,
  );
});
test("partial group scores and matching all people", () => {
  const group = q("Joe Biden and Kamala Harris");
  assert.equal(markQuestion(group, { text: "Biden" }).score, 0.5);
  assert.equal(
    markQuestion(group, { text: "Kamala Harris & Joe Biden" }).score,
    1,
  );
  assert.equal(
    markQuestion(q("Volodymyr Zelenskyy and the Spirit of Ukraine"), {
      text: "Zelensky",
    }).score,
    0.5,
  );
  assert.equal(markQuestion(group, { text: "Trump" }).score, 0);
});
test("team years require a correct name; Alpha matches years one-to-one in either order", () => {
  assert.equal(
    markQuestion(q("Alpha"), { text: "Alpha", years: ["2024", "2010"] }).score,
    4,
  );
  assert.equal(
    markQuestion(q("Alpha"), { text: "Alpha", years: ["2008", "2008"] }).score,
    3,
  );
  assert.equal(
    markQuestion(q("Alpha"), { text: "Empire", years: ["2008", "2026"] }).score,
    0,
  );
  assert.equal(
    markQuestion(q("Synergy"), { text: "synergies", years: ["2012"] }).score,
    2,
  );
  assert.equal(
    markQuestion(q("Synergy"), { text: "synergy", years: ["2013"] }).score,
    1,
  );
});
test("list duplicates and distinct related programme titles", () => {
  const r = bank.rounds[4];
  const values = [
    "Traitors",
    "The Traitors",
    "Traitors Uncloaked",
    "Runaway",
    "Run Away",
    "Small Prophets",
  ];
  const m = markRound(
    r,
    Object.fromEntries(values.map((text, i) => [r.questions[i].id, { text }])),
  );
  assert.deepEqual(
    Object.values(m)
      .slice(0, 6)
      .map((x) => x.score),
    [1, 0, 1, 1, 0, 1],
  );
});
test("legacy games retain drafts, submitted answers and host overrides", () => {
  const r = {
    phase: "reveal",
    bank: structuredClone(bank),
    players: [
      {
        active: true,
        submitted: [true],
        answers: [{ "baby-0": { text: "Mohammed" } }],
        results: [{ "baby-0": { score: 0.5, max: 1, review: false } }],
      },
      {
        active: true,
        submitted: [true],
        answers: [{ "baby-0": { text: "Muhammad" } }],
        results: [],
      },
    ],
  };
  r.bank.rounds[0].title = "My custom baby round";
  const migrated = upgradeRoom(r);
  assert.equal(migrated.phase, "playing");
  assert.equal(migrated.players[0].results[0]["baby-0"].score, 0.5);
  assert.equal(migrated.players[1].results[0]["baby-0"].score, 1);
  assert.equal(migrated.bank.rounds[0].title, "My custom baby round");
});
test("six independent players: fast finish, live scores, privacy, restart, overrides and removal", async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "quiz-independent-"));
  const dbPath = path.join(folder, "quiz.sqlite");
  let service = createApp({ dbPath, secure: false });
  let server = service.app.listen(0, "127.0.0.1");
  await once(server, "listening");
  let base = "http://127.0.0.1:" + server.address().port;
  const call = async (route, cookie, body, method) => {
    const r = await fetch(base + "/api" + route, {
      method: method || (body ? "POST" : "GET"),
      headers: {
        ...(cookie ? { Cookie: cookie } : {}),
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    return {
      status: r.status,
      data: await r.json(),
      cookie: r.headers.get("set-cookie")?.split(";")[0],
    };
  };
  try {
    const created = await call("/rooms", null, {}),
      host = created.cookie,
      route = "/rooms/" + created.data.code;
    const photo =
      "data:image/jpeg;base64," +
      (
        await sharp({
          create: { width: 20, height: 20, channels: 3, background: "#aacbb0" },
        })
          .jpeg()
          .toBuffer()
      ).toString("base64");
    const players = await Promise.all(
      Array.from({ length: 6 }, (_, i) =>
        call(route + "/join", null, { name: "Player " + i, photo }),
      ),
    );
    assert.ok(players.every((p) => p.status === 201));
    assert.equal((await call(route, null)).status, 401);
    assert.equal((await call(route + "/bank", players[0].cookie)).status, 403);
    const another = await call("/rooms", null, {});
    assert.equal(
      (await call("/rooms/" + another.data.code, players[0].cookie)).status,
      401,
    );
    const state = async (i) =>
      (await call(route, i === undefined ? host : players[i].cookie)).data;
    assert.ok(!JSON.stringify(await state(0)).includes("Muhammad"));
    assert.equal(
      (await call(route + "/start", players[0].cookie, {})).status,
      403,
    );
    await call(route + "/start", host, {});
    const epoch = (await state()).epoch;
    const keys = (await call(route + "/bank", host)).data.rounds;
    const perfect = (i) =>
      Object.fromEntries(
        keys[i].questions.map((q) => [
          q.id,
          {
            text: q.answer,
            ...(q.years ? { years: q.years.map(String) } : {}),
          },
        ]),
      );
    const submit = (i, round, answers = perfect(round)) =>
      call(route + "/submit", players[i].cookie, { epoch, round, answers });
    assert.equal((await submit(0, 1)).status, 409);
    assert.equal((await call(route + "/advance", host, {})).status, 409);
    await call(
      route + "/answers",
      players[0].cookie,
      { epoch, round: 0, answers: { "baby-0": { text: "Mohammed" } } },
      "PUT",
    );
    await new Promise((r) => server.close(r));
    service.close();
    service = createApp({ dbPath, secure: false });
    server = service.app.listen(0, "127.0.0.1");
    await once(server, "listening");
    base = "http://127.0.0.1:" + server.address().port;
    assert.equal((await state(0)).answers["baby-0"].text, "Mohammed");
    const recovered = await call(route + "/session", null, {
      key: players[0].data.key,
    });
    assert.equal(recovered.status, 200);
    // One player can complete all five while everyone else stays on round one.
    for (let round = 0; round < 5; round++) {
      assert.equal((await submit(0, round)).status, 200);
      assert.equal((await submit(0, round, {})).data.duplicate, true);
      const fast = await state(0),
        slow = await state(1),
        board = await state();
      assert.equal(fast.round, Math.min(round + 1, 4));
      assert.equal(slow.round, 0);
      assert.equal(fast.playerFinished, round === 4);
      assert.equal(
        board.players.find((p) => p.id === players[0].data.id).completedRounds,
        round + 1,
      );
      assert.equal(
        board.players.find((p) => p.id === players[0].data.id).incomplete,
        round < 4,
      );
      assert.equal(
        board.players.find((p) => p.id === players[0].data.id).latest,
        keys[round].questions.reduce((n, q) => n + q.max, 0),
      );
      assert.equal(fast.reveal.length, 0);
      assert.equal(slow.reveal.length, 0);
      assert.ok(!("results" in fast));
      assert.equal(
        (
          await call(
            route + "/answers",
            players[0].cookie,
            { epoch, round, answers: {} },
            "PUT",
          )
        ).status,
        409,
      );
    }
    assert.equal((await state()).phase, "playing");
    assert.equal(
      (await state()).players.find((p) => p.id === players[0].data.id).total,
      111,
    );
    // An uncertain mark never blocks this player or anyone else.
    const unsure = perfect(0);
    unsure["baby-0"] = { text: "a person I cannot remember" };
    await submit(1, 0, unsure);
    assert.equal((await state(1)).round, 1);
    assert.equal((await state()).reviewPending, true);
    for (let round = 1; round < 5; round++)
      assert.equal((await submit(1, round)).status, 200);
    // Concurrent remaining players and duplicate requests still score once.
    for (let round = 0; round < 5; round++) {
      const done = await Promise.all([2, 3, 4, 5].map((i) => submit(i, round)));
      assert.ok(done.every((r) => r.status === 200));
      const board = await state();
      assert.equal(
        board.reveal.filter((q) => q.round === round).length,
        keys[round].questions.length,
      );
    }
    assert.equal((await state()).allFinished, true);
    assert.equal((await state()).phase, "reveal");
    assert.ok((await state()).players.every((p) => !p.incomplete));
    assert.equal((await call(route + "/advance", host, {})).status, 409);
    await call(route + "/override", host, {
      playerId: players[1].data.id,
      round: 0,
      id: "baby-0",
      score: 1,
      reason: "Host accepted",
    });
    assert.ok(
      (await state()).players.every((p) => p.total === 111 && p.position === 1),
    );
    assert.equal((await call(route + "/advance", host, {})).status, 200);
    assert.equal((await state()).phase, "finished");
    await call(route + "/reset", host, {});
    const reset = await state();
    assert.notEqual(reset.epoch, epoch);
    assert.ok(
      reset.players.every(
        (p) => p.total === 0 && p.completedRounds === 0 && p.incomplete,
      ),
    );
    await call(route + "/start", host, {});
    assert.equal((await submit(0, 0)).status, 409);
    for (let round = 0; round < 5; round++)
      await Promise.all(
        players
          .slice(0, 5)
          .map((p) =>
            call(route + "/submit", p.cookie, {
              epoch: reset.epoch,
              round,
              answers: {},
            }),
          ),
      );
    assert.equal((await state()).allFinished, false);
    await call(route + "/remove", host, { id: players[5].data.id });
    assert.equal((await state()).allFinished, true);
    assert.equal((await call(route, players[5].cookie)).status, 401);
    assert.equal((await call(route, host, null, "DELETE")).status, 200);
    assert.equal((await call(route, host)).status, 404);
  } finally {
    await new Promise((r) => server.close(r));
    service.close();
    fs.rmSync(folder, { recursive: true, force: true });
  }
});
