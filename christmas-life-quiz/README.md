# The Christmas Life Quiz 2026

A complete family quiz with warm ivory, sage, blush, lilac, powder blue and butter-yellow branding. React + Vite frontend, Express API, SQLite persistence and server-sent events. Node 24 or later required.

**Live:** https://christmas-life-quiz-2026-idak.onrender.com

**Hosting:** https://dashboard.render.com/web/srv-dcmp4dsipgvc739vskng — a separate quiz service in My Workspace. Estimated compute + 1 GB disk: $7.25/month before extra usage. Dot reminder scheduled for 31 December 2026, 21:44 UK time, to cancel hosting. This reminder does not cancel anything automatically.

## Run

```sh
npm ci
npm run build
npm start
```

Open http://localhost:3000. Use `npm test` for the six-player backend integration and marking tests. `npx playwright test` tests six separate player browser contexts, mobile layout, upload, refresh, submissions, results and the TV screen with a running server. Chrome is required for that browser configuration.

## Host a game

1. Select **Host a game**. Save **Copy private host link** somewhere private; it restores host access on another browser. The public invite link is different.
2. Share the invite URL, six-character code or QR code. Players enter a name and choose a photograph or take a selfie.
3. Review the **Question bank** and **Sources** before starting. Edit clues, accepted answers, aliases, team years and scoring weights while the room is in the lobby. The maximum recalculates automatically; name/year points scale equally. Changing TV points applies equally to all list slots.
4. Select **Let's begin**. Each player can move freely within the current chapter. Drafts save on the server and locally on the phone; submission locks answers.
5. When all active players submit, answers and provisional marks appear. Use **Review marks** to resolve flagged meanings or change any mark. Every override updates all leaderboards. The host cannot advance with unresolved flags.
6. Use **TV view** for the leaderboard, cumulative chart or answer reveal. Full-screen control is in its header. Keep the host controls on another tab/device.
7. **Reset game** clears answers/scores while retaining players and question edits. **Delete game** removes the room and its photos from the application database. Provider backups may retain older snapshots for their configured retention period.

Players reconnect using the same browser and room link. Clearing browser storage/cookies loses their local recovery credential. After the game starts, joining as a new player is disabled. The host can remove an inactive player to unblock the round.

## Question data

Default maximum: **111 points** (20 + 10 + 34 + 37 + 10).

- Baby: the dated July 2026 BabyCentre community snapshot reported by Rayo; explicitly not national birth registration statistics. The BabyCentre original was inaccessible during research. Leo's clue was updated to avoid the outdated papal count.
- Toddler: Oxford winners 2016–2026, omitting 2020.
- Adult: all supplied team/year pairs cross-checked against the referenced series table; secondary verification is labelled because historical BBC team pages were inaccessible. Alpha is asked once, with two years in either order and one-to-one year matching.
- Parent: historical winners cross-checked against the referenced table; 2025 and 2026 verified directly with TIME. Group names, member names and partial credit are supported, including the 2005 Good Samaritans.
- Parent+: replaced the unverified full-year claim with Ofcom's published BARB Q1 2026 top ten. Method: highest-performing episode per title, TV sets, ages 4+, cumulative average viewing across January–March. The source is figure 32, page 38 of Media Nations 2026 (published 29 July 2026).

Source links and verification limitations are in the host's **Sources** tab. This is not a claim that every biographical detail of every clue has a separate primary-source citation.

## Marking

Server-only normalisation, curated aliases, accent/punctuation handling, conservative typo matching and group-component matching. Phonetic and other uncertain meanings are flagged for human semantic review. No paid AI API is configured. Flags provisionally receive zero, and require host review before advancing. This avoids inventing confident marks for novel descriptions. Known distinct Bush presidents are handled explicitly.

The TV round deduplicates canonical programme matches; related titles remain separate. Host overrides are deliberate final decisions, including when interpreting unrecognised list answers. Override reasons and previous values are stored in the room audit record.

## Persistence and deployment

`DB_PATH` defaults to `data/quiz.sqlite`. The Blueprint mounts a persistent Render disk at `/var/data` and sets `DB_PATH=/var/data/quiz.sqlite`. Run exactly **one instance**: SQLite writes and in-process SSE notifications are designed for this private 5–20 player use case. Restarts preserve rooms and sessions. Disk-backed deployments briefly interrupt connections; clients reconnect.

The app lives in `christmas-life-quiz/` on the `codex/christmas-life-quiz-2026` branch of DataMaxxing. Its nested Blueprint defines only the quiz service and does not change the existing Zova deployment. Automatic deployment is disabled. Use the reviewed nested Blueprint, not the repository's root `render.yaml`.

## Privacy and scope

- Host/player/screen capabilities use 256-bit random tokens. Only their hashes persist on the server. Sessions use HttpOnly, SameSite cookies; production cookies are Secure.
- Answers and future questions never appear in the player bundle/API before the applicable round closes. Hosts can access the full bank.
- Photographs are validated, re-encoded to 192px JPEG without metadata and included only in authenticated room responses. No public photo URL or third-party photo processor is used.
- Request schemas, same-origin checks, rate limits, security headers and room-level authorization apply on the server.
- No analytics, advertising, payment flow, generated music, or external font requests.
- Private room codes are invitations, not individual identity verification. Use the public invite only with family. Keep the host recovery link private.
- Human review handles borderline semantics; no broad AI meaning model is claimed. Physical phone cameras and an actual television have not been exercised; mobile and TV browser layouts have been tested.

## Validation

`npm test`: five suites, including a six-player five-round game with perfect-score reconciliation to 111; staggered/concurrent and duplicate submissions; answer locks; recovery after an actual server restart; room/host access; half-points; year tolerance and repeated years; aliases/misspellings; list duplicates; host override and ties; reset epoch rejection; inactive removal; deletion.

`npx playwright test`: six player browser contexts plus host and TV, phone photo upload, refresh restoration, editing/navigation, submission, live result and next-round transitions. No browser JavaScript errors observed. 390px layout checked for horizontal overflow. The final run against the public HTTPS service completed all five chapters, showed the podium and deleted its synthetic room (33.9 seconds, 24 December 2026). Set `QUIZ_URL` to target a deployed service; tests create and delete their own room.

`npm run build`: production bundle passes. `npm audit`: zero known dependency vulnerabilities at the time of validation.
