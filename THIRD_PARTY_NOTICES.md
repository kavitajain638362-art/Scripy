# Third-party components and artwork

Python dependency versions are recorded in `requirements.lock`. Each component retains its upstream license; installation includes the corresponding package metadata and license files. Playwright Python is Apache-2.0 and installed Chromium includes its own notices. See [Playwright license](https://github.com/microsoft/playwright-python/blob/main/LICENSE) and the installed browser's credits.

The former DrissionPage dependency has been replaced with Playwright in the web release and current source. Existing legacy desktop binaries are not part of the web release archive and have not been rebuilt by this change.

`deploy/seccomp_profile.json` is copied from [Microsoft Playwright's Docker profile](https://github.com/microsoft/playwright/blob/main/utils/docker/seccomp_profile.json), under the Playwright Apache-2.0 license. Its license is included as `deploy/PLAYWRIGHT-LICENSE`.

Bundled fonts: Press Start 2P (CodeMan38) and Audiowide (Astigmatic), distributed under the SIL Open Font License. Their notices are included beside the font files in `web/assets/fonts/`.

The spider background was supplied by the project owner from `sblngr cover art design.jpg`. Its visible artwork/credits are preserved. The owner must have the necessary rights for their intended public use; this file does not grant rights to third-party cover art. The striped Scripy wordmark was generated for this project from the supplied typography reference. Application code and branding ownership remain with the project owner; no new application license is assigned by this release.
