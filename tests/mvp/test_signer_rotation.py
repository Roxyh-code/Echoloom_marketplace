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


@pytest.fixture
def handoff(monkeypatch):
    authority, new, old, pause = Keypair(), Keypair(), Keypair(), Keypair()
    monkeypatch.setattr(rotation, "HANDOFF_NEW", str(new.pubkey()))
    monkeypatch.setattr(rotation, "HANDOFF_OLD", str(old.pubkey()))
    tx = rotation.sign_transaction(rotation.build_transaction(
        authority.pubkey(), new.pubkey(), Hash.new_unique()), authority)
    return authority, new, old, pause, tx


def test_complete_handoff_verifies_and_broadcasts_once(handoff, monkeypatch):
    authority, new, old, pause, tx = handoff
    sent = []
    def state(url):
        return ((authority.pubkey(), pause.pubkey(),
                 new.pubkey() if sent else old.pubkey()), 2 if sent else 1)
    def rpc(url, method, params):
        if method == "isBlockhashValid":
            return {"value": True}
        if method == "sendTransaction":
            import base64
            signed = Transaction.from_bytes(base64.b64decode(params[0]))
            assert all(s["valid"] for s in rotation.inspect(signed, False)["signature_slots"])
            assert signed.signatures[0] == tx.signatures[0]
            sent.append(signed)
            return str(signed.signatures[0])
        if method == "getSignatureStatuses":
            return {"value": [{"err": None, "confirmationStatus": "confirmed"}]}
        pytest.fail("unexpected RPC: " + method)
    monkeypatch.setattr(rotation, "state", state)
    monkeypatch.setattr(rotation, "rpc_call", rpc)
    assert rotation.complete_handoff(tx, new, "test") == str(tx.signatures[0])
    assert len(sent) == 1


@pytest.mark.parametrize("problem", ["wrong_target", "missing_authority", "expired", "changed_old_signer"])
def test_complete_handoff_refuses_before_broadcast(handoff, monkeypatch, problem):
    authority, new, old, pause, tx = handoff
    if problem == "wrong_target":
        monkeypatch.setattr(rotation, "HANDOFF_NEW", str(Keypair().pubkey()))
    if problem == "missing_authority":
        tx = rotation.build_transaction(authority.pubkey(), new.pubkey(), Hash.new_unique())
    actual_old = Keypair().pubkey() if problem == "changed_old_signer" else old.pubkey()
    monkeypatch.setattr(rotation, "state", lambda _: ((authority.pubkey(), pause.pubkey(), actual_old), 1))
    def rpc(url, method, params):
        assert method == "isBlockhashValid", "unexpected transaction broadcast"
        return {"value": problem != "expired"}
    monkeypatch.setattr(rotation, "rpc_call", rpc)
    def no_sign(*args):
        pytest.fail("must not sign an invalid handoff")
    monkeypatch.setattr(rotation, "sign_transaction", no_sign)
    with pytest.raises(ValueError):
        rotation.complete_handoff(tx, new, "test")
