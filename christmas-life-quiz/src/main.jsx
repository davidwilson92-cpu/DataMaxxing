import React, { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import { motion, AnimatePresence, MotionConfig } from "motion/react";
import {
  ArrowRight,
  ArrowLeft,
  ArrowUpRight,
  Check,
  Plus,
  X,
  Users,
  Monitor,
  Copy,
  Camera,
  ChevronRight,
  Flower2,
  Sprout,
  MessageCircle,
  Briefcase,
  Globe,
  Armchair,
  Settings,
  ShieldCheck,
  RefreshCw,
  LogOut,
  Expand,
  Sparkles,
  Trophy,
  BookOpen,
  Link,
  WifiOff,
} from "lucide-react";
import "./style.css";
const stages = ["Baby", "Toddler", "Adult", "Parent", "Parent+"];
const icons = [Sprout, MessageCircle, Briefcase, Globe, Armchair];
const colours = ["#dce8d7", "#f4dfd5", "#e7e1f2", "#dce9ed", "#eee7c9"];
const descriptions = [
  "Baby names",
  "Word of the Year",
  "The Apprentice",
  "TIME Person of the Year",
  "Television",
];
const api = async (path, body, method) => {
  const response = await fetch("/api" + path, {
    method: method || (body ? "POST" : "GET"),
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json();
  if (!response.ok)
    throw Object.assign(new Error(data.error || "Please try again."), {
      status: response.status,
    });
  return data;
};
const Button = ({ children, secondary, quiet, className = "", ...props }) => (
  <button
    className={`button ${secondary ? "secondary" : ""} ${quiet ? "quiet" : ""} ${className}`}
    {...props}
  >
    {children}
  </button>
);
const Avatar = ({ p, large = false }) => (
  <img
    className={`avatar ${large ? "large" : ""}`}
    src={p.photo}
    alt={`${p.name}'s photo`}
  />
);
const Logo = () => (
  <a href="/" className="logo">
    <Flower2 size={28} strokeWidth={1.3} />
    <span>
      Christmas
      <br />
      <b>Quiz</b>
    </span>
  </a>
);
function App() {
  const initial = new URLSearchParams(location.search);
  const [room, setRoom] = useState(initial.get("room")?.toUpperCase() || "");
  const [game, setGame] = useState(null);
  const [join, setJoin] = useState(!!room);
  const [loading, setLoading] = useState(!!room);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState("");
  const [online, setOnline] = useState(true);
  const [confirm, setConfirm] = useState(null);
  const refreshGeneration = useRef(0);
  const [hostKey, setHostKey] = useState("");
  const [tv, setTv] = useState(initial.get("tv") === "1");
  const [tab, setTab] = useState("game");
  const [screenView, setScreenView] = useState("board");
  const notify = (s) => setToast(s);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 5000);
    return () => clearTimeout(t);
  }, [toast]);
  const act = async (fn) => {
    setBusy(true);
    try {
      return await fn();
    } catch (e) {
      notify(e.message);
    } finally {
      setBusy(false);
    }
  };
  async function refresh(code = room) {
    const generation = refreshGeneration.current;
    try {
      const g = await api(`/rooms/${code}`);
      if (generation !== refreshGeneration.current) return;
      setGame(g);
      setJoin(false);
      setOnline(true);
      return g;
    } catch (e) {
      if (generation !== refreshGeneration.current) return;
      if (e.status === 401) {
        setGame(null);
        setJoin(true);
      } else if (e.status === 404) {
        setGame(null);
        setRoom("");
        setJoin(false);
        notify(e.message);
      } else setOnline(false);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    if (!room) return;
    let cancelled = false;
    let stream;
    async function init() {
      const fragment = new URLSearchParams(location.hash.slice(1));
      const key = fragment.get("key");
      if (key) {
        try {
          await api(`/rooms/${room}/session`, { key });
          if (!tv) {
            localStorage.setItem(`recovery-${room}`, key);
            setHostKey(key);
          }
          history.replaceState(null, "", location.pathname + location.search);
        } catch (e) {
          notify(e.message);
        }
      }
      if (cancelled) return;
      await refresh(room);
      stream = new EventSource(`/api/rooms/${room}/events`);
      stream.onmessage = () => refresh(room);
      stream.onerror = () => setOnline(false);
      stream.addEventListener("deleted", () => {
        stream.close();
        refreshGeneration.current++;
        setGame(null);
        setRoom("");
        setJoin(false);
        notify("The host deleted this game.");
      });
    }
    init();
    const timer = setInterval(() => refresh(room), 12000);
    return () => {
      cancelled = true;
      stream?.close();
      clearInterval(timer);
    };
  }, [room, game?.role]);
  const enter = (code) => {
    setRoom(code);
    setJoin(true);
    history.replaceState(null, "", `/?room=${code}`);
  };
  const create = () =>
    act(async () => {
      const r = await api("/rooms", {});
      localStorage.setItem(`host-${r.code}`, r.hostKey);
      setHostKey(r.hostKey);
      setRoom(r.code);
      setJoin(false);
      history.replaceState(null, "", `/?room=${r.code}`);
      await refresh(r.code);
    });
  const action = (name, data = {}) =>
    act(async () => {
      await api(`/rooms/${room}/${name}`, data);
      await refresh();
    });
  const copy = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      notify("Copied to clipboard.");
    } catch {
      notify("Copy is unavailable in this browser. Select and copy the link.");
    }
  };
  const openScreen = () =>
    act(async () => {
      const { key } = await api(`/rooms/${room}/screen`, {});
      const url = `${location.origin}/?room=${room}&tv=1#key=${key}`;
      const win = window.open(url, "quiz-screen");
      if (!win) copy(url);
    });
  const leave = () => {
    refreshGeneration.current++;
    setRoom("");
    setGame(null);
    setJoin(false);
    setTv(false);
    history.replaceState(null, "", "/");
  };
  const ask = (title, text, run, label = "Confirm") =>
    setConfirm({ title, text, run, label });
  const isHost = game?.role === "host";
  const screen = tv || game?.role === "screen";
  return (
    <MotionConfig reducedMotion="user">
      <div
        className={`app ${screen ? "tv tv-screen-" + screenView : ""}`}
        style={{ "--players": Math.max(1, game?.players.length || 1) }}
      >
        <header>
          <Logo />
          <div className="header-right">
            {game ? (
              <>
                <span className="room-tag">
                  ROOM <b>{room}</b>
                </span>
                {!online && (
                  <span className="offline">
                    <WifiOff size={15} /> Reconnecting
                  </span>
                )}
                {screen ? (
                  <Button
                    quiet
                    onClick={() =>
                      document.documentElement.requestFullscreen?.()
                    }
                    aria-label="Enter full screen"
                  >
                    <Expand size={20} />
                  </Button>
                ) : (
                  <Button
                    quiet
                    onClick={() =>
                      ask(
                        "Leave this screen?",
                        "Your place is saved. Return using the same room link.",
                        leave,
                        "Leave",
                      )
                    }
                    aria-label="Leave room"
                  >
                    <LogOut size={19} />
                  </Button>
                )}
              </>
            ) : (
              <span className="edition">CHRISTMAS QUIZ · 2026</span>
            )}
          </div>
        </header>
        {loading ? (
          <main className="center">
            <Flower2 className="spin" />
            <p>Loading…</p>
          </main>
        ) : !game ? (
          join ? (
            <Join
              room={room}
              enter={enter}
              onJoined={() => refresh()}
              notify={notify}
              back={() => {
                setJoin(false);
                setRoom("");
                history.replaceState(null, "", "/");
              }}
            />
          ) : (
            <Landing create={create} busy={busy} enter={enter} />
          )
        ) : (
          <main className={screen ? "screen-main" : "game-main"}>
            <StageNav game={game} />
            {screen && game.phase !== "lobby" && (
              <div className="tv-controls">
                {[
                  ["board", "Leaderboard"],
                  ["journey", "Score chart"],
                  ["answers", "Answers"],
                ].map(([id, label]) => (
                  <button
                    key={id}
                    className={screenView === id ? "selected" : ""}
                    onClick={() => setScreenView(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            )}
            {isHost && !screen && (
              <nav className="tabs" aria-label="Host tools">
                {[
                  ["game", "The game", Users],
                  ["marks", "Review marks", ShieldCheck],
                  ["questions", "Question bank", BookOpen],
                  ["sources", "Sources", Link],
                ].map(([id, label, Icon]) => (
                  <button
                    key={id}
                    className={tab === id ? "selected" : ""}
                    onClick={() => setTab(id)}
                  >
                    <Icon size={16} />
                    {label}
                    {id === "marks" &&
                      game.review.filter((r) => r.review).length > 0 && (
                        <span className="badge">
                          {game.review.filter((r) => r.review).length}
                        </span>
                      )}
                  </button>
                ))}
                <button onClick={openScreen}>
                  <Monitor size={16} /> TV view <ArrowUpRight size={14} />
                </button>
              </nav>
            )}
            {isHost && tab === "questions" && !screen ? (
              <Bank
                room={room}
                phase={game.phase}
                notify={notify}
                refresh={refresh}
              />
            ) : isHost && tab === "sources" && !screen ? (
              <Sources sources={game.sources} />
            ) : isHost && tab === "marks" && !screen ? (
              <Marks game={game} action={action} busy={busy} />
            ) : (
              <>
                {game.phase === "lobby" ? (
                  <Lobby
                    game={game}
                    isHost={isHost}
                    screen={screen}
                    action={action}
                    ask={ask}
                    busy={busy}
                    copy={copy}
                  />
                ) : game.phase === "finished" ? (
                  <Finale game={game} />
                ) : (
                  <>
                    {isHost || screen ? (
                      <>
                        <div className="section-heading">
                          <div>
                            <span className="eyebrow">CHRISTMAS QUIZ</span>
                            <h1>Leaderboard</h1>
                            <p>
                              {game.players.filter((p) => !p.incomplete).length}{" "}
                              of {game.players.length} players finished.
                            </p>
                          </div>
                          {isHost && !screen && game.allFinished && (
                            <Button
                              disabled={busy || game.reviewPending}
                              onClick={() => action("advance")}
                            >
                              Confirm final results <Check size={18} />
                            </Button>
                          )}
                        </div>
                        {isHost && !screen && (
                          <PlayerGrid
                            game={game}
                            isHost
                            action={action}
                            ask={ask}
                          />
                        )}
                        <Leaderboard game={game} />
                        <ProgressChart game={game} />
                        <Answers game={game} />
                        {isHost && game.reviewPending && (
                          <div className="notice">
                            Some marks need review. Players can continue.
                            <button onClick={() => setTab("marks")}>
                              Review marks <ArrowRight size={15} />
                            </button>
                          </div>
                        )}
                      </>
                    ) : game.playerFinished ? (
                      <>
                        <Waiting game={game} />
                        <Leaderboard game={game} />
                        <ProgressChart game={game} />
                        <Answers game={game} />
                      </>
                    ) : (
                      <>
                        <Play
                          key={game.epoch + "-" + game.round}
                          game={game}
                          room={room}
                          refresh={refresh}
                          notify={notify}
                          ask={ask}
                        />
                        <Leaderboard game={game} />
                        <Answers game={game} />
                      </>
                    )}
                  </>
                )}
                {isHost && !screen && (
                  <div className="host-bottom">
                    <span>
                      <ShieldCheck size={14} /> Host controls
                    </span>
                    <Button
                      quiet
                      onClick={() =>
                        copy(
                          `${location.origin}/?room=${room}#key=${hostKey || localStorage.getItem(`host-${room}`) || localStorage.getItem(`recovery-${room}`) || ""}`,
                        )
                      }
                    >
                      Copy private host link
                    </Button>
                    <Button
                      quiet
                      onClick={() =>
                        ask(
                          "Start over?",
                          "This clears every answer and score. Players and question edits stay in the room.",
                          () => action("reset"),
                          "Reset game",
                        )
                      }
                    >
                      Reset game
                    </Button>
                    <Button
                      quiet
                      onClick={() =>
                        ask(
                          "Delete this game?",
                          "The room, answers and all player photos will be permanently deleted.",
                          () =>
                            act(async () => {
                              await api(`/rooms/${room}`, null, "DELETE");
                              leave();
                            }),
                          "Delete game",
                        )
                      }
                    >
                      Delete game
                    </Button>
                  </div>
                )}
              </>
            )}
          </main>
        )}
        <footer>
          <span>Christmas Quiz 2026</span>
          <span>CHRISTMAS QUIZ · 2026</span>
        </footer>
        <AnimatePresence>
          {toast && (
            <motion.div
              role="status"
              className="toast"
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
            >
              {toast}
              <button onClick={() => setToast("")} aria-label="Dismiss">
                <X size={16} />
              </button>
            </motion.div>
          )}
        </AnimatePresence>
        {confirm && (
          <div className="modal-backdrop" onClick={() => setConfirm(null)}>
            <section
              role="dialog"
              aria-modal="true"
              aria-labelledby="dialog-title"
              className="modal"
              onClick={(e) => e.stopPropagation()}
            >
              <h2 id="dialog-title">{confirm.title}</h2>
              <p>{confirm.text}</p>
              <div className="actions">
                <Button secondary autoFocus onClick={() => setConfirm(null)}>
                  Cancel
                </Button>
                <Button
                  onClick={() => {
                    const fn = confirm.run;
                    setConfirm(null);
                    fn();
                  }}
                >
                  {confirm.label}
                </Button>
              </div>
            </section>
          </div>
        )}
      </div>
    </MotionConfig>
  );
}
function Landing({ create, busy, enter }) {
  const [code, setCode] = useState("");
  return (
    <main className="landing">
      <section className="hero">
        <div className="hero-copy">
          <span className="eyebrow">
            <span className="tiny-star">✳</span> 2026
          </span>
          <h1>
            Christmas
            <br />
            Quiz
          </h1>
          <p>Five rounds. Play at your own pace.</p>
          <div className="hero-actions">
            <Button onClick={create} disabled={busy}>
              Host a game <ArrowUpRight size={19} />
            </Button>
            <span>No account required.</span>
          </div>
          <form
            className="join-inline"
            onSubmit={(e) => {
              e.preventDefault();
              if (code.length === 6) enter(code);
            }}
          >
            <label htmlFor="room-code">Join a game</label>
            <div>
              <input
                id="room-code"
                aria-label="Room code"
                placeholder="Enter room code"
                value={code}
                onChange={(e) =>
                  setCode(
                    e.target.value
                      .toUpperCase()
                      .replace(/[^A-Z0-9]/g, "")
                      .slice(0, 6),
                  )
                }
                pattern="[A-Z0-9]{6}"
                required
                maxLength={6}
              />
              <button disabled={code.length !== 6} aria-label="Join room">
                <ArrowRight size={19} />
              </button>
            </div>
          </form>
        </div>
        <div
          className="hero-art"
          aria-label="Five rounds from Baby to Parent plus"
        >
          <div className="art-note">FIVE ROUNDS · 2026</div>
          <div className="orbit orbit-one" />
          <div className="orbit orbit-two" />
          {stages.map((stage, i) => {
            const Icon = icons[i];
            return (
              <motion.div
                key={stage}
                className={`chapter-tile tile-${i}`}
                initial={{ opacity: 0, y: 18, rotate: 0 }}
                animate={{ opacity: 1, y: 0, rotate: [-9, 6, -4, 8, -6][i] }}
                transition={{ delay: i * 0.1, duration: 0.7 }}
                style={{ background: colours[i] }}
              >
                <span className="tile-num">0{i + 1}</span>
                <Icon size={30} strokeWidth={1.2} />
                <span className="tile-label">{stage}</span>
              </motion.div>
            );
          })}
          <span className="art-star">✳</span>
          <div className="art-bottom">
            Five rounds <span>↗</span>
          </div>
        </div>
      </section>
      <section className="chapters">
        <div className="chapters-heading">
          <span className="eyebrow">ROUNDS</span>
          <span>Play at your own pace.</span>
        </div>
        <div className="chapter-list">
          {stages.map((s, i) => {
            const Icon = icons[i];
            return (
              <div className="chapter-mini" key={s}>
                <span className="mini-icon" style={{ background: colours[i] }}>
                  <Icon size={20} strokeWidth={1.4} />
                </span>
                <div>
                  <span className="mini-number">0{i + 1}</span>
                  <h3>{s}</h3>
                  <p>{descriptions[i]}</p>
                </div>
              </div>
            );
          })}
        </div>
      </section>
      <div className="landing-bottom">
        <span>
          <Users size={16} /> 5–20 players
        </span>
        <span>
          <Monitor size={16} /> Mobile and TV view
        </span>
        <span>
          <Sparkles size={16} /> Live scores
        </span>
      </div>
    </main>
  );
}
function Join({ room, enter, onJoined, notify, back }) {
  const [name, setName] = useState("");
  const [photo, setPhoto] = useState("");
  const [busy, setBusy] = useState(false);
  const [entry, setEntry] = useState(null);
  useEffect(() => {
    api(`/rooms/${room}/entry`)
      .then(setEntry)
      .catch((e) => notify(e.message));
  }, [room]);
  async function upload(file) {
    if (!file) return;
    try {
      if (file.size > 12 * 1024 * 1024)
        throw Error("Please choose a photo under 12 MB.");
      const bitmap = await createImageBitmap(file);
      const c = document.createElement("canvas");
      c.width = c.height = 384;
      const ctx = c.getContext("2d");
      const edge = Math.min(bitmap.width, bitmap.height);
      ctx.drawImage(
        bitmap,
        (bitmap.width - edge) / 2,
        (bitmap.height - edge) / 2,
        edge,
        edge,
        0,
        0,
        384,
        384,
      );
      setPhoto(c.toDataURL("image/jpeg", 0.85));
      bitmap.close();
    } catch (e) {
      notify(e.message || "Could not read that photo. Try a JPEG or PNG.");
    }
  }
  return (
    <main className="join-page">
      <Button quiet onClick={back}>
        <ArrowLeft size={16} /> Back
      </Button>
      <div className="join-card">
        <span className="eyebrow">JOIN GAME · {room}</span>
        <h1>Join game</h1>
        <p>
          {entry
            ? `${entry.count} players joined.`
            : "Enter your name and add a photo."}
        </p>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            try {
              const p = await api(`/rooms/${room}/join`, { name, photo });
              localStorage.setItem(`player-${room}`, p.key);
              await onJoined();
            } catch (e) {
              notify(e.message);
            } finally {
              setBusy(false);
            }
          }}
        >
          <div className="photo-picker">
            <div className="photo-preview">
              {photo ? (
                <img src={photo} alt="Your selected photo" />
              ) : (
                <Camera size={30} strokeWidth={1.2} />
              )}
            </div>
            <div>
              <label className="file-label">
                {photo ? "Change photo" : "Choose a photo"}
                <input
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  onChange={(e) => upload(e.target.files[0])}
                />
              </label>
              <label className="file-label camera">
                Take a selfie
                <input
                  type="file"
                  accept="image/*"
                  capture="user"
                  onChange={(e) => upload(e.target.files[0])}
                />
              </label>
            </div>
          </div>
          <label className="field">
            Your name
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              maxLength={30}
              placeholder="Name"
              autoComplete="given-name"
            />
          </label>
          <Button
            disabled={
              busy || !name.trim() || !photo || entry?.phase !== "lobby"
            }
            type="submit"
          >
            Join game <ArrowRight size={18} />
          </Button>
          <p className="fineprint">
            Your photo stays in this room. The host can delete it with the game.
            Use this browser to reconnect.
          </p>
        </form>
        {entry?.phase !== "lobby" && entry && (
          <p className="notice">
            This game has started. Return in the browser you used to join.
          </p>
        )}
      </div>
    </main>
  );
}
function StageNav({ game }) {
  return (
    <div className="stage-nav">
      {stages.map((s, i) => {
        const Icon = icons[i];
        return (
          <div
            className={`${i === game.round ? "current" : ""} ${i < game.round ? "done" : ""}`}
            key={s}
          >
            <span
              style={{ background: i <= game.round ? colours[i] : undefined }}
            >
              {i < game.round ? (
                <Check size={16} />
              ) : (
                <Icon size={18} strokeWidth={1.4} />
              )}
            </span>
            <b>{s}</b>
            <small>0{i + 1}</small>
          </div>
        );
      })}
    </div>
  );
}
function PlayerGrid({ game, isHost, action, ask }) {
  return (
    <div className="player-grid">
      {game.players.map((p) => (
        <motion.div layout key={p.id} className="player-card">
          <Avatar p={p} large />
          <h3>{p.name}</h3>
          <span className={`player-status ${p.submitted ? "finished" : ""}`}>
            {game.phase === "lobby" ? (
              p.connected ? (
                "Here & ready"
              ) : (
                "Away"
              )
            ) : p.submitted ? (
              <>
                <Check size={13} /> Finished
              </>
            ) : (
              `Round ${p.currentRound} · ${p.completedRounds}/5 done${p.connected ? "" : " · Away"}`
            )}
          </span>
          {isHost && (
            <button
              className="remove"
              aria-label={`Remove ${p.name}`}
              onClick={() =>
                ask(
                  `Remove ${p.name}?`,
                  "Their scores will be removed from the leaderboard.",
                  () => action("remove", { id: p.id }),
                  "Remove",
                )
              }
            >
              <X size={13} />
            </button>
          )}
        </motion.div>
      ))}
    </div>
  );
}
function Lobby({ game, isHost, screen, action, ask, busy, copy }) {
  return (
    <>
      <div className="section-heading">
        <div>
          <span className="eyebrow">LOBBY</span>
          <h1>Lobby</h1>
          <p>
            {isHost
              ? "Share the room code or invite link. Start when everyone has joined."
              : "Waiting for the host to start."}
          </p>
        </div>
        {isHost && !screen && (
          <Button
            onClick={() => action("start")}
            disabled={busy || !game.players.length}
          >
            Start quiz <ArrowRight size={18} />
          </Button>
        )}
      </div>
      <div className="lobby-layout">
        <section className="lobby-people">
          <div className="panel-label">
            <span>PLAYERS</span>
            <span>{game.players.length} / 20</span>
          </div>
          {game.players.length ? (
            <PlayerGrid
              game={game}
              isHost={isHost && !screen}
              action={action}
              ask={ask}
            />
          ) : (
            <div className="empty">
              <Users size={36} strokeWidth={1} />
              <h2>No players yet</h2>
              <p>Share the room code to invite players.</p>
            </div>
          )}
        </section>
        <aside className="invite-card">
          <span className="eyebrow">ROOM CODE</span>
          <h2>Join game</h2>
          <p>Join on your phone</p>
          <div className="big-code">{game.code}</div>
          {isHost && (
            <img
              className="qr"
              src={`/api/rooms/${game.code}/qr`}
              alt={`Scan to join room ${game.code}`}
            />
          )}
          <p className="fineprint">Open the quiz and enter this code.</p>
          <Button
            secondary
            onClick={() => copy(`${location.origin}/?room=${game.code}`)}
          >
            <Copy size={16} /> Copy invite link
          </Button>
        </aside>
      </div>
    </>
  );
}
function Play({ game, room, refresh, notify, ask }) {
  const round = game.rounds[game.round];
  const storage = `draft-${room}-${game.epoch}-${game.round}`;
  const [answers, setAnswers] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(storage)) || game.answers;
    } catch {
      return game.answers;
    }
  });
  const [index, setIndex] = useState(0);
  const [saving, setSaving] = useState("Saved");
  const [submitting, setSubmitting] = useState(false);
  const queue = useRef(Promise.resolve());
  const latest = useRef(answers);
  const first = useRef(true);
  useEffect(() => {
    let next = game.answers;
    try {
      next = JSON.parse(localStorage.getItem(storage)) || next;
    } catch {}
    setAnswers(next);
    latest.current = next;
    setIndex(0);
    first.current = true;
  }, [storage]);
  useEffect(() => {
    latest.current = answers;
    localStorage.setItem(storage, JSON.stringify(answers));
    if (first.current) {
      first.current = false;
      return;
    }
    setSaving("Saving…");
    const t = setTimeout(() => {
      queue.current = queue.current
        .catch(() => {})
        .then(() =>
          api(
            `/rooms/${room}/answers`,
            { answers, round: game.round, epoch: game.epoch },
            "PUT",
          ),
        )
        .then(() => setSaving("Saved"))
        .catch(() => setSaving("Saved on this phone · retrying"));
    }, 600);
    return () => clearTimeout(t);
  }, [answers]);
  useEffect(() => {
    const t = setInterval(() => {
      if (saving.includes("retrying"))
        queue.current = queue.current
          .catch(() => {})
          .then(() =>
            api(
              `/rooms/${room}/answers`,
              { answers: latest.current, round: game.round, epoch: game.epoch },
              "PUT",
            ),
          )
          .then(() => setSaving("Saved"))
          .catch(() => {});
    }, 5000);
    return () => clearInterval(t);
  }, [saving, storage]);
  function update(id, field, value) {
    setAnswers((a) => ({
      ...a,
      [id]: { ...(a[id] || { text: "" }), [field]: value },
    }));
  }
  const submit = () =>
    ask(
      "Submit this round?",
      "Your answers will be locked and scored. You can start the next round immediately.",
      async () => {
        setSubmitting(true);
        try {
          await queue.current.catch(() => {});
          await api(`/rooms/${room}/submit`, {
            round: game.round,
            epoch: game.epoch,
            answers: latest.current,
          });
          localStorage.removeItem(storage);
          await refresh();
        } catch (e) {
          notify(e.message);
        } finally {
          setSubmitting(false);
        }
      },
      "Submit round",
    );
  const question = round.questions[index];
  const answered = round.questions.filter((q) =>
    answers[q.id]?.text.trim(),
  ).length;
  return (
    <section className="play">
      <div className="play-top">
        <span className="eyebrow">
          ROUND 0{game.round + 1} · {round.stage.toUpperCase()}
        </span>
        <span className="save-status">
          {saving === "Saved" && <Check size={13} />} {saving}
        </span>
      </div>
      <h1>{round.title}</h1>
      <p className="round-note">{round.note}</p>
      <div className="answer-progress">
        <span
          style={{
            width: `${(answered / round.count) * 100}%`,
            background: colours[game.round],
          }}
        />
      </div>
      {round.kind === "list" ? (
        <div className="list-answers">
          {round.questions.map((q, i) => (
            <label key={q.id}>
              <span>{String(i + 1).padStart(2, "0")}</span>
              <input
                aria-label={`TV title ${i + 1}`}
                maxLength={300}
                autoComplete="off"
                placeholder="A television title…"
                value={answers[q.id]?.text || ""}
                onChange={(e) => update(q.id, "text", e.target.value)}
              />
            </label>
          ))}
        </div>
      ) : (
        <AnimatePresence mode="wait">
          <motion.div
            key={question.id}
            className="question-card"
            initial={{ opacity: 0, x: 12 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: -12 }}
            transition={{ duration: 0.16 }}
          >
            <div className="question-meta">
              <span>
                QUESTION {String(index + 1).padStart(2, "0")} / {round.count}
              </span>
              <span>
                {question.label || `${question.max} points available`}
              </span>
            </div>
            <h2>{question.clue}</h2>
            <label className="field">
              {question.yearCount ? "Team name" : "Your answer"}
              <input
                maxLength={300}
                autoComplete="off"
                value={answers[question.id]?.text || ""}
                onChange={(e) => update(question.id, "text", e.target.value)}
                placeholder={
                  question.yearCount ? "Name the team…" : "Your answer…"
                }
              />
            </label>
            {question.yearCount && (
              <div className="years">
                {Array.from({ length: question.yearCount }, (_, i) => (
                  <label className="field" key={i}>
                    {question.yearCount > 1
                      ? `Year ${i + 1}`
                      : "Estimated year"}
                    <input
                      inputMode="numeric"
                      maxLength={4}
                      placeholder="e.g. 2012"
                      value={answers[question.id]?.years?.[i] || ""}
                      onChange={(e) => {
                        const yrs = [
                          ...(answers[question.id]?.years ||
                            Array(question.yearCount).fill("")),
                        ];
                        yrs[i] = e.target.value.replace(/\D/g, "");
                        update(question.id, "years", yrs);
                      }}
                    />
                  </label>
                ))}
              </div>
            )}
          </motion.div>
        </AnimatePresence>
      )}
      <div className="play-controls">
        {round.kind !== "list" ? (
          <>
            <Button
              secondary
              disabled={index === 0}
              onClick={() => setIndex((i) => i - 1)}
            >
              <ArrowLeft size={17} /> Back
            </Button>
            <span>
              {answered} of {round.count} answered
            </span>
            {index < round.count - 1 ? (
              <Button onClick={() => setIndex((i) => i + 1)}>
                Next <ArrowRight size={17} />
              </Button>
            ) : (
              <Button disabled={submitting} onClick={submit}>
                Submit round <Check size={17} />
              </Button>
            )}
          </>
        ) : (
          <>
            <span>{answered} of 10 titles</span>
            <Button onClick={submit} disabled={submitting}>
              Submit round <Check size={17} />
            </Button>
          </>
        )}
      </div>
      {round.kind !== "list" && (
        <div className="question-dots" aria-label="Jump to question">
          {round.questions.map((q, i) => (
            <button
              aria-label={`Question ${i + 1}${answers[q.id]?.text ? " answered" : ""}`}
              key={q.id}
              className={`${i === index ? "active" : ""} ${answers[q.id]?.text ? "answered" : ""}`}
              onClick={() => setIndex(i)}
            >
              {i + 1}
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
function Waiting({ game }) {
  return (
    <section className="waiting">
      <div className="waiting-flower">
        <Flower2 size={46} strokeWidth={1} />
      </div>
      <span className="eyebrow">ALL ROUNDS SUBMITTED</span>
      <h1>Quiz complete</h1>
      <p>
        Your scores are on the leaderboard. Final results will be confirmed by
        the host.
      </p>
      <div className="waiting-count">
        {game.players.filter((p) => !p.incomplete).length}
        <span> / {game.players.length} finished</span>
      </div>
      <PlayerGrid game={game} />
    </section>
  );
}
function Leaderboard({ game }) {
  const sorted = [...game.players].sort(
    (a, b) => b.total - a.total || a.name.localeCompare(b.name),
  );
  return (
    <section className="leaderboard">
      <div className="panel-label">
        <span>LEADERBOARD</span>
        <span>{game.available} TOTAL POSSIBLE POINTS</span>
      </div>
      <div className="race">
        {sorted.map((p, i) => (
          <motion.div
            layout
            transition={{ type: "spring", stiffness: 65, damping: 17 }}
            className="race-row"
            key={p.id}
          >
            <span className="rank">{p.position}</span>
            <div className="race-track">
              <motion.div
                className="race-fill"
                initial={false}
                animate={{
                  width: `${Math.max(7, game.available ? (p.total / game.available) * 100 : 0)}%`,
                }}
                transition={{ duration: 1.5 }}
                style={{
                  background:
                    colours[game.players.findIndex((x) => x.id === p.id) % 5],
                }}
              />
              <Avatar p={p} />
              <div className="race-name">
                <strong>
                  {p.name}
                  {p.incomplete && (
                    <span
                      className="incomplete-star"
                      title="Not all rounds completed"
                      aria-label="Not all rounds completed"
                    >
                      *
                    </span>
                  )}
                </strong>
                <small>
                  {p.completedRounds}/5 rounds completed ·{" "}
                  {p.available ? Math.round((p.total / p.available) * 100) : 0}%
                  of submitted points
                </small>
              </div>
              <span className="round-points" title="Rounds completed">
                {p.completedRounds}/5
              </span>
            </div>
            <strong className="score">{p.total}</strong>
            <span className={`position-change ${p.change > 0 ? "up" : ""}`}>
              {p.change > 0
                ? "↑ " + p.change
                : p.change < 0
                  ? "↓ " + Math.abs(p.change)
                  : "—"}
            </span>
          </motion.div>
        ))}
      </div>
      <p className="leaderboard-note">
        * Not all rounds completed. Scores update after each submitted round.
        {game.reviewPending ? " Some marks are awaiting host review." : ""}
      </p>
    </section>
  );
}
function ProgressChart({ game }) {
  if (!game.available) return null;
  return (
    <section className="progress-chart">
      <div className="panel-label">
        <span>SCORE CHART</span>
        <span>CUMULATIVE POINTS</span>
      </div>
      <svg
        viewBox="0 0 800 210"
        role="img"
        aria-label="Cumulative scores across the five life stages"
      >
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line
              x1="42"
              x2="770"
              y1={174 - f * 145}
              y2={174 - f * 145}
              stroke="#e3e5df"
            />
            <text x="8" y={178 - f * 145} fontSize="12" fill="#747e73">
              {Math.round(game.max * f)}
            </text>
          </g>
        ))}
        {stages.map((s, i) => (
          <text
            key={s}
            x={65 + i * 170}
            y="202"
            textAnchor="middle"
            fontSize="12"
            fill="#747e73"
          >
            {s}
          </text>
        ))}
        {game.players.map((p, i) => {
          let total = 0;
          const pts = p.scores.flatMap((score, j) =>
            score === null
              ? []
              : [[65 + j * 170, 174 - ((total += score) / game.max) * 145]],
          );
          return (
            <g key={p.id}>
              <polyline
                points={pts.map((x) => x.join(",")).join(" ")}
                fill="none"
                stroke={
                  ["#577b60", "#b77460", "#9383b0", "#5d8c9d", "#a2914c"][i % 5]
                }
                strokeWidth="2.5"
              />
              <title>
                {p.name}: {p.scores.filter((x) => x !== null).join(", ")} round
                points
              </title>
              {pts.map(([x, y], j) => (
                <circle
                  key={j}
                  cx={x}
                  cy={y}
                  r="4"
                  fill={
                    ["#577b60", "#b77460", "#9383b0", "#5d8c9d", "#a2914c"][
                      i % 5
                    ]
                  }
                />
              ))}
            </g>
          );
        })}
      </svg>
      <div className="chart-legend">
        {game.players.map((p, i) => (
          <span key={p.id}>
            <i
              style={{
                background: [
                  "#577b60",
                  "#b77460",
                  "#9383b0",
                  "#5d8c9d",
                  "#a2914c",
                ][i % 5],
              }}
            />
            {p.name}
          </span>
        ))}
      </div>
    </section>
  );
}
function Answers({ game }) {
  if (!game.reveal?.length)
    return (
      <p className="fineprint answer-privacy">
        Answers are shown once everyone has submitted that round.
      </p>
    );
  return (
    <details className="answer-reveal">
      <summary>
        Answers <Plus size={18} />
      </summary>
      <div>
        {game.reveal?.map((q, i) => (
          <div className="revealed" key={q.id}>
            <span>{String(i + 1).padStart(2, "0")}</span>
            <div>
              <small>
                {q.label} {q.clue}
              </small>
              <strong>
                {q.answer}
                {q.years ? ` · ${q.years.join(" & ")}` : ""}
              </strong>
            </div>
            {game.results?.[q.id] && (
              <span>
                {game.results[q.id].score} / {game.results[q.id].max}
              </span>
            )}
          </div>
        ))}
      </div>
    </details>
  );
}
function Timeline() {
  return (
    <section className="timeline">
      <span className="eyebrow">THE APPRENTICE</span>
      <h2>Team names over time</h2>
      <div>
        {[
          "2008|Alpha",
          "2009|Empire",
          "2010|Synergy",
          "2013|Evolve",
          "2018|Collaborative",
          "2019|Empower",
          "2022|Diverse",
          "2023|Affinity",
          "2025|Ascendancy",
          "2026|Alpha",
        ].map((s, i) => (
          <motion.article
            key={s}
            initial={{ opacity: 0, y: 12 }}
            whileInView={{ opacity: 1, y: 0 }}
            transition={{ delay: i * 0.08 }}
            viewport={{ once: true }}
          >
            <small>{s.split("|")[0]}</small>
            <b>{s.split("|")[1]}</b>
          </motion.article>
        ))}
      </div>
      <p>
        A possible shift from dominance to collaboration and inclusion, then
        back towards hierarchy. A cultural interpretation, not a proven
        statistical relationship.
      </p>
    </section>
  );
}
function Finale({ game }) {
  const winners = game.players.filter((p) => p.position <= 3);
  return (
    <>
      <section className="finale">
        <div className="confetti" aria-hidden="true">
          {Array.from({ length: 40 }, (_, i) => (
            <i
              key={i}
              style={{
                left: `${(i * 37) % 100}%`,
                background: colours[i % 5],
                animationDelay: `${(i % 8) * 0.3}s`,
                transform: `rotate(${i * 29}deg)`,
              }}
            />
          ))}
        </div>
        <span className="eyebrow">FINAL RESULTS</span>
        <h1>Results</h1>
        <p>All players have finished.</p>
        <div className="podium">
          {[2, 1, 3].map((rank) => (
            <motion.div
              key={rank}
              className={`podium-place place-${rank}`}
              initial={{ opacity: 0, y: 45 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{
                delay: rank === 3 ? 0.5 : rank === 2 ? 2 : 3.5,
                duration: 0.8,
              }}
            >
              {winners
                .filter((p) => p.position === rank)
                .map((p) => (
                  <div key={p.id}>
                    <Avatar p={p} large />
                    <h2>{p.name}</h2>
                    <span>{p.total} points</span>
                  </div>
                ))}
              {winners.some((p) => p.position === rank) && (
                <div
                  className="pedestal"
                  style={{ background: colours[rank - 1] }}
                >
                  {rank === 1 && <Trophy size={24} strokeWidth={1.2} />}
                  <span>{rank}</span>
                </div>
              )}
            </motion.div>
          ))}
        </div>
      </section>
      <Leaderboard game={game} />
      <ProgressChart game={game} />
      <Answers game={game} />
    </>
  );
}
function Marks({ game, action, busy }) {
  const [only, setOnly] = useState(true);
  const [selected, setSelected] = useState(game.round);
  const entries = game.review.filter(
    (m) => (!only || m.review) && m.round === selected,
  );
  return (
    <section className="marks">
      <div className="section-heading">
        <div>
          <span className="eyebrow">MARKING</span>
          <h1>Review marks</h1>
          <p>
            Spelling and aliases are marked automatically. Review meaning here
            before moving on.
          </p>
        </div>
      </div>
      <div className="mark-filters">
        <label>
          Round{" "}
          <select
            value={selected}
            onChange={(e) => setSelected(Number(e.target.value))}
          >
            {stages.map((s, i) => (
              <option value={i} key={s}>
                {s}
              </option>
            ))}
          </select>
        </label>
        <label>
          <input
            type="checkbox"
            checked={only}
            onChange={(e) => setOnly(e.target.checked)}
          />{" "}
          Needs review only
        </label>
      </div>
      {entries.length ? (
        entries.map((m) => (
          <MarkRow
            key={`${m.playerId}-${m.round}-${m.id}`}
            m={m}
            action={action}
            busy={busy}
          />
        ))
      ) : (
        <div className="empty">
          <ShieldCheck size={35} strokeWidth={1} />
          <h2>No marks to review</h2>
          <p>
            {game.phase === "playing"
              ? "Marks appear as players submit rounds."
              : "No marks match this filter."}
          </p>
        </div>
      )}
    </section>
  );
}
function MarkRow({ m, action, busy }) {
  const [score, setScore] = useState(m.score);
  const [reason, setReason] = useState("Reviewed by host");
  useEffect(() => setScore(m.score), [m.score]);
  return (
    <div className="mark-row">
      <div>
        <span className="eyebrow">
          {m.name} · {m.id}
        </span>
        <h3>{m.text || "(blank)"}</h3>
        <p>
          Expected: {m.answer || "A distinct title from the answer bank"}
          {m.years ? ` · ${m.years.join(" / ")}` : ""}
        </p>
        <small>{m.reason}</small>
      </div>
      <div className="mark-edit">
        <label>
          Points
          <select
            value={score}
            onChange={(e) => setScore(Number(e.target.value))}
          >
            {Array.from({ length: m.max * 2 + 1 }, (_, i) => (
              <option key={i} value={i / 2}>
                {i / 2}
              </option>
            ))}
          </select>
        </label>
        <label>
          Reason
          <input
            value={reason}
            maxLength={200}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        <Button
          secondary
          disabled={busy || !reason.trim()}
          onClick={() =>
            action("override", {
              playerId: m.playerId,
              round: m.round,
              id: m.id,
              score,
              reason,
            })
          }
        >
          Save mark <Check size={15} />
        </Button>
      </div>
    </div>
  );
}
function Bank({ room, phase, notify, refresh }) {
  const [bank, setBank] = useState(null);
  const [round, setRound] = useState(0);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api(`/rooms/${room}/bank`)
      .then(setBank)
      .catch((e) => notify(e.message));
  }, [room]);
  if (!bank) return <p>Loading questions…</p>;
  const editable = phase === "lobby";
  const change = (index, key, value) =>
    setBank((b) => {
      const next = structuredClone(b);
      next.rounds[round].questions[index][key] = value;
      if (round === 4 && key === "max")
        next.rounds[round].questions.forEach((q) => (q.max = value));
      return next;
    });
  return (
    <section className="bank">
      <div className="section-heading">
        <div>
          <span className="eyebrow">HOST SETTINGS</span>
          <h1>Question bank</h1>
          <p>
            {editable
              ? "Edit before everyone begins. The answer key stays with the host."
              : "The bank is locked while the game is in progress."}
          </p>
        </div>
        <Button
          disabled={!editable || busy}
          onClick={async () => {
            setBusy(true);
            try {
              await api(
                `/rooms/${room}/bank`,
                {
                  rounds: bank.rounds.map((r) => ({
                    ...r,
                    questions: r.questions.map((q) => ({
                      ...q,
                      aliases: q.aliases.map((a) => a.trim()).filter(Boolean),
                    })),
                  })),
                },
                "PUT",
              );
              notify("Question bank saved.");
              await refresh();
            } catch (e) {
              notify(e.message);
            } finally {
              setBusy(false);
            }
          }}
        >
          Save changes <Check size={16} />
        </Button>
      </div>
      <div className="tabs">
        {stages.map((s, i) => (
          <button
            key={s}
            className={round === i ? "selected" : ""}
            onClick={() => setRound(i)}
          >
            {s}
          </button>
        ))}
      </div>
      <p className="round-note">{bank.rounds[round].note}</p>
      {bank.rounds[round].questions.map((q, i) => (
        <details key={q.id} className="bank-question">
          <summary>
            <span>{q.label || String(i + 1).padStart(2, "0")}</span>
            {q.answer}
            <ChevronRight size={17} />
          </summary>
          <fieldset disabled={!editable}>
            <label className="field">
              Clue
              <textarea
                value={q.clue}
                onChange={(e) => change(i, "clue", e.target.value)}
              />
            </label>
            <div className="two-cols">
              <label className="field">
                Answer
                <input
                  value={q.answer}
                  onChange={(e) => change(i, "answer", e.target.value)}
                />
              </label>
              <label className="field">
                Accepted alternatives (one per line)
                <textarea
                  value={q.aliases.join("\n")}
                  onChange={(e) =>
                    change(i, "aliases", e.target.value.split("\n"))
                  }
                />
              </label>
            </div>
            {q.years && (
              <label className="field">
                Years (comma separated)
                <input
                  defaultValue={q.years.join(", ")}
                  onBlur={(e) =>
                    change(
                      i,
                      "years",
                      e.target.value.split(",").map((s) => Number(s.trim())),
                    )
                  }
                />
              </label>
            )}
            <label className="field">
              Maximum points{round === 4 ? " (all TV answers)" : ""}
              <select
                value={q.max}
                onChange={(e) => change(i, "max", Number(e.target.value))}
              >
                {Array.from(
                  { length: 8 / (q.years ? q.years.length * 2 : 1) },
                  (_, i) => (i + 1) * (q.years ? q.years.length * 2 : 1),
                ).map((points) => (
                  <option key={points} value={points}>
                    {points}
                  </option>
                ))}
              </select>
            </label>
            <p className="fineprint">
              Maximum {q.max} points ·{" "}
              {q.years
                ? "Split equally between name and year within two years"
                : "Full points per correct answer"}
              {q.components ? " · incomplete groups earn half credit" : ""}
            </p>
          </fieldset>
        </details>
      ))}
    </section>
  );
}
function Sources({ sources }) {
  return (
    <section>
      <div className="section-heading">
        <div>
          <span className="eyebrow">REFERENCES</span>
          <h1>Sources</h1>
          <p>
            Research checked on 24 December 2026. Any remaining gaps are
            labelled below.
          </p>
        </div>
      </div>
      <div className="source-list">
        {sources.map((s) => (
          <article key={s.url}>
            <span
              className={`source-status ${s.status === "Needs review" ? "needs-review" : ""}`}
            >
              {s.status}
            </span>
            <h2>
              <a href={s.url} target="_blank" rel="noreferrer">
                {s.title}
                <ArrowUpRight size={17} />
              </a>
            </h2>
            <p>{s.note}</p>
          </article>
        ))}
      </div>
    </section>
  );
}
createRoot(document.getElementById("root")).render(<App />);
