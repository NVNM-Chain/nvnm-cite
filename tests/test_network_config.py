"""Network profiles and per-profile signing keys."""

import json
from dataclasses import replace

import pytest

from nvnm_cite import config
from nvnm_cite.chain.registrymap import load_manifest
from nvnm_cite.verifier.check import NOT_COVERED, check_text

_IDENTITY = (
    "NVNM_CHAIN_ID",
    "NVNM_NETWORK_NAME",
    "NVNM_RPC_URL",
    "NVNM_EXPLORER",
)


def _clear_identity(monkeypatch):
    for name in _IDENTITY:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("NVNM_NETWORK", raising=False)
    monkeypatch.delenv("NVNM_MANIFEST_PATH", raising=False)
    monkeypatch.delenv("NVNM_MAINNET_KEY", raising=False)


def _set_identity(monkeypatch, chain_id="787223"):
    monkeypatch.setenv("NVNM_CHAIN_ID", chain_id)
    monkeypatch.setenv("NVNM_NETWORK_NAME", "nvnm-next-testnet-1")
    monkeypatch.setenv("NVNM_RPC_URL", "https://rpc.nvnm.testnet.nvnmchain.io")
    monkeypatch.setenv("NVNM_EXPLORER", "https://scan.nvnm.testnet.nvnmchain.io")


def test_profiles_load_static_fields():
    assert set(config.NETWORKS) == {"testnet", "devnet", "mainnet"}
    assert config.network_choices() == ["devnet", "mainnet", "testnet"]
    assert config.TESTNET.gas_token == "nUSD"
    assert config.TESTNET.key_env == "NVNM_TESTNET_KEY"
    assert config.TESTNET.fee_token_decimals == 6
    assert config.DEVNET.gas_token == "nUSD"
    assert config.DEVNET.key_env == "NVNM_DEVNET_KEY"
    assert config.DEVNET.fee_token == config.TESTNET.fee_token
    mainnet = config.NETWORKS["mainnet"]
    assert mainnet.gas_token == "nUSD"
    assert mainnet.key_env == "NVNM_MAINNET_KEY"
    assert mainnet.fee_token == config.TESTNET.fee_token
    assert mainnet.fee_token_decimals == 6
    assert mainnet.creator == config.TESTNET.creator


def test_resolve_profile_precedence(monkeypatch):
    _set_identity(monkeypatch)
    monkeypatch.delenv("NVNM_NETWORK", raising=False)
    assert config.resolve_profile().key == "testnet"
    monkeypatch.setenv("NVNM_NETWORK", "devnet")
    assert config.resolve_profile().key == "devnet"
    assert config.resolve_profile("mainnet").key == "mainnet"
    with pytest.raises(ValueError, match="unknown network"):
        config.resolve_profile("no-such")


def test_identity_fields_come_from_env(monkeypatch):
    _set_identity(monkeypatch)
    network = config.get_network("testnet")
    assert network.chain_id == 787223
    assert network.network_name == "nvnm-next-testnet-1"
    assert network.rpc_url() == "https://rpc.nvnm.testnet.nvnmchain.io"
    assert network.explorer == "https://scan.nvnm.testnet.nvnmchain.io"
    assert network.key_env == "NVNM_TESTNET_KEY"
    mainnet = config.get_network("mainnet")
    assert mainnet.creator == config.TESTNET.creator
    assert mainnet.fee_token == config.TESTNET.fee_token
    assert mainnet.rpc_url() == network.rpc_url()


def test_identity_env_is_required(monkeypatch):
    _set_identity(monkeypatch)
    monkeypatch.delenv("NVNM_CHAIN_ID", raising=False)
    with pytest.raises(ValueError, match="NVNM_CHAIN_ID is not set"):
        config.resolve_profile("testnet")


@pytest.mark.parametrize("raw", ["0", "-1", "nope", "1.5", "0x1ec0"])
def test_chain_id_must_be_a_positive_decimal(monkeypatch, raw):
    _set_identity(monkeypatch)
    monkeypatch.setenv("NVNM_CHAIN_ID", raw)
    with pytest.raises(ValueError, match="NVNM_CHAIN_ID must be a positive integer"):
        config.resolve_profile("mainnet")


@pytest.mark.parametrize(
    "name, value",
    [
        ("NVNM_NETWORK_NAME", ""),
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
        config.resolve_profile("mainnet")


def test_populated_manifest_must_match_env_chain_id(monkeypatch):
    _set_identity(monkeypatch, "1")
    with pytest.raises(ValueError, match="does not match"):
        load_manifest("testnet")


def test_signing_context_testnet(monkeypatch):
    _set_identity(monkeypatch, "787223")
    monkeypatch.setenv("NVNM_TESTNET_KEY", "0x" + "11" * 32)
    key, chain_id = config.signing_context(config.get_network("testnet"))
    assert key == int("11" * 32, 16)
    assert chain_id == 787223


def test_signing_context_devnet(monkeypatch):
    _set_identity(monkeypatch, "787222")
    monkeypatch.delenv("NVNM_TESTNET_KEY", raising=False)
    monkeypatch.setenv("NVNM_DEVNET_KEY", "0x" + "33" * 32)
    key, chain_id = config.signing_context(config.get_network("devnet"))
    assert key == int("33" * 32, 16)
    assert chain_id == 787222


def test_devnet_signing_does_not_reuse_testnet_key(monkeypatch):
    _set_identity(monkeypatch, "787222")
    monkeypatch.setenv("NVNM_TESTNET_KEY", "0x" + "11" * 32)
    monkeypatch.delenv("NVNM_DEVNET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="NVNM_DEVNET_KEY is not set"):
        config.signing_context(config.get_network("devnet"))


def test_testnet_signing_does_not_reuse_devnet_key(monkeypatch):
    _set_identity(monkeypatch, "787223")
    monkeypatch.setenv("NVNM_DEVNET_KEY", "0x" + "33" * 32)
    monkeypatch.delenv("NVNM_TESTNET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="NVNM_TESTNET_KEY is not set"):
        config.signing_context(config.get_network("testnet"))


def test_mainnet_manifest_path_must_match_chain_id(monkeypatch, tmp_path):
    _clear_identity(monkeypatch)
    _set_identity(monkeypatch, "7872")
    path = tmp_path / "manifest.json"

    def write(chain_id):
        path.write_text(json.dumps({
            "schema": "nvnm-cite-registry-manifest/v1",
            "network": "mainnet",
            "chain_id": chain_id,
            "creator": config.TESTNET.creator,
            "generated_at": "2026-11-23T00:00:00Z",
            "generated_at_block": 1,
            "registries": {"us-scotus": {"id": 9}},
        }))

    monkeypatch.setenv("NVNM_MANIFEST_PATH", str(path))
    write(7872)
    assert load_manifest("mainnet").registry_id("us-scotus") == 9
    write(1)
    with pytest.raises(ValueError, match="does not match"):
        load_manifest("mainnet")


def test_mainnet_manifest_path_must_match_creator(monkeypatch, tmp_path):
    _clear_identity(monkeypatch)
    _set_identity(monkeypatch, "7872")
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({
        "schema": "nvnm-cite-registry-manifest/v1",
        "network": "mainnet",
        "chain_id": 7872,
        "creator": "nvnm1someoneelse",
        "generated_at": "2026-11-23T00:00:00Z",
        "generated_at_block": 1,
        "registries": {"us-scotus": {"id": 9}},
    }))
    monkeypatch.setenv("NVNM_MANIFEST_PATH", str(path))
    with pytest.raises(ValueError, match="creator"):
        load_manifest("mainnet")


def test_manifest_path_does_not_override_published_profiles(monkeypatch, tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text('{"schema": "nvnm-cite-registry-manifest/v1", "network": "testnet",'
                    ' "chain_id": 1, "creator": "x", "generated_at": "t",'
                    ' "generated_at_block": 1, "registries": {}}')
    monkeypatch.setenv("NVNM_MANIFEST_PATH", str(path))
    assert load_manifest("testnet").registry_id("us-scotus") == 82


def test_mainnet_signing_uses_its_own_key(monkeypatch):
    _set_identity(monkeypatch, "7872")
    monkeypatch.setenv("NVNM_TESTNET_KEY", "0x" + "11" * 32)
    monkeypatch.delenv("NVNM_MAINNET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="NVNM_MAINNET_KEY is not set"):
        config.signing_context(config.get_network("mainnet"))
    monkeypatch.setenv("NVNM_MAINNET_KEY", "0x" + "44" * 32)
    key, chain_id = config.signing_context(config.get_network("mainnet"))
    assert key == int("44" * 32, 16)
    assert chain_id == 7872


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


def test_manifest_chain_id_must_match_profile(monkeypatch):
    _set_identity(monkeypatch, "787223")
    network = config.get_network("testnet")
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
