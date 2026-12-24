# Deployment record · 24 December 2026

- Live URL: https://christmas-life-quiz-2026-idak.onrender.com
- Render service: `srv-dcmp4dsipgvc739vskng`, Frankfurt, one 0.5c-512mb instance.
- Persistent disk: 1 GB at `/var/data`; SQLite database at `/var/data/quiz.sqlite`.
- Blueprint: `exs-dcmp46cs728c73btssf0`; manual sync and manual deployment.
- Deployed application commit: `048051bdb8ea95af584517589d542d35ad76b795`.
- Deployment: `dep-dcmp4ekipgvc739vsng0`, live at 21:45:10 UTC.
- Source: https://github.com/davidwilson92-cpu/DataMaxxing/tree/codex/christmas-life-quiz-2026/christmas-life-quiz
- Existing Zova application, database, root Blueprint and main branch were not changed. The existing beta findings remain applicable to Zova and were not marked resolved by this unrelated quiz build.

Validation: successful hosted build and backend tests; HTTPS health endpoint returned `{ "ok": true }`; final six-browser end-to-end test passed on the public site through every chapter, podium and test-room deletion; no app error logs found after verification. Source/bank keys are absent from the compiled frontend and guarded by host access on the API. Local tests additionally restarted the server against the same SQLite file and verified persisted draft/session recovery.

The test runner and documentation were expanded after the application deployment; those subsequent changes do not alter deployed application code. Automatic deploy remains off.

Cancellation reminder: Dot, 31 December 2026 at 21:44 Europe/London. It is a reminder only. To stop quiz costs, remove the quiz service and associated persistent disk after saving any results wanted. Do not remove the unrelated Zova services. Provider snapshots may retain deleted application data for their retention period.

Remaining practical limits: semantic borderline answers require host review rather than a paid AI model; some historical and BabyCentre source checks are explicitly secondary; Q1 rather than full-year 2026 TV data; browser emulation rather than physical-device testing; single-instance deployment appropriate for a family game.
