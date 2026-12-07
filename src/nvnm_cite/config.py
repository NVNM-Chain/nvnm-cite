"""Project configuration from .env and the process environment.

Values are loaded, never logged. Code in this package must not print
private keys or token values; callers get parsed values only.

Network identity is four required environment variables: ``NVNM_CHAIN_ID``,
``NVNM_NETWORK_NAME``, ``NVNM_RPC_URL``, and ``NVNM_EXPLORER``, plus
``NVNM_NETWORK`` (default ``testnet``) selecting the pinned court manifest in
``nvnm_cite.chain``. Shared L1 protocol metadata (gas token, court creator,
fee token) lives as constants here. A manifest that lists registries must
name the same chain id. An empty manifest does not. ``NVNM_RPC_URL`` is the
server RPC and the URL given to wallets. Signing reads ``NVNM_PRIVATE_KEY``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from urllib.parse import urlparse

from nvnm_cite.chain.signer import parse_private_key

DEFAULT_NETWORK = "testnet"
PRIVATE_KEY_ENV = "NVNM_PRIVATE_KEY"
GAS_TOKEN = "nUSD"
COURT_CREATOR = "nvnm14a3em3mr9mvta9ccgk80wn0dxgzt5lkt2r8trx"
FEE_TOKEN = "0x20C0000000000000000000000000000000000000"
FEE_TOKEN_DECIMALS = 6

_MANIFEST_PREFIX = "registry_manifest_"
_MANIFEST_SUFFIX = ".json"


@dataclass(frozen=True)
class Network:
    key: str
    chain_id: int
    network_name: str
    rpc: str
    explorer: str
    gas_token: str
    label: str
    creator: str
    fee_token: str
    fee_token_decimals: int

    def rpc_url(self) -> str:
        return self.rpc


def _discover_networks() -> tuple[str, ...]:
    root = resources.files("nvnm_cite.chain")
    found = sorted(
        path.name[len(_MANIFEST_PREFIX) : -len(_MANIFEST_SUFFIX)]
        for path in root.iterdir()
        if path.name.startswith(_MANIFEST_PREFIX)
        and path.name.endswith(_MANIFEST_SUFFIX)
    )
    if not found:
        raise ValueError("no registry manifests in nvnm_cite.chain")
    if DEFAULT_NETWORK not in found:
        raise ValueError(f"default network {DEFAULT_NETWORK!r} has no manifest")
    return tuple(found)


NETWORKS: tuple[str, ...] = _discover_networks()


def network_choices() -> list[str]:
    """Known network keys, for argparse ``choices``."""
    return list(NETWORKS)


def match_manifest(network: Network, chain_id: int, manifest_network: str) -> None:
    """Refuse a manifest that names another network or chain."""
    if manifest_network != network.key or chain_id != network.chain_id:
        raise ValueError(
            f"network {network.key!r} (chain {network.chain_id}) does not match "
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


def resolve_network(name: str | None = None) -> Network:
    """Resolve the network and the four required identity env vars.

    The manifest builder uses this so it can write a manifest without loading
    it first. Every other entry point uses ``get_network()``. Missing or
    invalid ``NVNM_CHAIN_ID``, ``NVNM_NETWORK_NAME``, ``NVNM_RPC_URL``, or
    ``NVNM_EXPLORER`` raises ``ValueError``.
    """
    chosen = name or os.environ.get("NVNM_NETWORK") or DEFAULT_NETWORK
    if chosen not in NETWORKS:
        raise ValueError(
            f"unknown network {chosen!r}; expected one of {list(NETWORKS)}"
        )
    network_name = _required_text("NVNM_NETWORK_NAME")
    return Network(
        key=chosen,
        chain_id=_required_chain_id(),
        network_name=network_name,
        rpc=_required_url("NVNM_RPC_URL"),
        explorer=_required_url("NVNM_EXPLORER"),
        gas_token=GAS_TOKEN,
        label=f"NVNM Chain {chosen} ({network_name})",
        creator=COURT_CREATOR,
        fee_token=FEE_TOKEN,
        fee_token_decimals=FEE_TOKEN_DECIMALS,
    )


def get_network(name: str | None = None) -> Network:
    """Resolve the network and load its manifest.

    Precedence: explicit arg, then ``NVNM_NETWORK``, then testnet. A manifest
    that lists registries must agree on network key, creator, and chain id.
    An empty manifest loads either way. The four identity env vars are
    required in both cases.
    """
    network = resolve_network(name)
    # Lazy import: registrymap validates against config, so this module must
    # finish loading before that import runs.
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


def signing_context(network: Network) -> tuple[int, int]:
    """The single gate for transaction signing: returns (private_key, chain_id).

    Reads ``NVNM_PRIVATE_KEY``. ``chain_id`` is ``NVNM_CHAIN_ID``.
    """
    raw = os.environ.get(PRIVATE_KEY_ENV, "")
    if not raw:
        raise RuntimeError(
            f"{PRIVATE_KEY_ENV} is not set; copy .env.example to .env and fill it in"
        )
    return parse_private_key(raw), network.chain_id
