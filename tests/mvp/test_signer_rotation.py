"""Offline tests for canonical dual-signature rotation messages."""
import importlib.util
from pathlib import Path

import pytest
from solders.hash import Hash
from solders.instruction import Instruction
from solders.keypair import Keypair
from solders.message import Message
from solders.pubkey import Pubkey
from solders.transaction import Transaction

spec = importlib.util.spec_from_file_location("rotation", Path(__file__).resolve().parents[2] / "scripts/signer_rotation.py")
rotation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rotation)


def test_dual_signature_preserves_authority_signature():
    authority, new = Keypair(), Keypair()
    tx = rotation.build_transaction(authority.pubkey(), new.pubkey(), Hash.new_unique())
    first = rotation.sign_transaction(tx, authority)
    assert rotation.inspect(first, False)["signature_slots"][0]["valid"]
    final = rotation.sign_transaction(first, new)
    assert final.signatures[0] == first.signatures[0]
    assert all(s["valid"] for s in rotation.inspect(final, False)["signature_slots"])
    assert bytes(final.message) == bytes(tx.message)


def test_unrelated_key_refused():
    authority, new = Keypair(), Keypair()
    tx = rotation.build_transaction(authority.pubkey(), new.pubkey(), Hash.new_unique())
    with pytest.raises(ValueError, match="not a required signer"):
        rotation.sign_transaction(tx, Keypair())


def test_extra_instruction_refused():
    authority, new = Keypair(), Keypair()
    tx = rotation.build_transaction(authority.pubkey(), new.pubkey(), Hash.new_unique())
    msg = tx.message
    original = Instruction(rotation.PROGRAM, rotation.DISCRIMINATOR + bytes(new.pubkey()), [
        rotation.AccountMeta(authority.pubkey(), True, False),
        rotation.AccountMeta(new.pubkey(), True, False),
        rotation.AccountMeta(rotation.CONFIG, False, True)])
    bad = Transaction.new_unsigned(Message.new_with_blockhash(
        [original, Instruction(Pubkey.new_unique(), b"x", [])], authority.pubkey(), msg.recent_blockhash))
    with pytest.raises(ValueError, match="exactly one"):
        rotation.inspect(bad, False)


def test_canonical_config_and_discriminator():
    assert str(rotation.CONFIG) == "9FcbxfJejy34TDxtQkNPp4R5LsB6q8gfx1dJb2S6PiAa"
    assert list(rotation.DISCRIMINATOR) == [210, 214, 216, 251, 156, 63, 235, 1]
