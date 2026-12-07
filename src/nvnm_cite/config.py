"""Project configuration from .env and the process environment.

Values are loaded, never logged. Code in this package must not print
private keys or token values; callers get parsed values only.

Every process requires ``NVNM_NETWORK``, ``NVNM_CHAIN_ID``, ``NVNM_RPC_URL``,
``NVNM_EXPLORER``, and ``NVNM_GAS_TOKEN``. ``NVNM_NETWORK`` selects the pinned
court manifest in ``nvnm_cite.chain``. A manifest that lists registries must
name the same chain id. An empty manifest does not. The manifest file's
``creator`` is the runtime court creator. ``NVNM_COURT_CREATOR`` is read only
by ``scripts/build_registry_manifest.py``. ``NVNM_RPC_URL`` is the server RPC
and the URL given to wallets.
Loaders that read a spendable balance also require ``NVNM_FEE_TOKEN`` and
``NVNM_FEE_TOKEN_DECIMALS`` via ``fee_token_config``. Signing reads
``NVNM_PRIVATE_KEY`` and is not called by the web server.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from urllib.parse import urlparse

from nvnm_cite.chain.signer import parse_private_key

_PRIVATE_KEY_ENV = "NVNM_PRIVATE_KEY"
_FEE_TOKEN_ENV = "NVNM_FEE_TOKEN"
_FEE_DECIMALS_ENV = "NVNM_FEE_TOKEN_DECIMALS"
_FEE_TOKEN_RE = re.compile(r"0[xX][0-9a-fA-F]{40}\Z")

_MANIFEST_PREFIX = "registry_manifest_"
_MANIFEST_SUFFIX = ".json"


@dataclass(frozen=True)
class Network:
    key: str
    chain_id: int
    rpc: str
    explorer: str
    gas_token: str
    label: str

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
    return tuple(found)


NETWORKS: tuple[str, ...] = _discover_networks()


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


def _network_key() -> str:
    chosen = os.environ.get("NVNM_NETWORK", "").strip()
    if not chosen:
        raise ValueError("NVNM_NETWORK is not set")
    if chosen not in NETWORKS:
        raise ValueError(
            f"unknown network {chosen!r}; expected one of {list(NETWORKS)}"
        )
    return chosen


def resolve_network() -> Network:
    """Resolve the network from ``NVNM_NETWORK``.

    The manifest builder uses this so it can write a manifest without loading
    it first. Every other entry point uses ``get_network()``. Missing or
    invalid required env vars raise ``ValueError``.
    """
    chosen = _network_key()
    return Network(
        key=chosen,
        chain_id=_required_chain_id(),
        rpc=_required_url("NVNM_RPC_URL"),
        explorer=_required_url("NVNM_EXPLORER"),
        gas_token=_required_text("NVNM_GAS_TOKEN"),
        label=f"NVNM Chain {chosen}",
    )


def get_network() -> Network:
    """Resolve ``NVNM_NETWORK`` and load its manifest.

    A manifest that lists registries must agree on network key and chain id.
    An empty manifest loads either way. The identity env vars are required
    in both cases.
    """
    network = resolve_network()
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


def fee_token_config() -> tuple[str, int]:
    """ERC-20 the loader treats as spendable balance: ``(address, decimals)``.

    Read by ``bulk_load run``, online ``bulk_load status``, and
    ``update --submit``. The web server does not call this.
    """
    token = _required_text(_FEE_TOKEN_ENV)
    if _FEE_TOKEN_RE.fullmatch(token) is None:
        raise ValueError(f"{_FEE_TOKEN_ENV} must be 0x followed by 40 hex characters")
    raw_decimals = os.environ.get(_FEE_DECIMALS_ENV, "").strip()
    if not raw_decimals.isdigit():
        raise ValueError(f"{_FEE_DECIMALS_ENV} must be a non-negative integer")
    return token, int(raw_decimals, 10)


def signing_context(network: Network) -> tuple[int, int]:
    """The single gate for transaction signing: returns (private_key, chain_id).

    Reads ``NVNM_PRIVATE_KEY``. ``chain_id`` is ``NVNM_CHAIN_ID``. The web
    server does not call this.
    """
    raw = os.environ.get(_PRIVATE_KEY_ENV, "")
    if not raw:
        raise RuntimeError(
            f"{_PRIVATE_KEY_ENV} is not set; copy .env.example to .env and fill it in"
        )
    return parse_private_key(raw), network.chain_id
