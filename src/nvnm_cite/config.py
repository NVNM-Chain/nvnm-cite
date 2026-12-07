"""Project configuration from .env and the process environment.

Values are loaded, never logged. Code in this package must not print
private keys or token values; callers get parsed values only.

Network identity is a JSON profile in ``nvnm_cite.networks`` plus four
required environment variables: ``NVNM_CHAIN_ID``, ``NVNM_NETWORK_NAME``,
``NVNM_RPC_URL``, and ``NVNM_EXPLORER``. The JSON holds static profile
metadata (gas token, creator, fee token, signing-key env). ``get_network()`` resolves
an explicit argument, then ``NVNM_NETWORK``, then testnet. A manifest that
lists registries must name the same chain id. An empty manifest does not.
``NVNM_RPC_URL`` is the server RPC and the URL given to wallets. Signing
reads the env var named by ``key_env`` and never another profile's key.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from urllib.parse import urlparse

from nvnm_cite.chain.signer import parse_private_key

DEFAULT_NETWORK = "testnet"

_PROFILE_FIELDS = (
    "key",
    "gas_token",
    "label",
    "key_env",
    "creator",
    "fee_token",
    "fee_token_decimals",
)


@dataclass(frozen=True)
class Profile:
    """Static metadata from ``networks/<key>.json``."""

    key: str
    gas_token: str
    label: str
    key_env: str  # env var holding this profile's signing key
    creator: str
    fee_token: str
    fee_token_decimals: int


@dataclass(frozen=True)
class Network:
    key: str
    chain_id: int
    network_name: str
    rpc: str
    explorer: str
    gas_token: str
    label: str
    key_env: str
    creator: str
    fee_token: str
    fee_token_decimals: int

    def rpc_url(self) -> str:
        return self.rpc


def _load_profiles() -> dict[str, Profile]:
    root = resources.files("nvnm_cite.networks")
    found: dict[str, Profile] = {}
    for path in sorted(root.iterdir(), key=lambda item: item.name):
        if not path.name.endswith(".json"):
            continue
        doc = json.loads(path.read_text())
        missing = [field for field in _PROFILE_FIELDS if field not in doc]
        if missing:
            raise ValueError(f"{path.name} missing {missing}")
        key = doc["key"]
        if key != path.name[: -len(".json")]:
            raise ValueError(f"{path.name} declares key {key!r}")
        if key in found:
            raise ValueError(f"duplicate network profile {key!r}")
        found[key] = Profile(
            key=key,
            gas_token=doc["gas_token"],
            label=doc["label"],
            key_env=doc["key_env"],
            creator=doc["creator"],
            fee_token=doc["fee_token"],
            fee_token_decimals=int(doc["fee_token_decimals"]),
        )
    if not found:
        raise ValueError("no network profiles in nvnm_cite.networks")
    if DEFAULT_NETWORK not in found:
        raise ValueError(f"default network {DEFAULT_NETWORK!r} has no profile")
    return found


NETWORKS: dict[str, Profile] = _load_profiles()
TESTNET = NETWORKS["testnet"]
DEVNET = NETWORKS["devnet"]


def network_choices() -> list[str]:
    """Profile keys, for argparse ``choices``."""
    return sorted(NETWORKS)


def match_manifest(network: Network, chain_id: int, manifest_network: str) -> None:
    """Refuse a profile whose pinned manifest names another network or chain."""
    if manifest_network != network.key or chain_id != network.chain_id:
        raise ValueError(
            f"profile {network.key!r} (chain {network.chain_id}) does not match "
            f"manifest {manifest_network!r} (chain {chain_id})"
        )


def _required_chain_id() -> int:
    raw = os.environ.get("NVNM_CHAIN_ID", "").strip()
    if not raw:
        raise ValueError("NVNM_CHAIN_ID is not set")
    try:
        chain_id = int(raw, 10)
    except ValueError as exc:
        raise ValueError("NVNM_CHAIN_ID must be a positive integer") from exc
    if chain_id <= 0:
        raise ValueError("NVNM_CHAIN_ID must be a positive integer")
    return chain_id


def _required_text(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"{name} is not set")
    return value


def _required_url(name: str) -> str:
    value = _required_text(name)
    parsed = urlparse(value)
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError(f"{name} must be an http(s) URL") from exc
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"{name} must be an http(s) URL")
    return value


def resolve_profile(name: str | None = None) -> Network:
    """Resolve a profile and the four required identity env vars.

    The manifest builder uses this so it can write the first manifest for a
    new profile. Every other entry point uses ``get_network()``. Missing or
    invalid ``NVNM_CHAIN_ID``, ``NVNM_NETWORK_NAME``, ``NVNM_RPC_URL``, or
    ``NVNM_EXPLORER`` raises ``ValueError``.
    """
    chosen = name or os.environ.get("NVNM_NETWORK") or DEFAULT_NETWORK
    try:
        profile = NETWORKS[chosen]
    except KeyError:
        raise ValueError(
            f"unknown network {chosen!r}; expected one of {sorted(NETWORKS)}"
        ) from None
    return Network(
        key=profile.key,
        chain_id=_required_chain_id(),
        network_name=_required_text("NVNM_NETWORK_NAME"),
        rpc=_required_url("NVNM_RPC_URL"),
        explorer=_required_url("NVNM_EXPLORER"),
        gas_token=profile.gas_token,
        label=profile.label,
        key_env=profile.key_env,
        creator=profile.creator,
        fee_token=profile.fee_token,
        fee_token_decimals=profile.fee_token_decimals,
    )


def get_network(name: str | None = None) -> Network:
    """Resolve a profile and load its manifest.

    Precedence: explicit arg, then ``NVNM_NETWORK``, then testnet. A manifest
    that lists registries must agree on network key, creator, and chain id.
    An empty manifest loads either way. The four identity env vars are
    required in both cases.
    """
    network = resolve_profile(name)
    # Lazy import: registrymap checks the profile, so this module must finish
    # loading before that import runs.
    from nvnm_cite.chain.registrymap import load_manifest

    load_manifest(network.key)
    return network


def load_dotenv(path: Path | None = None) -> None:
    """Overlay .env values into os.environ (existing variables win)."""
    env_path = path or Path.cwd() / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _env_private_key(env_name: str) -> int:
    raw = os.environ.get(env_name, "")
    if not raw:
        raise RuntimeError(
            f"{env_name} is not set; copy .env.example to .env and fill it in"
        )
    return parse_private_key(raw)


def signing_context(network: Network) -> tuple[int, int]:
    """The single gate for transaction signing: returns (private_key, chain_id).

    The key is the env var named by ``network.key_env``. A key set for
    another profile is never read. ``chain_id`` is ``NVNM_CHAIN_ID``.
    """
    return _env_private_key(network.key_env), network.chain_id
