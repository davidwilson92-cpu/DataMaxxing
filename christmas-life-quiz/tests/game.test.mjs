import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import sharp from "sharp";
import { once } from "node:events";
import { createApp } from "../server/index.mjs";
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
test("six-player complete game: persistence, privacy, simultaneity, locks, reset and deletion", async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "life-quiz-"));
  const dbPath = path.join(folder, "test.sqlite");
  let service = createApp({ dbPath, secure: false });
  let server = service.app.listen(0, "127.0.0.1");
  await once(server, "listening");
  let base = `http://127.0.0.1:${server.address().port}`;
  const call = async (route, cookie, body, method) => {
    const response = await fetch(base + "/api" + route, {
      method: method || (body ? "POST" : "GET"),
      headers: {
        ...(cookie ? { Cookie: cookie } : {}),
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    let data = await response.json();
    return {
      status: response.status,
      data,
      cookie: response.headers.get("set-cookie")?.split(";")[0],
    };
  };
  try {
    const create = await call("/rooms", null, {});
    assert.equal(create.status, 201);
    const code = create.data.code,
      host = create.cookie,
      route = `/rooms/${code}`;
    assert.equal(code.length, 6);
    const photo = `data:image/jpeg;base64,${(
      await sharp({
        create: { width: 30, height: 30, channels: 3, background: "#abd0ba" },
      })
        .jpeg()
        .toBuffer()
    ).toString("base64")}`;
    const players = await Promise.all(
      Array.from({ length: 6 }, (_, i) =>
        call(route + "/join", null, { name: `Player ${i + 1}`, photo }),
      ),
    );
    assert.ok(players.every((p) => p.status === 201));
    assert.equal((await call(route, null)).status, 401);
    assert.equal((await call(route + "/bank", players[0].cookie)).status, 403);
    const other = await call("/rooms", null, {});
    assert.equal(
      (await call(`/rooms/${other.data.code}`, players[0].cookie)).status,
      401,
    );
    const lobby = (await call(route, players[0].cookie)).data;
    assert.equal(lobby.players.length, 6);
    assert.ok(!JSON.stringify(lobby).includes("Muhammad"));
    assert.ok(!("sources" in lobby));
    assert.equal(
      (await call(route + "/start", players[0].cookie, {})).status,
      403,
    );
    await call(route + "/start", host, {});
    let g = (await call(route, players[0].cookie)).data;
    const epoch = g.epoch;
    assert.equal((await call(route + "/advance", host, {})).status, 409);
    assert.equal(
      (await call(route + "/join", null, { name: "Late", photo })).status,
      400,
    );
    let answers = { "baby-0": { text: "Mohammed" } };
    await call(
      route + "/answers",
      players[0].cookie,
      { epoch, round: 0, answers },
      "PUT",
    );
    assert.equal(
      (await call(route, players[0].cookie)).data.answers["baby-0"].text,
      "Mohammed",
    );
    // Restart the server with the same DB: session and draft survive.
    await new Promise((resolve) => server.close(resolve));
    service.close();
    service = createApp({ dbPath, secure: false });
    server = service.app.listen(0, "127.0.0.1");
    await once(server, "listening");
    base = `http://127.0.0.1:${server.address().port}`;
    assert.equal(
      (await call(route, players[0].cookie)).data.answers["baby-0"].text,
      "Mohammed",
    );
    const recovered = await call(route + "/session", null, {
      key: players[0].data.key,
    });
    assert.equal(recovered.status, 200);
    assert.equal(
      (await call(route, recovered.cookie)).data.playerId,
      players[0].data.id,
    );
    for (let round = 0; round < 5; round++) {
      const key = (await call(route + "/bank", host)).data.rounds[round];
      const perfect = Object.fromEntries(
        key.questions.map((q) => [
          q.id,
          {
            text: q.answer,
            ...(q.years ? { years: q.years.map(String) } : {}),
          },
        ]),
      );
      const submit = (body) =>
        call(route + "/submit", players[0].cookie, {
          epoch,
          round,
          answers: body,
        });
      const first = await submit(perfect);
      assert.equal(first.status, 200);
      assert.equal((await submit({})).data.duplicate, true);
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
      const early = (await call(route, players[0].cookie)).data;
      assert.equal(early.phase, "playing");
      assert.ok(!early.reveal || round > 0);
      assert.equal(early.players[0].scores[round], null);
      const submissions = await Promise.all(
        players
          .slice(1)
          .map((p) =>
            call(route + "/submit", p.cookie, {
              epoch,
              round,
              answers: perfect,
            }),
          ),
      );
      assert.ok(submissions.every((s) => s.status === 200));
      const reveal = (await call(route, host)).data;
      assert.equal(reveal.phase, "reveal");
      assert.ok(reveal.players.every((p) => p.position === 1));
      assert.ok(
        reveal.players.every(
          (p) => p.latest === key.questions.reduce((s, q) => s + q.max, 0),
        ),
      );
      assert.equal(reveal.review.filter((m) => m.review).length, 0);
      if (round === 0) {
        const id = key.questions[0].id;
        assert.equal(
          (
            await call(route + "/override", host, {
              playerId: players[0].data.id,
              round,
              id,
              score: 0.5,
              reason: "Test override",
            })
          ).status,
          200,
        );
        const changed = (await call(route, host)).data;
        assert.equal(
          changed.players.find((p) => p.id === players[0].data.id).position,
          6,
        );
        await call(route + "/override", host, {
          playerId: players[0].data.id,
          round,
          id,
          score: 1,
          reason: "Restore",
        });
      }
      assert.equal((await call(route + "/advance", host, {})).status, 200);
    }
    const final = (await call(route, host)).data;
    assert.equal(final.phase, "finished");
    assert.equal(final.max, 111);
    assert.ok(final.players.every((p) => p.total === 111));
    await call(route + "/reset", host, {});
    const reset = (await call(route, host)).data;
    assert.notEqual(reset.epoch, epoch);
    assert.equal(reset.players[0].total, 0);
    await call(route + "/start", host, {});
    assert.equal(
      (
        await call(route + "/submit", players[0].cookie, {
          epoch,
          round: 0,
          answers: {},
        })
      ).status,
      409,
    );
    await Promise.all(
      players
        .slice(0, 5)
        .map((p) =>
          call(route + "/submit", p.cookie, {
            epoch: reset.epoch,
            round: 0,
            answers: {},
          }),
        ),
    );
    assert.equal((await call(route, host)).data.phase, "playing");
    await call(route + "/remove", host, { id: players[5].data.id });
    assert.equal((await call(route, host)).data.phase, "reveal");
    assert.equal((await call(route, players[5].cookie)).status, 401);
    assert.equal((await call(route, host, null, "DELETE")).status, 200);
    assert.equal((await call(route, host)).status, 404);
    assert.equal(
      service.db
        .prepare("SELECT count(*) AS n FROM rooms WHERE code=?")
        .get(code).n,
      0,
    );
  } finally {
    await new Promise((resolve) => server.close(resolve));
    service.close();
    fs.rmSync(folder, { recursive: true, force: true });
  }
});
