from hashlib import sha256
import pytest
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from scripts.switch_independent_devnet import public_pins, patch_env, ATA, OLD_PROGRAM
from echoloom.payments.authorization import TOKEN_PROGRAM
from echoloom.payments.solana_rpc import pda


def fixture_manifest():
    m = {k: str(Keypair().pubkey()) for k in ("program","mint","treasury","signer","buyer")}
    m.update(network="devnet", config=pda(m["program"], b"marketplace_config"),
        domain=sha256(("echoloom-independent-devnet-v1:"+m["program"]).encode()).hexdigest())
    for role in ("treasury","buyer"):
        m[role+"_ata"] = str(Pubkey.find_program_address([bytes(Pubkey.from_string(m[role])),
            bytes(Pubkey.from_string(TOKEN_PROGRAM)),bytes(Pubkey.from_string(m["mint"]))],ATA)[0])
    return m


def test_public_pins_consistent_and_disabled():
    m = fixture_manifest()
    m["backend"] = {"OPENAI_API_KEY": "untrusted", "SOLANA_PAYMENTS_ENABLED": "true"}
    backend, frontend, _ = public_pins(m)
    assert backend["SOLANA_PAYMENTS_ENABLED"] == "false"
    assert backend["SOLANA_PROGRAM_ID"] == frontend["NEXT_PUBLIC_ECHOOLOOM_PROGRAM_ID"]
    assert backend["SOLANA_MINT"] == frontend["NEXT_PUBLIC_ECHOOLOOM_TOKEN_MINT"]
    assert backend["SOLANA_EXPECTED_SIGNER_PUBKEY"] == frontend["NEXT_PUBLIC_ECHOOLOOM_PAYMENT_SIGNER"]
    assert "OPENAI_API_KEY" not in backend
    assert "SOLANA_BACKEND_SIGNER_PATH" not in backend


@pytest.mark.parametrize("field,value", [("network","mainnet"),("program",OLD_PROGRAM),
    ("domain","00"*32),("config",str(Keypair().pubkey())),("buyer_ata",str(Keypair().pubkey()))])
def test_reject_wrong_deployment(field,value):
    m = fixture_manifest()
    m[field] = value
    with pytest.raises(ValueError):
        public_pins(m)


def test_env_preserves_unrelated_settings_and_disables_payment():
    original = '# sample\r\nLLM_API_KEY="not-a-real-secret"\r\nSOLANA_BACKEND_SIGNER_PATH=C:/keys/signer.json\r\nSOLANA_PAYMENTS_ENABLED=true\r\nDATABASE_URL=sqlite:///test.db'
    result = patch_env(original, {"SOLANA_PAYMENTS_ENABLED":"false", "SOLANA_MINT":"public"})
    assert '# sample\r\nLLM_API_KEY="not-a-real-secret"\r\nSOLANA_BACKEND_SIGNER_PATH=C:/keys/signer.json\r\n' in result
    assert "DATABASE_URL=sqlite:///test.db\n" in result
    assert "SOLANA_PAYMENTS_ENABLED=false" in result
    assert "SOLANA_PAYMENTS_ENABLED=true" not in result
    assert "SOLANA_MINT=public" in result
    with pytest.raises(ValueError, match="Duplicate"):
        patch_env("SOLANA_MINT=a\nSOLANA_MINT=b\n", {"SOLANA_MINT":"c"})
