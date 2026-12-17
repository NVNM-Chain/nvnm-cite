"""Network configuration and unified signing key."""

import json
from dataclasses import replace

import pytest

from nvnm_cite import config
from nvnm_cite.chain.registrymap import load_manifest
from nvnm_cite.verifier.check import NOT_COVERED, check_text

_FEE_TOKEN = "0x" + "ab" * 20

_IDENTITY = (
    "NVNM_NETWORK",
    "NVNM_CHAIN_ID",
    "NVNM_RPC_URL",
    "NVNM_EXPLORER",
    "NVNM_GAS_TOKEN",
)


def _clear_identity(monkeypatch):
    for name in _IDENTITY:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("NVNM_MANIFEST_PATH", raising=False)
    monkeypatch.delenv("NVNM_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("NVNM_FEE_TOKEN", raising=False)
    monkeypatch.delenv("NVNM_FEE_TOKEN_DECIMALS", raising=False)


def _set_identity(monkeypatch, chain_id="787223"):
    monkeypatch.setenv("NVNM_NETWORK", "testnet")
    monkeypatch.setenv("NVNM_CHAIN_ID", chain_id)
    monkeypatch.setenv("NVNM_RPC_URL", "https://rpc.nvnm.testnet.nvnmchain.io")
    monkeypatch.setenv("NVNM_EXPLORER", "https://scan.nvnm.testnet.nvnmchain.io")
    monkeypatch.setenv("NVNM_GAS_TOKEN", "nUSD")


def test_resolve_network_reads_nvnm_network(monkeypatch):
    _set_identity(monkeypatch)
    assert list(config.NETWORKS) == ["devnet", "mainnet", "testnet"]
    monkeypatch.delenv("NVNM_NETWORK", raising=False)
    with pytest.raises(ValueError, match="NVNM_NETWORK is not set"):
        config.resolve_network()
    monkeypatch.setenv("NVNM_NETWORK", "mainnet")
    assert config.resolve_network().key == "mainnet"
    monkeypatch.setenv("NVNM_NETWORK", "devnet")
    assert config.resolve_network().key == "devnet"
    monkeypatch.setenv("NVNM_NETWORK", "no-such")
    with pytest.raises(ValueError, match="unknown network"):
        config.resolve_network()


def test_identity_fields_come_from_env(monkeypatch):
    _set_identity(monkeypatch)
    network = config.get_network()
    assert network.chain_id == 787223
    assert network.label == "NVNM Chain testnet"
    assert network.gas_token == "nUSD"
    assert network.rpc_url() == "https://rpc.nvnm.testnet.nvnmchain.io"
    assert network.explorer == "https://scan.nvnm.testnet.nvnmchain.io"
    _set_identity(monkeypatch, "7872")
    monkeypatch.setenv("NVNM_NETWORK", "mainnet")
    monkeypatch.setenv("NVNM_GAS_TOKEN", "OTHER")
    mainnet = config.get_network()
    assert mainnet.label == "NVNM Chain mainnet"
    assert mainnet.gas_token == "OTHER"
    assert mainnet.rpc_url() == network.rpc_url()


def test_identity_env_is_required(monkeypatch):
    _set_identity(monkeypatch)
    monkeypatch.delenv("NVNM_CHAIN_ID", raising=False)
    with pytest.raises(ValueError, match="NVNM_CHAIN_ID is not set"):
        config.resolve_network()


@pytest.mark.parametrize("raw", ["0", "-1", "nope", "1.5", "0x1ec0"])
def test_chain_id_must_be_a_positive_decimal(monkeypatch, raw):
    _set_identity(monkeypatch)
    monkeypatch.setenv("NVNM_CHAIN_ID", raw)
    with pytest.raises(ValueError, match="NVNM_CHAIN_ID must be a positive integer"):
        config.resolve_network()


@pytest.mark.parametrize("name", ["NVNM_NETWORK", "NVNM_GAS_TOKEN"])
def test_shared_env_is_required(monkeypatch, name):
    _set_identity(monkeypatch)
    monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match=f"{name} is not set"):
        config.resolve_network()


@pytest.mark.parametrize("raw, want", [("0", 0), ("6", 6), ("37", 37)])
def test_fee_token_config_accepts_non_negative_decimals(monkeypatch, raw, want):
    monkeypatch.setenv("NVNM_FEE_TOKEN", _FEE_TOKEN)
    monkeypatch.setenv("NVNM_FEE_TOKEN_DECIMALS", raw)
    assert config.fee_token_config() == (_FEE_TOKEN, want)


def test_fee_token_config_keeps_uppercase_prefix(monkeypatch):
    monkeypatch.setenv("NVNM_FEE_TOKEN", "0X" + "ab" * 20)
    monkeypatch.setenv("NVNM_FEE_TOKEN_DECIMALS", "6")
    assert config.fee_token_config() == ("0X" + "ab" * 20, 6)


@pytest.mark.parametrize(
    "token, decimals, match",
    [
        ("", "6", "NVNM_FEE_TOKEN is not set"),
        ("ab" * 20, "6", "40 hex"),
        ("0x1234", "6", "40 hex"),
        ("0x" + "zz" * 20, "6", "40 hex"),
        (_FEE_TOKEN, "", "non-negative integer"),
        (_FEE_TOKEN, "-1", "non-negative integer"),
        (_FEE_TOKEN, "6.0", "non-negative integer"),
    ],
)
def test_fee_token_config_rejects_bad_values(monkeypatch, token, decimals, match):
    monkeypatch.setenv("NVNM_FEE_TOKEN", token)
    monkeypatch.setenv("NVNM_FEE_TOKEN_DECIMALS", decimals)
    with pytest.raises(ValueError, match=match):
        config.fee_token_config()


@pytest.mark.parametrize(
    "name, value",
    [
        ("NVNM_RPC_URL", ""),
        ("NVNM_RPC_URL", "ftp://rpc.example"),
        ("NVNM_RPC_URL", "rpc.example"),
        ("NVNM_EXPLORER", ""),
        ("NVNM_EXPLORER", "not a url"),
        ("NVNM_EXPLORER", "https://:443"),
        ("NVNM_EXPLORER", "https://scan.example:invalid"),
        ("NVNM_EXPLORER", "https://scan.example:99999"),
    ],
)
def test_identity_strings_must_be_set_and_urls_http(monkeypatch, name, value):
    _set_identity(monkeypatch)
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        config.resolve_network()


def test_load_manifest_ignores_rpc_explorer_gas_token_and_court_creator(monkeypatch):
    _set_identity(monkeypatch)
    monkeypatch.delenv("NVNM_RPC_URL", raising=False)
    monkeypatch.delenv("NVNM_EXPLORER", raising=False)
    monkeypatch.delenv("NVNM_GAS_TOKEN", raising=False)
    monkeypatch.delenv("NVNM_COURT_CREATOR", raising=False)
    manifest = load_manifest("testnet")
    assert manifest.registry_id("us-scotus") == 82
    assert manifest.creator == "nvnm14a3em3mr9mvta9ccgk80wn0dxgzt5lkt2r8trx"


def test_empty_manifest_does_not_require_identity(monkeypatch):
    from nvnm_cite.chain.registrymap import MANIFEST_SCHEMA, _agree, _parse

    _clear_identity(monkeypatch)
    raw = json.dumps({
        "schema": MANIFEST_SCHEMA,
        "network": "mainnet",
        "chain_id": None,
        "creator": "x",
        "generated_at": "t",
        "generated_at_block": 0,
        "registries": {},
    })
    assert _agree("mainnet", _parse(raw), "empty.json").ids == {}


def test_populated_manifest_must_match_env_chain_id(monkeypatch):
    _set_identity(monkeypatch, "1")
    with pytest.raises(ValueError, match="does not match"):
        load_manifest("testnet")


def test_signing_context_reads_nvnm_private_key(monkeypatch):
    _set_identity(monkeypatch, "787223")
    network = config.resolve_network()
    monkeypatch.delenv("NVNM_PRIVATE_KEY", raising=False)
    with pytest.raises(RuntimeError, match="NVNM_PRIVATE_KEY is not set"):
        config.signing_context(network)
    monkeypatch.setenv("NVNM_PRIVATE_KEY", "0x" + "11" * 32)
    key, cid = config.signing_context(network)
    assert key == int("11" * 32, 16)
    assert cid == 787223


def test_mainnet_manifest_path_does_not_override_populated(monkeypatch, tmp_path):
    _set_identity(monkeypatch, "7872")
    monkeypatch.setenv("NVNM_NETWORK", "mainnet")
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({
        "schema": "nvnm-cite-registry-manifest/v1",
        "network": "mainnet",
        "chain_id": 7872,
        "creator": "nvnm1from-the-file",
        "generated_at": "2026-11-23T00:00:00Z",
        "generated_at_block": 1,
        "registries": {"us-scotus": {"id": 9}},
    }))
    monkeypatch.setenv("NVNM_MANIFEST_PATH", str(path))
    assert load_manifest("mainnet").registry_id("us-scotus") == 15


def test_mainnet_packaged_manifest_pins_creator(monkeypatch):
    _set_identity(monkeypatch, "7872")
    monkeypatch.setenv("NVNM_NETWORK", "mainnet")
    assert (
        load_manifest("mainnet").creator
        == "nvnm1jj30r7dpnm6s4zzkyk3xyaqw55zpllzyuwmma0"
    )


def test_manifest_path_does_not_override_populated_manifests(monkeypatch, tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text('{"schema": "nvnm-cite-registry-manifest/v1", "network": "testnet",'
                    ' "chain_id": 1, "creator": "x", "generated_at": "t",'
                    ' "generated_at_block": 1, "registries": {}}')
    monkeypatch.setenv("NVNM_MANIFEST_PATH", str(path))
    assert load_manifest("testnet").registry_id("us-scotus") == 82


def test_empty_manifest_does_not_read_the_chain():
    class _Boom:
        def resolve(self, *args, **kwargs):
            raise AssertionError("chain read")

    report = check_text(
        "Roe v. Wade, 410 U.S. 113 (1973).",
        _Boom(),
        registry_ids={},
    )
    assert report["citations"]
    assert {row["status"] for row in report["citations"]} == {NOT_COVERED}


def test_manifest_chain_id_must_match_network(monkeypatch):
    _set_identity(monkeypatch, "787223")
    network = config.get_network()
    bad = replace(network, chain_id=1)
    with pytest.raises(ValueError, match="does not match"):
        config.match_manifest(
            bad, chain_id=network.chain_id, manifest_network="testnet"
        )
    other = replace(network, key="devnet")
    with pytest.raises(ValueError, match="does not match"):
        config.match_manifest(
            other, chain_id=network.chain_id, manifest_network="testnet"
        )
