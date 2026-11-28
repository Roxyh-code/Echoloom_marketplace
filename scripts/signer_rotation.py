"""Two-party Devnet signer rotation; compatible with teammate's base64 transaction files.

Only sign a canonical one-instruction rotation, never a transfer or arbitrary
transaction. Recent blockhashes expire quickly; coordinate in a live session.
"""
from __future__ import annotations
import argparse
import base64
import json
import sys
import time
from hashlib import sha256
from pathlib import Path
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import Message
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.transaction import Transaction
from echoloom.config import Settings
from echoloom.payments.signer import check_signer_custody
from echoloom.payments.solana_rpc import DEVNET_GENESIS, account, rpc_call

PROGRAM = Pubkey.from_string("DDNC5iENR2hGuqYUWdng2Yru94YugtJLf37QEqutVH4J")
CONFIG = Pubkey.find_program_address([b"marketplace_config"], PROGRAM)[0]
DISCRIMINATOR = sha256(b"global:rotate_authorized_signer").digest()[:8]


def build_transaction(authority, new_signer, blockhash):
    if authority == new_signer or new_signer == Pubkey.default():
        raise ValueError("Invalid new signer")
    ix = Instruction(PROGRAM, DISCRIMINATOR + bytes(new_signer), [
        AccountMeta(authority, True, False), AccountMeta(new_signer, True, False),
        AccountMeta(CONFIG, False, True)])
    return Transaction.new_unsigned(Message.new_with_blockhash([ix], authority, blockhash))


def decode_transaction(source):
    path = Path(source)
    encoded = path.read_text(encoding="ascii").strip() if len(source) < 240 and path.is_file() else source.strip()
    return Transaction.from_bytes(base64.b64decode(encoded, validate=True))


def inspect(tx, emit=True):
    msg = tx.message
    if len(msg.instructions) != 1 or msg.header.num_required_signatures != 2 or len(tx.signatures) != 2:
        raise ValueError("Expected exactly one rotation instruction and two signature slots")
    authority, new = msg.account_keys[:2]
    expected = build_transaction(authority, new, msg.recent_blockhash)
    if bytes(msg) != bytes(expected.message):
        raise ValueError("Unexpected program, accounts, flags, fee payer, or instruction")
    slots = []
    for key, sig in zip((authority, new), tx.signatures):
        filled = sig != Signature.default()
        valid = filled and sig.verify(key, bytes(msg))
        if filled and not valid:
            raise ValueError("Invalid existing signature")
        slots.append({"public_key": str(key), "filled": filled, "valid": valid})
    summary = {"program_id": str(PROGRAM), "config_pda": str(CONFIG),
               "instruction_name": "rotate_authorized_signer", "fee_payer": str(authority),
               "new_signer": str(new), "blockhash": str(msg.recent_blockhash),
               "signature_slots": slots, "warnings": []}
    if emit:
        print(json.dumps(summary, indent=2))
    return summary


def state(url):
    if rpc_call(url, "getGenesisHash", []) != DEVNET_GENESIS:
        raise ValueError("Only Solana Devnet is allowed")
    raw = account(url, str(CONFIG), str(PROGRAM))
    if len(raw) != 239 or raw[:8] != sha256(b"account:MarketplaceConfig").digest()[:8] or raw[8] != 1:
        raise ValueError("Unexpected marketplace config layout")
    return tuple(Pubkey.from_bytes(raw[i:i+32]) for i in (10, 42, 74)), int.from_bytes(raw[234:238], "little")


def validate_live(tx, url):
    summary = inspect(tx, False)
    (authority, pause, old), version = state(url)
    new = Pubkey.from_string(summary["new_signer"])
    if str(authority) != summary["fee_payer"] or new in (authority, pause, old, Pubkey.default()):
        raise ValueError("Rotation does not match current on-chain authority rules")
    result = rpc_call(url, "isBlockhashValid", [summary["blockhash"], {"commitment": "confirmed"}])
    if result.get("value") is not True:
        raise ValueError("Recent blockhash expired; rebuild and sign again")
    return summary


def write_tx(tx, destination):
    encoded = base64.b64encode(bytes(tx)).decode("ascii")
    if destination:
        Path(destination).write_text(encoded + "\n", encoding="ascii")
    else:
        print(encoded)


def sign_transaction(tx, keypair):
    inspect(tx, False)
    required = list(tx.message.account_keys[:2])
    if keypair.pubkey() not in required:
        raise ValueError("Key is not a required signer")
    sigs = list(tx.signatures)
    sigs[required.index(keypair.pubkey())] = keypair.sign_message(bytes(tx.message))
    return Transaction.populate(tx.message, sigs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("build")
    p.add_argument("--config-authority", required=True)
    p.add_argument("--new-signer", required=True)
    p.add_argument("--out")
    p.add_argument("--rpc-url")
    p = sub.add_parser("inspect")
    p.add_argument("--tx", required=True)
    p = sub.add_parser("sign")
    p.add_argument("--tx", required=True)
    p.add_argument("--keypair", required=True)
    p.add_argument("--out")
    p.add_argument("--rpc-url")
    p = sub.add_parser("submit")
    p.add_argument("--tx", required=True)
    p.add_argument("--rpc-url")
    p.add_argument("--wait", action="store_true")
    p.add_argument("--commitment", choices=("confirmed", "finalized"), default="finalized")
    p.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args(argv)
    try:
        url = getattr(args, "rpc_url", None) or Settings(_env_file=None).solana_rpc_url
        if args.command == "build":
            authority = Pubkey.from_string(args.config_authority)
            new = Pubkey.from_string(args.new_signer)
            (current, pause, old), _ = state(url)
            if authority != current or new in (current, pause, old, Pubkey.default()):
                raise ValueError("Rotation does not match current on-chain authority rules")
            blockhash = Hash.from_string(rpc_call(url, "getLatestBlockhash", [{"commitment": "confirmed"}])["value"]["blockhash"])
            tx = build_transaction(authority, new, blockhash)
            inspect(tx)
            write_tx(tx, args.out)
            return 0
        tx = decode_transaction(args.tx)
        summary = inspect(tx)
        if args.command == "inspect":
            return 0
        validate_live(tx, url)
        if args.command == "sign":
            reason, public = check_signer_custody(args.keypair)
            if reason != "ok":
                raise ValueError("Signer custody check failed: " + reason)
            keypair = Keypair.from_bytes(bytes(json.loads(Path(args.keypair).expanduser().read_text(encoding="utf-8"))))
            if str(keypair.pubkey()) != public:
                raise ValueError("Signer file changed after validation")
            if public == summary["new_signer"] and not summary["signature_slots"][0]["valid"]:
                raise ValueError("Config authority must sign first")
            signed = sign_transaction(tx, keypair)
            inspect(signed)
            write_tx(signed, args.out)
            return 0
        if not all(slot["valid"] for slot in summary["signature_slots"]):
            raise ValueError("Both valid signatures are required")
        signature = rpc_call(url, "sendTransaction", [base64.b64encode(bytes(tx)).decode("ascii"),
            {"encoding": "base64", "preflightCommitment": "confirmed"}])
        print("Transaction signature:", signature, flush=True)
        if not args.wait:
            return 0
        deadline = time.monotonic() + args.timeout
        accepted = {"finalized"} if args.commitment == "finalized" else {"confirmed", "finalized"}
        while time.monotonic() < deadline:
            result = rpc_call(url, "getSignatureStatuses", [[signature], {"searchTransactionHistory": True}])["value"][0]
            if result and result.get("err"):
                raise ValueError("Rotation transaction failed")
            if result and result.get("confirmationStatus") in accepted:
                (_, _, signer), version = state(url)
                if str(signer) != summary["new_signer"]:
                    raise ValueError("Confirmed transaction but signer does not match")
                print("PASS: authorization_signer now equals new signer")
                print("config_version:", version)
                return 0
            time.sleep(1)
        raise ValueError("Confirmation timed out; check signature and on-chain config before retrying")
    except Exception as exc:
        # Only print controlled validation messages, never keypair contents or RPC response bodies.
        print("Rotation failed:", str(exc) if type(exc) is ValueError and str(exc).startswith(("Expected exactly", "Unexpected program", "Invalid existing", "Invalid new", "Rotation does", "Recent blockhash", "Only Solana", "Unexpected marketplace", "Signer custody", "Signer file changed", "Config authority", "Both valid", "Key is not", "Confirmed transaction", "Confirmation timed", "Rotation transaction")) else type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
