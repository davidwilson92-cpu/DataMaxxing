# December dependency remediation

The 5 December 2026 hosted audit failed on OAuthlib 3.3.1 and Pillow 12.3.0.
The report identifies patched versions in OAuthlib 4.0.1 and Pillow 13.0.0;
both are now explicitly pinned. No audit exclusions were introduced.

Tweepy 4.16.0 and the current 4.17.0 metadata require OAuthlib below 4. The
application only used its OAuth1 text posting client. That dependency is removed
in favour of a small OAuthlib-signed HTTP transport with fixed vendor endpoints,
bounded timeouts, fixed error messages and no automatic retries. The standalone
operator image-upload helper also uses this transport; its existing workflow
file installs patched dependencies. It remains outside worker pause control as
documented in PUBLISHING_PAUSE.md.

Mocked contract tests verify text/media payloads, Authorization headers, bounded
transport, single-attempt behavior and file closure. Full application, image
handling, PostgreSQL, restore, container and fresh audit checks must pass.
Actual provider acceptance still requires an approved synthetic-account exercise;
no production credentials or live posts are used in these checks.

Sources: [OAuthlib release](https://pypi.org/project/oauthlib/4.0.1/),
[OAuthlib signing API](https://oauthlib.readthedocs.io/en/latest/oauth1/client.html),
[Pillow release](https://pypi.org/project/pillow/13.0.0/).

This is targeted vulnerability remediation, not a complete transitive dependency
lock or proof against undisclosed vulnerabilities. The broader dependency
guardrail remains partial.
