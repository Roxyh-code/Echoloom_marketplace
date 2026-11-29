# Independent Devnet fallback (only if the original signer handoff cannot finish)

The existing program is untouched. This runbook builds and deploys a new program using the same tracked Rust source and a fresh program ID, config PDA, classic six-decimal test mint and treasury. The existing backend authorization signer is reused (public key only in WSL); admin and program upgrade authority share one dedicated test-only key for speed. Pause and treasury keys are separate. Mint authority is the admin. No teammate, AI API, old mint authority or old config authority is required. Test tokens have no cash value.

## Prepare now, without deploying

On Windows, use WSL2 Ubuntu. If WSL is not installed, run `wsl --install` in PowerShell and follow the restart/setup prompts. Install the official Solana/Rust/Anchor toolchain in Ubuntu following https://solana.com/docs/intro/installation/dependencies . This workspace requires Anchor CLI 1.1.2 (select it via AVM) and Solana CLI 3.x, plus Node/npm, Git and cargo-build-sbf. Verify versions before proceeding. The script uses the committed Solana tree (not uncommitted files) and does not change global Solana CLI configuration.

From the updated repository in Ubuntu (WSL path for the Windows checkout):

```bash
cd "/mnt/f/课程/marketplace/Echoloom_marketplace"
bash scripts/independent-devnet.sh prepare EXeobQB6rXmgf5TZ26cPiGWz1qJdMZfKtygqjgEv9PZc
```

The buyer address above is the existing demo consumer wallet; replace it only **before** initial preparation if needed. The optional third argument overrides the default existing backend public signer (BWkA6mqVTtLXcWsrDCybq6Re5szKyj6Q4qLBpmX86Zun). Never pass private key material. The script generates owner-only keys and a persistent Linux scratch build under `~/.echoloom/independent-devnet`, builds with the new immutable bootstrap public key, and reports a conservative SOL rent/buffer/fee budget from Devnet RPC. No blockchain write is performed by prepare. Keep the Linux directory private; never archive or publish it.

Fund only the printed **new admin public address** with Devnet SOL using https://faucet.solana.com/ or a controlled funded Devnet wallet. The public faucet is rate limited; actual required SOL depends on compiled program size, and the conservative budget is not a guaranteed fee. No mainnet SOL or purchase of real SOL is needed. Also check the consumer has Devnet SOL for checkout/ATA fees. If insufficient test SOL cannot be acquired, use the existing local validator test suite as a separate non-Devnet fallback.

## Activate only if the teammate handoff fails

```bash
bash scripts/independent-devnet.sh deploy EXeobQB6rXmgf5TZ26cPiGWz1qJdMZfKtygqjgEv9PZc
```

This explicitly submits a new Devnet program deployment, initializes the mint and config, creates treasury and buyer token accounts, and funds the buyer once with 100 new test tokens. No transaction against the original program is sent. It validates exact deployed program bytes, upgrade authority, mint, config and token accounts before writing public deployment.json and environment fragments in the state directory. Existing program/mint/config accounts are checked before reuse; no automatic upgrade or key overwrite. If deployment is interrupted, inspect the CLI output and Devnet balances/buffer accounts before retrying; Solana program deployment is not atomic. If buyer funding is ambiguous, the script fails closed rather than minting again.

```bash
bash scripts/independent-devnet.sh verify EXeobQB6rXmgf5TZ26cPiGWz1qJdMZfKtygqjgEv9PZc
```

Copy ONLY the public deployment manifest to Windows Downloads (replace Windows user name if necessary):

```bash
cp ~/.echoloom/independent-devnet/deployment.json /mnt/c/Users/Yang/Downloads/independent-devnet.json
```

Stop the local frontend/backend first. From the Windows repo root and activated .venv:

```powershell
python scripts/switch_independent_devnet.py --manifest "$HOME\Downloads\independent-devnet.json"
python scripts/switch_independent_devnet.py --manifest "$HOME\Downloads\independent-devnet.json" --apply
```

The first command is a dry run. It verifies the new deployment using normal backend readiness checks and the actual existing backend signer keypair. The second backs up both environment files outside the repository and updates only public Solana pins, leaving payments disabled. AI API keys, database configuration and backend signer path are preserved. Check that no conflicting shell environment variables override these settings. Keep backup files private; restore both if reverting (with app stopped). The original hardcoded handoff checker/rotation script still targets the original deployment; use the new verify and switch dry-run instead.

After checking buyer SOL and creator payout bindings, set `SOLANA_PAYMENTS_ENABLED=true` in backend .env, restart both app services (rebuild frontend if production). Use a fresh scene with two eligible monetized public listings and a distinct buyer account. Do not retry an old deployment's pending order under new pins. Do not delete existing records or claim migration of old token balances: the new mint is independent. Verify a genuine one-token purchase, 45/45/10 distribution, receipt, 40→80 story allowance and creator earnings. Existing creator wallet addresses can receive the new mint via newly created ATAs.

## Scope and limitations

This is a Devnet-only fallback, not a production key management solution or a successful deployment claim. Prepare and deploy must run on a machine with the pinned toolchain and sufficient faucet/test SOL. CI syntax and offline unit tests are not evidence of successful compilation or deployment. Never merge a real keypair, build scratch folder, .env or private backup. A successful original rotation makes this fallback unnecessary; leave it unused.
