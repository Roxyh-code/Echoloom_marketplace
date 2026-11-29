# Product gallery capture

The README follows the user journey: Discover → Account → Character creation and customization → Research and voice → Publish → Creator payout wallet and monetization → Cast and direct → Save, revisit and export → Buyer wallet and unlock. The README links 40 captures, including five new screenshots showing the signed quote, wallet approval, unlocked story and each creator's earnings.

## Automated capture

The branch-scoped GitHub Actions capture job builds Next.js in production mode and starts an isolated FastAPI browser test server. It does not load a developer's .env, private database, wallet keys or paid provider credentials. Capture-only helpers authenticate via the actual account API, request portraits via the actual creator API, wait for completed images, exercise publishing and casting, and capture a fixed mobile viewport. The production Next.js server does not render development issue badges.

The fixture image provider uses existing development-only sample illustrations; see [sample art provenance](SAMPLE_ART_ASSETS.md). The test does not demonstrate live image generation. Research sources and voice responses are mocked. Wallet onboarding uses ephemeral Ed25519 test keys via a Wallet Standard browser fixture: the real backend verifies challenge signatures and persists payout and buyer wallet bindings. Creator opt-in, publishing and zero-income earnings are tested against the isolated database. The payment quote review capture is a UI-only response fixture; it is not a valid signed quote. The first eight sections remain payment-disabled. The ninth section explicitly enables a separate settlement fixture only in the temporary gallery test server. The buyer fixture signs locally, browser Solana RPC is intercepted, and synthetic transaction/receipt evidence is checked by the existing validators; the normal backend persists the test entitlement and creator attribution. Neither a live wallet send nor real token transfer occurs. Do not describe these screenshots as evidence of live settlement. The standard browser tests remain separate from gallery mode.

## Live provider acceptance

To replace the fixture gallery with real provider output, run the normal application locally with authorized OpenAI, Firecrawl and ElevenLabs settings. Use original or properly licensed characters and a dedicated demo account. Wait for the portrait to finish and verify that the research and voice operations actually succeed. Capture the workflow at a consistent viewport, using a production frontend (`npm run build`, `npm run start`) and the normal backend. Do not include credentials, private user data, development errors, or wallet prompts exposing private information.

For live payment evidence (distinct from the labeled simulated settlement gallery), capture a success screen and earnings after a real Devnet purchase is verified, including the receipt and expected balance changes. Follow [Devnet integration](DEVNET_INTEGRATION.md). Do not remove the fixture disclosure from the README until the relevant images have actually been replaced and verified.

## Manual capture in Linux/WSL or CI

From the repository root, with .venv installed and Node dependencies ready:

```bash
cd web
API_BASE_URL=http://127.0.0.1:8001 npm run build
ECHOLOOM_GALLERY_CAPTURE=1 npx playwright test e2e/marketplace.spec.ts e2e/editorial-ui.spec.ts e2e/mobile-characters.spec.ts e2e/rehearsal.spec.ts e2e/gallery-wallet.spec.ts --reporter=line
```

Review all PNGs in `web/test-results` before replacing `docs/assets/screenshots/editorial-*.png`. Normal testing does not need gallery mode.
