"""Default chain identity for the suite.

Tests that load the packaged testnet manifest need ``NVNM_CHAIN_ID=787223``.
``setdefault`` leaves an explicit environment alone, so an opt-in live run
against another network can set the four variables itself. A shell that
exports a different ``NVNM_CHAIN_ID`` will fail tests that load the testnet
manifest.
"""

from __future__ import annotations

import os

os.environ.setdefault("NVNM_CHAIN_ID", "787223")
os.environ.setdefault("NVNM_NETWORK_NAME", "nvnm-next-testnet-1")
os.environ.setdefault("NVNM_RPC_URL", "https://rpc.nvnm.testnet.nvnmchain.io")
os.environ.setdefault("NVNM_EXPLORER", "https://scan.nvnm.testnet.nvnmchain.io")
