import express from "express";
import helmet from "helmet";
import { rateLimit } from "express-rate-limit";
import { DatabaseSync } from "node:sqlite";
import { randomBytes, createHash, randomInt } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import sharp from "sharp";
import QRCode from "qrcode";
import { z } from "zod";
import { markRound, sum } from "./marking.mjs";
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const defaultBank = JSON.parse(
  fs.readFileSync(path.join(root, "server/bank.json"), "utf8"),
);
const token = () => randomBytes(32).toString("base64url");
const hash = (s) =>
  createHash("sha256")
    .update(s || "")
    .digest("hex");
const fail = (message, status = 400) => {
  throw Object.assign(new Error(message), { status });
};
const answerSchema = z.record(
  z.string().max(50),
  z.object({
    text: z.string().max(300).default(""),
    years: z.array(z.string().max(4)).max(2).optional(),
  }),
);
const questionSchema = z.object({
  id: z
    .string()
    .regex(/^[a-z0-9-]+$/)
    .max(50),
  label: z.string().max(80).optional(),
  clue: z.string().max(500),
  answer: z.string().min(1).max(300),
  aliases: z.array(z.string().min(1).max(300)).max(40),
  max: z.number().int().min(1).max(8),
  years: z.array(z.number().int().min(1900).max(2100)).min(1).max(2).optional(),
  components: z
    .array(z.array(z.string().min(1).max(100)).min(1).max(10))
    .max(6)
    .optional(),
});
export const nextRound = (p) => {
  const i = Array.from({ length: 5 }, (_, i) => i).find((i) => !p.submitted[i]);
  return i === undefined ? 5 : i;
};
const oldTitles = [
  "Small names. Big beginnings.",
  "Finding the words.",
  "A little ambition.",
  "Making sense of the world.",
  "And finally, feet up.",
];
const titles = [
  "Baby names",
  "Oxford Word of the Year",
  "The Apprentice",
  "TIME Person of the Year",
  "Television",
];
export function upgradeRoom(r) {
  r.bank.rounds.forEach((rd, i) => {
    if (rd.title === oldTitles[i]) rd.title = titles[i];
  });
  if (r.phase !== "lobby") {
    for (const p of r.players)
      for (let i = 0; i < 5; i++)
        if (p.submitted[i] && !p.results[i])
          p.results[i] = markRound(r.bank.rounds[i], p.answers[i] || {});
    const players = r.players.filter((p) => p.active);
    if (r.phase !== "finished")
      r.phase =
        players.length && players.every((p) => nextRound(p) === 5)
          ? "reveal"
          : "playing";
  }
  return r;
}
export function createApp({
  dbPath = process.env.DB_PATH || path.join(root, "data/quiz.sqlite"),
  secure = process.env.NODE_ENV === "production",
} = {}) {
  fs.mkdirSync(path.dirname(dbPath), { recursive: true });
  const db = new DatabaseSync(dbPath);
  db.exec(
    "PRAGMA journal_mode=WAL; PRAGMA secure_delete=ON; CREATE TABLE IF NOT EXISTS rooms(code TEXT PRIMARY KEY, state TEXT NOT NULL)",
  );
  const app = express();
  app.set("trust proxy", 1);
  app.use(
    helmet({
      contentSecurityPolicy: {
        directives: {
          defaultSrc: ["'self'"],
          scriptSrc: ["'self'"],
          styleSrc: ["'self'", "'unsafe-inline'"],
          imgSrc: ["'self'", "data:", "blob:"],
          connectSrc: ["'self'"],
          objectSrc: ["'none'"],
          frameAncestors: ["'none'"],
        },
      },
      strictTransportSecurity: secure ? undefined : false,
    }),
  );
  app.use(express.json({ limit: "3mb" }));
  app.use(
    "/api",
    rateLimit({
      windowMs: 60000,
      limit: 1500,
      standardHeaders: "draft-8",
      legacyHeaders: false,
    }),
  );
  app.use("/api", (req, res, next) => {
    res.set("Cache-Control", "no-store");
    if (
      !["GET", "HEAD"].includes(req.method) &&
      req.get("origin") &&
      req.get("origin") !== `${req.protocol}://${req.get("host")}`
    )
      return res.status(403).json({ error: "Request origin not allowed" });
    next();
  });
  const streams = new Map();
  const load = (code) => {
    const row = db.prepare("SELECT state FROM rooms WHERE code=?").get(code);
    if (!row) fail("This room does not exist or has been deleted.", 404);
    return upgradeRoom(JSON.parse(row.state));
  };
  const save = (r) => {
    r.version++;
    db.prepare("INSERT OR REPLACE INTO rooms VALUES(?,?)").run(
      r.code,
      JSON.stringify(r),
    );
    for (const s of streams.get(r.code) || [])
      s.write(`data: ${r.version}\n\n`);
  };
  const cookie = (res, code, value) =>
    res.cookie(`quiz_${code}`, value, {
      httpOnly: true,
      secure,
      sameSite: "strict",
      path: "/api",
      maxAge: 30 * 86400000,
    });
  const auth = (req, r) => {
    const val = (req.headers.cookie || "")
      .split(";")
      .map((x) => x.trim())
      .find((x) => x.startsWith(`quiz_${r.code}=`))
      ?.split("=")[1];
    const h = hash(val);
    if (h === r.host) return { role: "host" };
    if (h === r.screen) return { role: "screen" };
    const p = r.players.find((p) => p.key === h);
    if (p?.active) return { role: "player", player: p };
    fail("Please rejoin this room.", 401);
  };
  const host = (req, r) => {
    const a = auth(req, r);
    if (a.role !== "host") fail("Host access required.", 403);
    return a;
  };
  const active = (r) => r.players.filter((p) => p.active);
  const totals = (r) =>
    Object.fromEntries(
      active(r).map((p) => [p.id, p.results.reduce((n, m) => n + sum(m), 0)]),
    );
  const snapshot = (r) => {
    r.previousTotals = totals(r);
  };
  const closeIfReady = (r) => {
    if (r.phase !== "lobby" && r.phase !== "finished")
      r.phase =
        active(r).length && active(r).every((p) => nextRound(p) === 5)
          ? "reveal"
          : "playing";
  };
  const rank = (values) =>
    Object.fromEntries(
      Object.entries(values).map(([id, n]) => [
        id,
        1 + Object.values(values).filter((v) => v > n).length,
      ]),
    );
  const publicState = (r, a) => {
    const current = a.player
      ? Math.min(nextRound(a.player), 4)
      : Math.min(...active(r).map((p) => Math.min(nextRound(p), 4)), 4);
    const points = totals(r),
      positions = rank(points),
      previous = rank(r.previousTotals || points);
    const max = r.bank.rounds
      .flatMap((x) => x.questions)
      .reduce((s, q) => s + q.max, 0);
    const closedRounds = r.bank.rounds.map(
      (_, i) => active(r).length > 0 && active(r).every((p) => p.submitted[i]),
    );
    const reviewPending = active(r).some((p) =>
      p.results.some((m) => Object.values(m || {}).some((x) => x.review)),
    );
    return {
      code: r.code,
      epoch: r.epoch,
      version: r.version,
      phase: r.phase,
      round: current,
      role: a.role,
      playerId: a.player?.id,
      playerFinished: !!a.player && nextRound(a.player) === 5,
      available: max,
      max,
      reviewPending,
      allFinished:
        active(r).length > 0 && active(r).every((p) => nextRound(p) === 5),
      rounds: r.bank.rounds.map((round, i) => ({
        stage: round.stage,
        title: round.title,
        note: round.note,
        kind: round.kind,
        max: round.questions.reduce((s, q) => s + q.max, 0),
        count: round.questions.length,
        ...(i === current &&
        r.phase !== "lobby" &&
        (!a.player || !a.player.submitted[i])
          ? {
              questions: round.questions.map((q) => ({
                id: q.id,
                label: q.label,
                clue: round.kind === "list" ? "" : q.clue,
                yearCount: q.years?.length,
                max: q.max,
              })),
            }
          : {}),
      })),
      players: active(r).map((p) => ({
        id: p.id,
        name: p.name,
        photo: p.photo,
        connected:
          Date.now() - (presence.get(r.code + ":" + p.id) || 0) < 35000,
        submitted: nextRound(p) === 5,
        completedRounds: nextRound(p),
        currentRound: Math.min(nextRound(p) + 1, 5),
        incomplete: nextRound(p) < 5,
        position: positions[p.id],
        change: (previous[p.id] || positions[p.id]) - positions[p.id],
        scores: r.bank.rounds.map((_, i) =>
          p.submitted[i] ? sum(p.results[i]) : null,
        ),
        total: points[p.id],
        latest: sum(p.results[nextRound(p) - 1]),
        available: r.bank.rounds
          .slice(0, nextRound(p))
          .reduce(
            (n, rd) => n + rd.questions.reduce((v, q) => v + q.max, 0),
            0,
          ),
        reviewPending: p.results.some((m) =>
          Object.values(m || {}).some((x) => x.review),
        ),
      })),
      ...(a.player
        ? {
            answers: a.player.answers[current] || {},
            submitted: !!a.player.submitted[current],
          }
        : {}),
      reveal: r.bank.rounds.flatMap((round, i) =>
        closedRounds[i]
          ? round.questions.map((q) => ({
              id: q.id,
              answer: q.answer,
              years: q.years,
              clue: q.clue,
              label: round.stage + (q.label ? " · " + q.label : ""),
              round: i,
            }))
          : [],
      ),
      ...(a.role === "host"
        ? {
            sources: r.bank.sources,
            review: active(r).flatMap((p) =>
              p.results.flatMap((result, i) =>
                Object.entries(result || {}).map(([id, m]) => ({
                  playerId: p.id,
                  name: p.name,
                  round: i,
                  id,
                  text: p.answers[i]?.[id]?.text || "",
                  ...m,
                })),
              ),
            ),
          }
        : {}),
    };
  };
  const presence = new Map();
  app.get("/api/health", (req, res) => {
    db.prepare("SELECT 1").get();
    res.json({ ok: true });
  });
  app.post(
    "/api/rooms",
    rateLimit({ windowMs: 3600000, limit: 20 }),
    (req, res) => {
      let code;
      do {
        code = Array.from(
          { length: 6 },
          () => "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"[randomInt(32)],
        ).join("");
      } while (db.prepare("SELECT code FROM rooms WHERE code=?").get(code));
      const key = token();
      const r = {
        code,
        host: hash(key),
        screen: hash(token()),
        epoch: token(),
        version: 0,
        phase: "lobby",
        round: 0,
        bank: structuredClone(defaultBank),
        players: [],
        audit: [],
      };
      save(r);
      cookie(res, code, key);
      res.status(201).json({ code, hostKey: key });
    },
  );
  app.get("/api/rooms/:code/entry", (req, res) => {
    const r = load(req.params.code);
    res.json({ code: r.code, phase: r.phase, count: active(r).length });
  });
  app.post("/api/rooms/:code/session", (req, res) => {
    const key = z.string().min(30).max(100).parse(req.body.key),
      r = load(req.params.code);
    const h = hash(key);
    if (
      h !== r.host &&
      h !== r.screen &&
      !r.players.some((p) => p.active && p.key === h)
    )
      fail("That recovery link is invalid.", 401);
    let existing;
    try {
      existing = auth(req, r);
    } catch {}
    if (!(existing?.role === "host" && h === r.screen))
      cookie(res, r.code, key);
    res.json({ ok: true });
  });
  app.post(
    "/api/rooms/:code/join",
    rateLimit({ windowMs: 60000, limit: 50 }),
    async (req, res) => {
      const name = z.string().trim().min(1).max(30).parse(req.body.name);
      const photo = z
        .string()
        .max(2800000)
        .regex(/^data:image\/(jpeg|png|webp);base64,/)
        .parse(req.body.photo);
      let r = load(req.params.code);
      if (r.phase !== "lobby")
        fail(
          "The game has already begun. Use your existing browser to reconnect.",
        );
      const buffer = Buffer.from(photo.split(",")[1], "base64");
      let clean;
      try {
        clean = await sharp(buffer, { limitInputPixels: 25000000 })
          .rotate()
          .resize(192, 192, { fit: "cover" })
          .jpeg({ quality: 75 })
          .toBuffer();
      } catch {
        fail("Please choose a JPEG, PNG or WebP photo.");
      }
      r = load(req.params.code);
      if (r.phase !== "lobby") fail("The game has already begun.");
      if (active(r).length >= 20) fail("This room is full (20 players).");
      const key = token(),
        id = randomBytes(8).toString("hex");
      r.players.push({
        id,
        key: hash(key),
        name,
        photo: `data:image/jpeg;base64,${clean.toString("base64")}`,
        active: true,
        answers: [],
        submitted: [],
        results: [],
      });
      presence.set(`${r.code}:${id}`, Date.now());
      save(r);
      cookie(res, r.code, key);
      res.status(201).json({ id, key });
    },
  );
  app.get("/api/rooms/:code", (req, res) => {
    const r = load(req.params.code),
      a = auth(req, r);
    if (a.player) presence.set(`${r.code}:${a.player.id}`, Date.now());
    res.json(publicState(r, a));
  });
  app.get("/api/rooms/:code/events", (req, res) => {
    const r = load(req.params.code);
    auth(req, r);
    res.set({
      "Content-Type": "text/event-stream",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
    });
    res.flushHeaders();
    if (!streams.has(r.code)) streams.set(r.code, new Set());
    streams.get(r.code).add(res);
    res.write(`data: ${r.version}\n\n`);
    const interval = setInterval(() => res.write(": keepalive\n\n"), 15000);
    req.on("close", () => {
      clearInterval(interval);
      streams.get(r.code)?.delete(res);
    });
  });
  function playerRound(req, r) {
    const a = auth(req, r);
    if (!a.player) fail("Player access required.", 403);
    if (req.body.epoch !== r.epoch || req.body.round !== nextRound(a.player))
      fail("The game has moved on. Refresh to continue.", 409);
    if (r.phase !== "playing") fail("This round is closed.", 409);
    return a.player;
  }
  const validateAnswers = (r, answers, round) => {
    const parsed = answerSchema.parse(answers);
    const questions = r.bank.rounds[round].questions;
    for (const id of Object.keys(parsed))
      if (!questions.some((q) => q.id === id)) fail("Unknown question.");
    return parsed;
  };
  app.put("/api/rooms/:code/answers", (req, res) => {
    const r = load(req.params.code),
      p = playerRound(req, r);
    if (p.submitted[req.body.round]) fail("Your answers are locked.", 409);
    p.answers[req.body.round] = validateAnswers(
      r,
      req.body.answers,
      req.body.round,
    );
    save(r);
    res.json({ ok: true });
  });
  app.post("/api/rooms/:code/submit", (req, res) => {
    const r = load(req.params.code),
      a = auth(req, r);
    if (
      a.player &&
      req.body.epoch === r.epoch &&
      Number.isInteger(req.body.round) &&
      a.player.submitted[req.body.round]
    )
      return res.json({ ok: true, duplicate: true });
    const p = playerRound(req, r);
    snapshot(r);
    p.answers[req.body.round] = validateAnswers(
      r,
      req.body.answers,
      req.body.round,
    );
    p.submitted[req.body.round] = true;
    p.results[req.body.round] = markRound(
      r.bank.rounds[req.body.round],
      p.answers[req.body.round],
    );
    closeIfReady(r);
    save(r);
    res.json({ ok: true });
  });
  app.post("/api/rooms/:code/start", (req, res) => {
    const r = load(req.params.code);
    host(req, r);
    if (r.phase !== "lobby" || !active(r).length)
      fail("Add at least one player before starting.");
    const q = r.bank.rounds[2].questions;
    for (let i = q.length - 1; i > 0; i--) {
      const j = randomInt(i + 1);
      [q[i], q[j]] = [q[j], q[i]];
    }
    r.phase = "playing";
    save(r);
    res.json({ ok: true });
  });
  app.post("/api/rooms/:code/advance", (req, res) => {
    const r = load(req.params.code);
    host(req, r);
    if (!active(r).length || !active(r).every((p) => nextRound(p) === 5))
      fail("Players are still completing the quiz.", 409);
    if (
      active(r).some((p) =>
        p.results.some((m) => Object.values(m || {}).some((x) => x.review)),
      )
    )
      fail("Resolve flagged marks before confirming final results.", 409);
    r.phase = "finished";
    save(r);
    res.json({ ok: true });
  });
  app.post("/api/rooms/:code/remove", (req, res) => {
    const r = load(req.params.code);
    host(req, r);
    const p = r.players.find((p) => p.id === req.body.id);
    if (!p) fail("Player not found.");
    snapshot(r);
    p.active = false;
    p.photo = "";
    p.key = "removed";
    closeIfReady(r);
    save(r);
    res.json({ ok: true });
  });
  app.post("/api/rooms/:code/override", (req, res) => {
    const r = load(req.params.code);
    host(req, r);
    const b = z
      .object({
        playerId: z.string(),
        round: z.number().int().min(0).max(4),
        id: z.string(),
        score: z.number().min(0).max(8).multipleOf(0.5),
        reason: z.string().min(1).max(200),
      })
      .parse(req.body);
    const p = r.players.find((p) => p.id === b.playerId && p.active),
      m = p?.results[b.round]?.[b.id];
    if (!m || b.score > m.max) fail("Invalid mark.");
    r.audit.push({ ...b, previous: m.score, at: new Date().toISOString() });
    snapshot(r);
    m.score = b.score;
    m.review = false;
    m.reason = `Host: ${b.reason}`;
    save(r);
    res.json({ ok: true });
  });
  app.get("/api/rooms/:code/bank", (req, res) => {
    const r = load(req.params.code);
    host(req, r);
    res.json(r.bank);
  });
  app.put("/api/rooms/:code/bank", (req, res) => {
    const r = load(req.params.code);
    host(req, r);
    if (r.phase !== "lobby")
      fail("Questions can only be edited before the game starts.");
    const rounds = z
      .array(
        z.object({
          stage: z.string().min(1).max(40),
          title: z.string().min(1).max(120),
          note: z.string().max(1000),
          kind: z.literal("list").optional(),
          questions: z.array(questionSchema).min(1).max(60),
        }),
      )
      .length(5)
      .parse(req.body.rounds);
    const ids = rounds.flatMap((x) => x.questions.map((q) => q.id));
    if (new Set(ids).size !== ids.length) fail("Question IDs must be unique.");
    if (new Set(rounds[4].questions.map((q) => q.max)).size !== 1)
      fail("All list answers must have the same points value.");
    for (const [i, rd] of rounds.entries())
      for (const q of rd.questions) {
        const expected = q.years ? q.years.length * 2 : 1;
        if (q.max % expected !== 0)
          fail(
            "Points must be a multiple of 1, 2 for a team/year or 4 for two years.",
          );
        if (i === 4 && rd.kind !== "list")
          fail("Round five must remain a list round.");
      }
    r.bank.rounds = rounds;
    save(r);
    res.json({ ok: true });
  });
  app.get("/api/rooms/:code/qr", (req, res) => {
    const r = load(req.params.code);
    host(req, r);
    const url = `${req.protocol}://${req.get("host")}/?room=${r.code}`;
    QRCode.toString(
      url,
      { type: "svg", margin: 1, color: { dark: "#304d43", light: "#ffffff" } },
      (err, svg) => (err ? res.sendStatus(500) : res.type("svg").send(svg)),
    );
  });
  app.post("/api/rooms/:code/screen", (req, res) => {
    const r = load(req.params.code);
    host(req, r);
    const key = token();
    r.screen = hash(key);
    save(r);
    res.json({ key });
  });
  app.post("/api/rooms/:code/reset", (req, res) => {
    const r = load(req.params.code);
    host(req, r);
    r.epoch = token();
    r.phase = "lobby";
    r.round = 0;
    for (const p of r.players) {
      p.answers = [];
      p.submitted = [];
      p.results = [];
    }
    r.audit = [];
    r.previousTotals = {};
    save(r);
    res.json({ ok: true });
  });
  app.delete("/api/rooms/:code", (req, res) => {
    const r = load(req.params.code);
    host(req, r);
    db.prepare("DELETE FROM rooms WHERE code=?").run(r.code);
    for (const s of streams.get(r.code) || []) {
      s.write("event: deleted\ndata: deleted\n\n");
      s.end();
    }
    streams.delete(r.code);
    db.exec("PRAGMA wal_checkpoint(TRUNCATE)");
    res.json({ ok: true });
  });
  app.use("/api", (req, res) =>
    res.status(404).json({ error: "Endpoint not found" }),
  );
  app.use(express.static(path.join(root, "dist")));
  app.get("/{*path}", (req, res) =>
    res.sendFile(path.join(root, "dist/index.html")),
  );
  app.use((err, req, res, next) => {
    if (res.headersSent) return next(err);
    res.status(err instanceof z.ZodError ? 400 : err.status || 500).json({
      error:
        err instanceof z.ZodError
          ? "Please check the supplied values."
          : err.status
            ? err.message
            : "Something went wrong. Please try again.",
    });
  });
  return {
    app,
    db,
    close: () => {
      for (const set of streams.values()) for (const s of set) s.end();
      db.close();
    },
  };
}
if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const { app } = createApp();
  app.listen(Number(process.env.PORT) || 3000, "0.0.0.0", () =>
    console.log(
      "Christmas Life Quiz listening on port " + (process.env.PORT || 3000),
    ),
  );
}
