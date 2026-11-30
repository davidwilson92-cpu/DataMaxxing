# Media decoder isolation review — 30 November 2026

Review-only correction: image validation no longer imports the video decoder.
An unavailable video decoder returns a safe, retryable HTTP503 before storage or
MediaAsset writes. Existing video content validation remains mandatory.
No deployment, migration, billing, publishing, entitlement or approval changes.

Fault injection reproduced the image/video import coupling. Twenty cold-import
trials and six campaign reproductions did NOT reproduce the original intermittent
ImportError. BACKEND-MEDIA-IMPORT-001 remains open; this mitigation is not a root
cause determination. All79 inherited findings remain retained.

Synthetic Windows SQLite focused validation:33 passed (media decoder isolation,
media inspection and campaigns). Fresh subprocess tests check image independence,
invalid-image rejection and safe video failure. API checks confirm image bytes and
ownership persist, rejected video creates no asset/file and exposes no diagnostic.
Evidence:outputs/zova-android-commercial/iteration39-media-regression.txt.
Full application, PostgreSQL and hosted Linux checks remain required for this
candidate. Physical-device, live/provider and commercial release gates remain open.
