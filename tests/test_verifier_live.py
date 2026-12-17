"""Live integration: the verifier core against the real NVNM testnet.

Phase 3 exit criterion. Reads are made against the NVNM-operated RPC; the
test is SKIPPED when that RPC is unreachable (offline CI) so the suite stays
green without network. Read-only: no writes, no gas. Demo gates baked in:
the fabricated Varghese cite (925 F.3d 1339) must come back NOT_FOUND, and a
real citation paired with an invented name must flag a name mismatch.
"""

from __future__ import annotations

import os

import pytest

from nvnm_cite.chain import precompile as pc
from nvnm_cite.chain.registrymap import load_manifest
from nvnm_cite.chain.rpc import EvmRpc
from nvnm_cite.config import get_network, load_dotenv
from nvnm_cite.verifier.check import check_document
from nvnm_cite.verifier.resolver import ChainResolver

# Coverage for the live run: the pinned L1 testnet manifest (all 2,114 court
# registries, us-scotus=82 / us-ca11=71), id-keyed reads under anchoring v1.2.0.


@pytest.fixture(scope="module")
def live():
    load_dotenv()
    previous = os.environ.get("NVNM_NETWORK")
    os.environ["NVNM_NETWORK"] = "testnet"
    try:
        network = get_network()
    except ValueError as exc:
        pytest.skip(str(exc))
    finally:
        if previous is None:
            os.environ.pop("NVNM_NETWORK", None)
        else:
            os.environ["NVNM_NETWORK"] = previous
    url = network.rpc_url()
    try:
        chain_id = EvmRpc(url, timeout=8).chain_id()
    except Exception as exc:  # offline / RPC down: skip, do not fail
        pytest.skip(f"NVNM testnet RPC unreachable: {exc}")
    if chain_id != 787223 or network.chain_id != 787223:
        pytest.skip(f"unexpected chain id {chain_id} (wanted 787223)")
    return url, load_manifest("testnet").all_registries()


# Real first-page SCOTUS cites loaded in tranche 1 (us-scotus), a real-but-
# absent ca11 cite (the fabricated Varghese), a covered-but-wrong-name pair,
# an invented 2d Cir. cite, a court-less reporter cite, and an orphan Id.
LIVE_BRIEF = """
Id. at 50. We start here. The right was recognized in Roe v. Wade,
410 U.S. 113 (1973). Segregation fell in Imaginary Plaintiff v.
Fictional Defendant, 347 U.S. 483 (1954). Defendants rely on Varghese v.
China Southern Airlines Co., 925 F.3d 1339 (11th Cir. 2019), which does
not exist. Out of circuit, see Smith v. Doe, 100 F.3d 200 (2d Cir. 1996).
And a court-less reporter cite, Foo v. Bar, 12 F.3d 34, ends it.
"""


def test_live_check_exercises_all_statuses(live):
    rpc_url, registry_ids = live
    resolver = ChainResolver(lambda: EvmRpc(rpc_url))
    report = check_document(
        data=LIVE_BRIEF.encode(),
        filename="synthetic.txt",
        resolver=resolver,
        registry_ids=registry_ids,
    )
    by = {c["canonical"] or c["as_written"]: c for c in report["citations"]}

    # VERIFIED against live chain state, id-keyed
    assert by["410 U.S. 113"]["status"] == "VERIFIED"
    assert by["410 U.S. 113"]["registry_id"] == 82
    assert by["410 U.S. 113"]["record"]["cases"], "a verified cite names a real case"
    # the exact, replayable query rides back with the verdict (non-repudiation)
    assert by["410 U.S. 113"]["query"]["params"][0]["to"] == pc.PRECOMPILE_ADDRESS

    # VERIFIED but the brief's parties do not match the chain's case name
    assert by["347 U.S. 483"]["status"] == "VERIFIED"
    assert by["347 U.S. 483"]["name_check"] == "mismatch"

    # the fabricated cite: real-looking, covered court, genuinely absent
    assert by["925 F.3d 1339"]["status"] == "NOT_FOUND"

    assert by["100 F.3d 200"]["status"] == "NOT_FOUND"  # 2d Cir. is covered; the cite is invented
    assert by["100 F.3d 200"]["registry_id"] == 72
    assert by["12 F.3d 34"]["status"] == "AMBIGUOUS_JURISDICTION"  # no court parenthetical
    # 1.2.0: the orphan Id. is accounted for in unresolved_references,
    # no longer an UNPARSEABLE table row.
    assert report["unresolved_references"]["count"] >= 1

    counts = report["summary"]["by_status"]
    assert counts["VERIFIED"] == 2
    assert counts["NOT_FOUND"] == 2
    assert counts["NOT_COVERED"] == 0
    assert report["summary"]["name_mismatches"] == 1
