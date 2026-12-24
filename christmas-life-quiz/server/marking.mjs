export const normalise = (s) =>
  String(s || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9\s]/g, "")
    .replace(/^the\s+/, "")
    .replace(/\s+/g, " ")
    .trim();
const compact = (s) => normalise(s).replace(/\s/g, "");
export function distance(a, b) {
  const d = Array.from({ length: a.length + 1 }, () =>
    Array(b.length + 1).fill(0),
  );
  for (let i = 0; i <= a.length; i++) d[i][0] = i;
  for (let j = 0; j <= b.length; j++) d[0][j] = j;
  for (let i = 1; i <= a.length; i++)
    for (let j = 1; j <= b.length; j++) {
      d[i][j] = Math.min(
        d[i - 1][j] + 1,
        d[i][j - 1] + 1,
        d[i - 1][j - 1] + (a[i - 1] !== b[j - 1]),
      );
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1])
        d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
    }
  return d[a.length][b.length];
}
function phonetic(s) {
  return compact(s)
    .replace(/ph/g, "f")
    .replace(/ck/g, "k")
    .replace(/y/g, "i")
    .replace(/(.)\1+/g, "$1")
    .replace(/[aeiou]/g, "");
}
export function match(input, q) {
  const a = compact(input);
  if (!a) return { correct: false, review: false, reason: "Blank" };
  const accepted = [q.answer, ...q.aliases].map(compact);
  if (accepted.includes(a))
    return { correct: true, review: false, reason: "Accepted answer" };
  if (q.answer.includes("Bush")) {
    const senior = /hw|herbert|senior|sr/.test(a);
    const junior = /^georgew|junior|jr/.test(a);
    if (
      (q.answer === "George H. W. Bush" && junior) ||
      (q.answer === "George W. Bush" && senior)
    )
      return { correct: false, review: false, reason: "Different president" };
    return {
      correct: false,
      review: true,
      reason: "Which President Bush? Host review required",
    };
  }
  // Plurals only for multi-word phrases or explicit aliases; never conflate short names.
  if (accepted.some((b) => b.length > 5 && (a === b + "s" || a + "s" === b)))
    return { correct: true, review: false, reason: "Plural variant" };
  if (
    accepted.some(
      (b) =>
        Math.min(a.length, b.length) >= 5 &&
        distance(a, b) <= (b.length >= 10 ? 2 : 1),
    )
  )
    return { correct: true, review: false, reason: "Minor spelling variation" };
  const near = accepted.some(
    (b) =>
      b.length >= 4 &&
      (distance(a, b) <= Math.max(2, Math.floor(b.length * 0.25)) ||
        phonetic(a) === phonetic(b)),
  );
  return {
    correct: false,
    review: true,
    reason: near
      ? "Possible spelling / phonetic match — host review"
      : "Meaning needs host review",
  };
}
function componentScore(input, q) {
  const text = normalise(input);
  const words = ` ${text} `;
  const hits = q.components.map((list) =>
    list.some((a) => words.includes(` ${normalise(a)} `)),
  );
  return hits.every(Boolean) ? 1 : hits.some(Boolean) ? 0.5 : 0;
}
export function markQuestion(q, value = {}) {
  const text = value.text || "";
  const m = match(text, q);
  let score = m.correct ? 1 : 0;
  if (q.components && !m.correct) {
    score = componentScore(text, q);
    if (score > 0) {
      m.review = false;
      m.reason =
        score === 1
          ? "All people / groups identified"
          : "Substantially correct, incomplete";
    }
  }
  if (q.years) {
    score = score ? q.years.length : 0;
    const supplied = (value.years || []).map(Number);
    let best = 0;
    function assign(i, used, hits) {
      if (i === supplied.length) {
        best = Math.max(best, hits);
        return;
      }
      assign(i + 1, used, hits);
      q.years.forEach((year, j) => {
        if (!used.has(j) && Math.abs(supplied[i] - year) <= 2) {
          assign(i + 1, new Set([...used, j]), hits + 1);
        }
      });
    }
    if (score) assign(0, new Set(), 0);
    score += best;
  }
  return {
    score: score * (q.max / (q.years ? q.years.length * 2 : 1)),
    max: q.max,
    review: m.review,
    reason: m.reason,
    answer: q.answer,
    years: q.years,
  };
}
export function markRound(round, answers) {
  if (round.kind !== "list")
    return Object.fromEntries(
      round.questions.map((q) => [q.id, markQuestion(q, answers[q.id])]),
    );
  const used = new Set();
  const results = {};
  for (const [i, q] of round.questions.entries()) {
    const value = answers[q.id] || {};
    const exact = round.questions.find((c) =>
      [c.answer, ...c.aliases].some((a) => compact(a) === compact(value.text)),
    );
    const candidates = round.questions.filter(
      (c) => match(value.text, c).correct,
    );
    const found = exact || (candidates.length === 1 ? candidates[0] : null);
    const duplicate = found && used.has(found.id);
    if (found) used.add(found.id);
    results[q.id] = {
      score: found && !duplicate ? q.max : 0,
      max: q.max,
      review: !!value.text && !found,
      reason: duplicate
        ? "Duplicate title"
        : found
          ? "Distinct correct title"
          : value.text
            ? "Meaning needs host review"
            : "Blank",
      answer: found?.answer || "",
      matchedId: found?.id,
    };
  }
  return results;
}
export const sum = (results) =>
  Object.values(results || {}).reduce((s, x) => s + x.score, 0);
