#!/usr/bin/env bash
# Independent Devnet deployment. Never touches the existing program or project .env.
set -euo pipefail
umask 077
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ACTION="${1:-prepare}"
BUYER="${2:-}"
SIGNER="${3:-BWkA6mqVTtLXcWsrDCybq6Re5szKyj6Q4qLBpmX86Zun}"
RPC="https://api.devnet.solana.com"
STATE="$HOME/.echoloom/independent-devnet"
case "$ACTION" in
  prepare|deploy|verify) ;;
  *) echo "Usage: bash scripts/independent-devnet.sh prepare|deploy|verify BUYER_PUBLIC_KEY [BACKEND_SIGNER_PUBLIC_KEY]" >&2; exit 2 ;;
esac
[[ -n "$BUYER" ]] || { echo "Supply the Devnet buyer wallet public key." >&2; exit 2; }
for tool in git anchor solana solana-keygen cargo-build-sbf node npm tar; do
  command -v "$tool" >/dev/null || { echo "Missing tool: $tool (see docs/INDEPENDENT_DEVNET.md)" >&2; exit 1; }
done
[[ "$(anchor --version)" == "anchor-cli 1.1.2" ]] || { echo "Requires Anchor CLI 1.1.2" >&2; exit 1; }
[[ "$(solana --version)" == solana-cli\ 3.* ]] || { echo "Requires Solana CLI 3.x" >&2; exit 1; }
[[ ! -L "$STATE" ]] || { echo "State directory must not be a symlink" >&2; exit 1; }
mkdir -p "$STATE/keys"
chmod 700 "$STATE" "$STATE/keys"
[[ ! -L "$STATE/keys" ]] || exit 1
# Persistent keys make interrupted deployment recoverable. Never overwrite a key.
for role in program admin pause mint treasury; do
  key="$STATE/keys/$role.json"
  [[ ! -L "$key" ]] || exit 1
  if [[ ! -e "$key" ]]; then
    solana-keygen new --no-bip39-passphrase --silent -o "$key" >/dev/null
  fi
  chmod 600 "$key"
  solana-keygen pubkey "$key" >/dev/null
done
export ECHOLOOM_BOOTSTRAP_AUTHORITY="$(solana-keygen pubkey "$STATE/keys/admin.json")"
PROGRAM="$(solana-keygen pubkey "$STATE/keys/program.json")"
export ECHOLOOM_FALLBACK_STATE="$STATE"
export ECHOLOOM_FALLBACK_BUYER="$BUYER"
export ECHOLOOM_FALLBACK_SIGNER="$SIGNER"
export ECHOLOOM_FALLBACK_RPC="$RPC"
export ANCHOR_PROVIDER_URL="$RPC"
export ANCHOR_WALLET="$STATE/keys/admin.json"
# Use a persistent scratch checkout of the committed Solana tree, separate from the
# Windows repo and all prior deployments. Refuse source changes after staging.
TREE="$(git rev-parse HEAD:solana)"
if [[ -e "$STATE/source-tree" ]]; then
  [[ "$(cat "$STATE/source-tree")" == "$TREE" ]] || {
    echo "Solana source changed since preparation; review before creating a new deployment." >&2; exit 1;
  }
else
  [[ ! -e "$STATE/solana" ]] || { echo "Incomplete scratch setup; inspect $STATE first" >&2; exit 1; }
  git archive HEAD solana | tar -x -C "$STATE"
  mkdir -p "$STATE/solana/target/deploy"
  install -m 600 "$STATE/keys/program.json" "$STATE/solana/target/deploy/echoloom_marketplace-keypair.json"
  # Set both network entries and declare_id in scratch only. Never touch tracked source.
  node - "$STATE/solana" "$PROGRAM" <<'JS'
const fs = require("node:fs");
const [dir, id] = process.argv.slice(2);
const lib = dir + "/programs/echoloom_marketplace/src/lib.rs";
const toml = dir + "/Anchor.toml";
const src = fs.readFileSync(lib, "utf8");
if ((src.match(/declare_id!\("[^"]+"\)/g) || []).length !== 1) throw Error("Unexpected declare_id");
fs.writeFileSync(lib, src.replace(/declare_id!\("[^"]+"\)/, 'declare_id!("' + id + '")'));
const config = fs.readFileSync(toml, "utf8");
if ((config.match(/^echoloom_marketplace = "[^"]+"$/gm) || []).length !== 2) throw Error("Unexpected Anchor program entries");
fs.writeFileSync(toml, config.replace(/^echoloom_marketplace = "[^"]+"$/gm, 'echoloom_marketplace = "' + id + '"'));
JS
  printf '%s\n' "$TREE" > "$STATE/source-tree"
fi
cd "$STATE/solana"
if ! npm ls --depth=0 >/dev/null 2>&1; then npm ci; fi
node scripts/independent-devnet.cjs identity
SO="target/deploy/echoloom_marketplace.so"
IDL="target/idl/echoloom_marketplace.json"
if [[ ! -s "$SO" || ! -s "$IDL" ]]; then
  anchor build
fi
node - "$IDL" "$PROGRAM" <<'JS'
const fs = require("node:fs");
const [file, program] = process.argv.slice(2);
if (JSON.parse(fs.readFileSync(file, "utf8")).address !== program) throw Error("Generated IDL address mismatch");
JS
node scripts/independent-devnet.cjs "$ACTION"
if [[ "$ACTION" == deploy ]]; then
  # Node preflight creates no transactions and returns only after checking the
  # exact Devnet genesis, public identities and available deployment SOL.
  if [[ "$(node scripts/independent-devnet.cjs deployed)" == no ]]; then
    solana program deploy "$SO" --url "$RPC" --keypair "$ANCHOR_WALLET" \
      --upgrade-authority "$ANCHOR_WALLET" --program-id "$STATE/keys/program.json"
  fi
  node scripts/independent-devnet.cjs initialize
  node scripts/independent-devnet.cjs verify
fi
