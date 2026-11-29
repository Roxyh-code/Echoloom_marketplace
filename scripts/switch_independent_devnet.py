"""Switch only public Solana environment pins after checking a new Devnet deployment.

Run from the repository root in the Windows Python venv. Dry run by default.
The existing backend signing key and private AI settings are never copied or printed.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import secrets
import tempfile
from pathlib import Path
from solders.pubkey import Pubkey
from echoloom.config import Settings
from echoloom.payments.authorization import TOKEN_PROGRAM
from echoloom.payments.readiness import deployment_readiness
from echoloom.payments.signer import check_signer_custody
from echoloom.payments.solana_rpc import pda, account

RPC = "https://api.devnet.solana.com"
OLD_PROGRAM = "DDNC5iENR2hGuqYUWdng2Yru94YugtJLf37QEqutVH4J"
ATA = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")


def public_pins(manifest):
    if manifest.get("network") != "devnet":
        raise ValueError("Expected a Devnet manifest")
    roles = {k: str(Pubkey.from_string(manifest[k])) for k in
             ("program", "config", "mint", "treasury", "signer", "buyer", "treasury_ata", "buyer_ata")}
    if roles["program"] == OLD_PROGRAM:
        raise ValueError("Not an independent deployment")
    if pda(roles["program"], b"marketplace_config") != roles["config"]:
        raise ValueError("Config PDA mismatch")
    for role in ("treasury", "buyer"):
        address = Pubkey.find_program_address([bytes(Pubkey.from_string(roles[role])),
            bytes(Pubkey.from_string(TOKEN_PROGRAM)), bytes(Pubkey.from_string(roles["mint"]))], ATA)[0]
        if str(address) != roles[role + "_ata"]:
            raise ValueError("Token account derivation mismatch")
    from hashlib import sha256
    domain = sha256(("echoloom-independent-devnet-v1:" + roles["program"]).encode()).hexdigest()
    if manifest["domain"] != domain:
        raise ValueError("Deployment domain mismatch")
    backend = dict(SOLANA_PAYMENTS_ENABLED="false", SOLANA_CREATOR_SELF_SERVICE_ENABLED="true",
        SOLANA_RPC_URL=RPC, SOLANA_PROGRAM_ID=roles["program"], SOLANA_CONFIG_PDA=roles["config"],
        SOLANA_MINT=roles["mint"], SOLANA_PLATFORM_WALLET=roles["treasury"],
        SOLANA_DEPLOYMENT_DOMAIN_HASH=domain, SOLANA_EXPECTED_SIGNER_PUBKEY=roles["signer"])
    frontend = dict(NEXT_PUBLIC_SOLANA_CLUSTER="devnet", NEXT_PUBLIC_SOLANA_RPC_URL=RPC,
        NEXT_PUBLIC_ECHOOLOOM_PROGRAM_ID=roles["program"], NEXT_PUBLIC_ECHOOLOOM_CONFIG_PDA=roles["config"],
        NEXT_PUBLIC_ECHOOLOOM_TOKEN_MINT=roles["mint"], NEXT_PUBLIC_ECHOOLOOM_TOKEN_DECIMALS="6",
        NEXT_PUBLIC_ECHOOLOOM_TOKEN_PROGRAM_ID=TOKEN_PROGRAM, NEXT_PUBLIC_ECHOOLOOM_TREASURY_WALLET=roles["treasury"],
        NEXT_PUBLIC_ECHOOLOOM_TREASURY_ATA=roles["treasury_ata"], NEXT_PUBLIC_ECHOOLOOM_PAYMENT_SIGNER=roles["signer"],
        NEXT_PUBLIC_ECHOOLOOM_DOMAIN_HASH=domain)
    return backend, frontend, roles


def patch_env(text, values):
    """Replace only explicit, single-line allowlisted assignments; preserve unrelated settings."""
    pattern = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z_0-9]*)\s*=")
    seen = set()
    lines = []
    for line in text.splitlines(keepends=True):
        match = pattern.match(line)
        key = match[1] if match else None
        if key not in values:
            lines.append(line)
            continue
        if key in seen:
            raise ValueError("Duplicate environment assignment: " + key)
        # Do not silently discard multiline or quoted configuration.
        value = line[match.end():].strip()
        if value.startswith(('"', "'")) and value.count(value[0]) < 2:
            raise ValueError("Multiline environment assignment: " + key)
        seen.add(key)
        newline = "\r\n" if line.endswith("\r\n") else "\n"
        lines.append(key + "=" + values[key] + newline)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    lines.extend(k + "=" + v + "\n" for k,v in values.items() if k not in seen)
    return "".join(lines)


def atomic_write(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(data)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    backend_path, frontend_path = root / ".env", root / "web/.env.local"
    if not backend_path.is_file() or not frontend_path.is_file():
        raise ValueError("Existing backend .env and frontend .env.local are required")
    if backend_path.is_symlink() or frontend_path.is_symlink():
        raise ValueError("Refusing symlinked environment files")
    backend, frontend, roles = public_pins(json.loads(args.manifest.read_text(encoding="utf-8-sig")))
    settings = Settings(_env_file=backend_path)
    reason, public = check_signer_custody(settings.solana_backend_signer_path)
    if reason != "ok" or public != roles["signer"]:
        raise ValueError("Existing backend signer custody does not match new deployment")
    # Validate as if enabled, without changing the actual files or process.
    candidate = settings.model_copy(update={k.lower(): v for k,v in backend.items() if k not in
        ("SOLANA_PAYMENTS_ENABLED", "SOLANA_CREATOR_SELF_SERVICE_ENABLED")} | {"solana_payments_enabled": True})
    ready, reason = deployment_readiness(candidate)
    if not ready:
        raise ValueError("New deployment readiness failed: " + reason)
    for role in ("buyer", "treasury"):
        raw = account(RPC, roles[role+"_ata"], TOKEN_PROGRAM)
        if len(raw) != 165 or raw[:32] != bytes(Pubkey.from_string(roles["mint"])) or raw[32:64] != bytes(Pubkey.from_string(roles[role])):
            raise ValueError("Invalid " + role + " token account")
        if role == "buyer" and int.from_bytes(raw[64:72], "little") < 1_000_000:
            raise ValueError("Buyer has less than one test token")
    paths = [(backend_path,backend),(frontend_path,frontend)]
    originals = [p.read_bytes() for p,_ in paths]
    updates = [patch_env(data.decode("utf-8-sig"), values).encode("utf-8") for data,(_,values) in zip(originals,paths)]
    if not args.apply:
        print("PASS: independent deployment verified; no files changed. Add --apply to switch with payments disabled.")
        return
    backup = Path.home() / ".echoloom" / ("env-backup-" + secrets.token_hex(8))
    backup.mkdir(parents=True, mode=0o700)
    for name,data in zip(("backend.env","frontend.env"), originals):
        atomic_write(backup/name,data)
    try:
        for (p,_),data in zip(paths,updates):
            atomic_write(p,data)
    except Exception:
        for (p,_),data in zip(paths,originals):
            atomic_write(p,data)
        raise
    print("PASS: switched public pins; payments remain disabled. Private environment backups:", backup)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Avoid printing validation errors containing environment values.
        print("Switch failed:", str(exc) if type(exc) is ValueError else type(exc).__name__)
        raise SystemExit(1)
