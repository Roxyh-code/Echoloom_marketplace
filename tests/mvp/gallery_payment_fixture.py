"""Isolated gallery-only settlement fixture; never imported by the app.

Real quote, attribution, transaction/receipt validators and entitlement ledger;
synthetic RPC evidence, no network or live token transfers.
"""
import base64
import json
from hashlib import sha256
from struct import pack

from solders.keypair import Keypair
from echoloom.payments import quote, readiness, verification as v
from echoloom.payments.authorization import (
    TOKEN_PROGRAM, decode_pubkey, encode_base58, order_reference_hash, product_hash,
)
from echoloom.payments.receipt import RECEIPT_DISCRIMINATOR, expected_receipt, validate_receipt
from echoloom.payments.solana_rpc import pda


def enable_gallery_payment(settings, directory):
    signer = Keypair()
    path = directory / "gallery-signer.json"
    path.write_text(json.dumps(list(bytes(signer))), encoding="utf-8")
    path.chmod(0o600)
    settings.solana_program_id = str(Keypair().pubkey())
    settings.solana_mint = str(Keypair().pubkey())
    settings.solana_platform_wallet = str(Keypair().pubkey())
    settings.solana_config_pda = pda(settings.solana_program_id, b"marketplace_config")
    domain = sha256(b"gallery-fixture-only").digest()
    settings.solana_deployment_domain_hash = domain.hex()
    settings.solana_backend_signer_path = str(path)
    settings.solana_expected_signer_pubkey = str(signer.pubkey())

    def config(s, signing_key):
        assert signing_key.public_key == settings.solana_expected_signer_pubkey
        return settings.solana_config_pda, domain, 1

    def evidence(s, order, signature):
        assert s is settings and order.program_id == settings.solana_program_id
        slot = 42
        signed = base64.b64decode(order.authorization_message_b64)
        sig = base64.b64decode(order.authorization_signature_b64)
        header = bytes([1, 0]) + pack("<7H", 48, 65535, 16, 65535, 112, 462, 65535)
        payouts = sorted(order.payout_lines, key=lambda p: decode_pubkey(p["wallet"]))
        source = v.recipient_ata(order.buyer_wallet, order.mint)
        dest = [v.recipient_ata(p["wallet"], order.mint) for p in payouts]
        tx = {
            "slot": slot, "transaction": {"signatures": [signature], "message": {
                "accountKeys": [{"pubkey": order.buyer_wallet, "signer": True}],
                "instructions": [
                    {"programId": v.ED25519, "accounts": [],
                     "data": encode_base58(header + decode_pubkey(order.signer_pubkey) + sig + signed)},
                    {"programId": order.program_id, "data": encode_base58(v.PURCHASE),
                     "accounts": [order.buyer_wallet, order.config_pda, order.receipt_pda, order.mint,
                                  source, *dest, *([source] * (3-len(dest))), TOKEN_PROGRAM,
                                  v.SYSTEM, v.INSTRUCTIONS, v.CLOCK]},
                ]}},
            "meta": {"err": None, "innerInstructions": [{"index": 1, "instructions": [
                {"programId": TOKEN_PROGRAM, "parsed": {"type": "transferChecked", "info": {
                    "source": source, "destination": d, "authority": order.buyer_wallet,
                    "mint": order.mint, "tokenAmount": {"decimals": 6, "amount": str(p["amount_minor_units"])},
                }}} for d, p in zip(dest, payouts)
            ]}]},
        }
        _, bump = expected_receipt(order)
        entries = b"".join(decode_pubkey(p["wallet"]) + pack("<Q", p["amount_minor_units"]) for p in payouts).ljust(120, b"\0")
        receipt = RECEIPT_DISCRIMINATOR + bytes([1, bump]) + (
            decode_pubkey(order.buyer_wallet) + order_reference_hash(order.id) + product_hash(order.product_id)
            + decode_pubkey(order.mint) + pack("<QB", order.amount_minor_units, len(payouts))
            + entries + pack("<IqQ", order.config_version, order.expires_at_unix-1, slot)
        )
        assert v.check_transaction(order, signature, tx) == slot
        validate_receipt(receipt, order, slot)
        return "paid", None, slot

    quote.load_config = config
    readiness.load_config = config
    v.chain_evidence = evidence
    settings.solana_payments_enabled = True
