# Deploying NVNM Cite

Ops handoff for running the public instance (nvnmcite.com). The app is one
stateless container; NVNM Chain is the backend. Nothing here requires a
database, a volume, a secret, or a backup.

## Image

- `ghcr.io/nvnm-chain/nvnm-cite` — built and pushed by
  [.github/workflows/ci.yml](../.github/workflows/ci.yml). Every push to
  `main` publishes `latest` plus a `sha-<commit>` tag; a human-pushed `v*`
  git tag publishes the matching semver image. After tests pass on `main`,
  CI tags HEAD as `v` plus the version already in `pyproject.toml` if that
  tag does not exist. Bump in the PR with `make bump-patch` (or
  `bump-minor` / `bump-major` / `make bump VERSION=X.Y.Z`); that updates
  every hardcoded copy and refreshes `uv.lock`. CI never edits `pyproject.toml` and never pushes a
  commit. Put `[skip tag]` in the merge commit to skip it. Platforms: `linux/amd64` and `linux/arm64`.
- Before anything is pushed, CI runs the full test suite and a container
  smoke test: the image must boot, serve `/`, and report a reachable
  RPC, a chain id matching `NVNM_CHAIN_ID`, full manifest coverage, and telemetry off.
- The GHCR package is linked to this public repo and is publicly pullable
  (verified 2026-08-04): no registry credentials are needed to pull.

Local run, no Kubernetes needed:

```bash
docker run --rm -p 8787:8787 \
  -e NVNM_NETWORK=testnet \
  -e NVNM_CHAIN_ID=787223 \
  -e NVNM_RPC_URL=https://rpc.nvnm.testnet.nvnmchain.io \
  -e NVNM_EXPLORER=https://scan.nvnm.testnet.nvnmchain.io \
  -e NVNM_GAS_TOKEN=nUSD \
  ghcr.io/nvnm-chain/nvnm-cite:latest
```

## Runtime shape

- Single process: `python -m nvnm_cite.webapp --host 0.0.0.0 --port 8787
  --data-dir /app/data` (the image CMD). Container port **8787**, plain HTTP;
  TLS belongs to the ingress.
- Stateless. Uploads are parsed in memory and discarded with the response;
  nothing is persisted server-side.
- **No secrets.** The server never holds keys and never signs anything; the
  one write path (recording a filing receipt) is signed in the user's own
  browser wallet, with the user's own gas. Never mount a `.env` into it.
- Only runtime dependency: the RPC named by `NVNM_RPC_URL`. The process does not start if that RPC is unreachable or its `eth_chainId` is not `NVNM_CHAIN_ID`. Chain reads are free.
- Runs as non-root (uid 10001) and handles SIGTERM with a clean shutdown.
  `readOnlyRootFilesystem` is fine; if enabled, mount an emptyDir at `/tmp`
  (PDF parsing may use it).
- `/app/data` is an optional read-only mount for a local index
  (`corpus.sqlite` / `chain_index.sqlite`). It only adds status-panel counts;
  the chain is always the lookup authority. The public instance runs without it.

## Configuration

The process does not start until `NVNM_NETWORK`, `NVNM_CHAIN_ID`, `NVNM_RPC_URL`, `NVNM_EXPLORER`, and `NVNM_GAS_TOKEN` are set and a live `eth_chainId` matches `NVNM_CHAIN_ID`. An unknown network stops the app at boot. `NVNM_RPC_URL` is the server RPC and the URL given to browser wallets.

| Variable | Required | Notes |
|---|---|---|
| `NVNM_NETWORK` | yes | `testnet`, `mainnet`, or `devnet`. Selects the pinned court manifest. One process serves one network. |
| `NVNM_CHAIN_ID` | yes | Positive decimal chain id. A populated court manifest must name the same id. Live values checked 2026-12-04: mainnet `7872`, testnet `787223`, devnet `787222`. |
| `NVNM_RPC_URL` | yes | `http` or `https` URL for server calls and wallet `public_rpc`. |
| `NVNM_EXPLORER` | yes | `http` or `https` block explorer URL. |
| `NVNM_GAS_TOKEN` | yes | Gas-token symbol returned by `/api/status`. Current networks use `nUSD`. |
| `NVNM_COURT_CREATOR` | builder only | Whose court registries `scripts/build_registry_manifest.py` pins. The web server, CLI, and loaders do not read it. `/api/status` returns the creator stored in the manifest file. |
| `NVNM_FEE_TOKEN` | loaders only | `0x` plus 40 hex characters. ERC-20 balance `bulk_load` and `update --submit` check. The web image does not read it. |
| `NVNM_FEE_TOKEN_DECIMALS` | loaders only | Non-negative integer. Current networks use `6`. The web image does not read it. |
| `NVNM_PRIVATE_KEY` | writers only | Signing key for the active process. Do not set it on the web image. `nvnm-cite anchor`, `bulk_load run`, online `bulk_load status`, and `update --submit` read it. |
| `NVNM_MANIFEST_PATH` | no | Read only when the packaged manifest lists no registries. Ignored once it lists them. `nvnm-cite manifest-verify` exits 2 while the effective manifest is empty. |

Telemetry (aggregate by-citation lookup counts) is **off** because the image
CMD passes no `--telemetry` flag. Leave it off; turning it on is a product
decision, not an ops setting.

A second hostname can run the same image with a different `NVNM_NETWORK` and the identity variables for that chain. Reads are free. Set them in the deploy that rolls the image.

## Health and monitoring

- `GET /api/status` is the health check. It returns **HTTP 200 whenever the
  process is healthy**; chain health is reported in the JSON body (cached
  10 s, probed with a 4 s RPC timeout so it fails fast instead of hanging).
  Startup is stricter: the process exits if `eth_chainId` fails or disagrees
  with `NVNM_CHAIN_ID`. A pod that is already running keeps serving HTTP 200
  when a later probe fails.
- **The alert that matters is RPC reachability**:
  `.chain.rpc_ok == false` (RPC unreachable) or
  `.chain.chain_id_ok == false` (RPC chain id is not `NVNM_CHAIN_ID`).
- `.registries["us-scotus"].name_matches_manifest == true` is a live
  integrity check of the pinned registry manifest; false means the chain and
  the app's trust anchor disagree and is alert-worthy.
- Liveness/readiness probes: `GET /api/status` expecting HTTP 200 (or `GET /`,
  which is static and makes no RPC call). Do not key readiness on the
  `rpc_ok` body field: when the RPC is down, user-facing check endpoints
  already fail loudly with 502 rather than answering wrong, and restarting or
  unrouting pods cannot fix an upstream RPC.

## Ingress / reverse proxy requirements

TLS at the domain root; the app must be mounted at `/`, never under a path
prefix.

- Upload body limit **≥ 30 MB** (the app enforces its own 30 MB cap and
  answers 413 beyond it).
- Read timeout **≥ 60 s** (drafting checks make live chain reads; large
  briefs take tens of seconds).
- Pass the app's `Cache-Control: no-store` through unchanged — no proxy
  cache, no CDN.
- Keep query strings out of any retained access logs (receipt lookups carry
  a document SHA-256 in the query string; the app's own access log already
  strips them). Log the path only, or disable access logging for this host.
- No CORS configuration; the app is same-origin only and sends a strict CSP.
- If a WAF or content-filtering proxy sits in front, exempt the two
  raw-bytes upload endpoints — `POST /api/check` and
  `POST /api/receipt/prepare` — from body-inspection rules: compressed
  PDF/DOCX bytes can false-positive as attack signatures and get blocked
  before the request ever reaches the app. Body inspection buys nothing
  here (the app treats uploads as opaque bytes — never stored, reflected,
  or executed — and enforces its own 30 MB cap); keep header, URI, and
  rate-based rules enforced.
- Every hop in front (load balancer, CDN-less proxy, ingress) needs its
  idle/read timeout at or above the 60 s requirement — the shortest
  timeout in the chain wins.
- TLS certificates must cover EVERY public hostname that reaches the app
  (apex, www, any internal alias). A registrar "domain forward" is not a
  substitute for real DNS + certificate coverage: such forwards typically
  pass only GET on the root path, silently breaking deep links and API
  POSTs.

After any change to the front chain (WAF rules, certificates, timeouts),
smoke it end to end from outside: POST a real PDF to `/api/check` on the
public hostname and confirm the app's JSON verdict comes back — not a
proxy's own error page.

ingress-nginx annotations that satisfy the above:

```yaml
nginx.ingress.kubernetes.io/proxy-body-size: "32m"
nginx.ingress.kubernetes.io/proxy-read-timeout: "75"
nginx.ingress.kubernetes.io/proxy-send-timeout: "75"
```

## Kubernetes notes

- One Deployment, 1–2 replicas (stateless, safe to scale horizontally).
  No PVC, no ConfigMap, no Secret.
- Starting resources: requests `100m` / `256Mi`, limits `1` / `1Gi`
  (parsing a 30 MB PDF is the peak; tune from observed usage).
- DNS: `nvnmcite.com` is in Inveniam's GoDaddy account (transferred
  2026-08-04); point apex and www at the ingress directly (see the
  certificate-coverage note above).
