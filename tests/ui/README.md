# Browser UI tests

Headless Chromium (Playwright) loads the **real** `ui/dist/index.mjs` in a small fake KiroCrew host and checks the Settings page and the Test voice tab in light and dark at 1100 px and 390 px. Tooling lives only here; the app has no build and no node dependencies.

```sh
cd tests/ui
npm ci
npx playwright install chromium   # once; CI uses --with-deps
npx playwright test
```

No server, port or network: `harness.mjs` serves the harness and `ui/dist` through request routing, and aborts any other request.

| File | Role |
|---|---|
| `harness/index.html`, `shim-*.mjs` | Fake host: React 18.3.1 on `window.__kirocrew_modules`, same import-map specifiers as the host |
| `harness/fake-sdk.mjs`, `fixtures.mjs` | Fake `@kirocrew/app-sdk` and canned `/settings`, `/usage` answers (PUT/DELETE change the fake state) |
| `harness/host-tokens.css` | Pinned host theme tokens; refresh with `npm run refresh-tokens` after KiroCrew changes its themes |
| `page-fns.mjs`, `base.mjs` | In-page measurements (contrast, overflow, focus ring, scroll regions) and helpers |
| `ui.spec.mjs` | The checks |

Only the default dark and light themes are pinned. `VOICE_MODE_CHROMIUM=/path/to/chromium` overrides the browser. There are no pixel baselines.
