# Publishing pause controls

Owners can open Account → Pause or resume publishing for the selected workspace.
Pausing preserves due jobs; resuming permits those jobs to start sending. The
page explains both consequences. The server derives the owner and workspace
from authenticated context, never from an actor supplied in the request body.

Operations use GET/POST `/internal/publishing-control` with a dedicated
`PUBLISHING_CONTROL_SECRET` bearer credential. The existing status/scheduler
credential does not grant this power. No credential or live control has been
created or changed during implementation. A POST supplies `paused` and the
revision returned by GET. Stale revisions return 409 rather than silently
overriding another operator. Workspace controls follow the same rule at
`/api/publishing-control`. Resuming a workspace cannot override a global pause.

Workers lock the global control and workspace control before committing their
conditional send claim. Pause changes use the same lock order. Once that claim
commits, the send is in flight and cannot be recalled. This applies to reviewed
Studio jobs, older scheduled jobs and the legacy X queue (global pause). Read-only
provider reconciliation continues while paused. Unknown outcomes remain unknown;
resume never queues them again. Standalone operator scripts outside the app's
worker paths are not governed by this control.

Migration `20261205_publishing_controls` adds two empty tables. Control rows are
created with conflict-safe inserts; existing work and customer identities are
unchanged. Pause changes and their actor/revision events commit together. ORM
guards and database UPDATE/DELETE triggers protect this event history. This is
not a complete immutable audit of every application action, nor protection from
a database owner who can remove triggers. Named staff identities, restricted
database roles and external tamper evidence remain outstanding.

Deploy only after isolated migration/restore and operational review. An older
worker ignores these controls: never roll back workers while relying on a
pause. Stop worker processes, reconcile in-flight outcomes and retain the new
tables/history when rolling forward. Hosting adoption, global pause exercises
and load/availability evidence remain open; paid staging and MFA remain deferred.
