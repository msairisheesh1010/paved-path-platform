# paved-path-platform

A small **Internal Developer Platform**: the "paved path" a product team uses
to ship a service safely to Kubernetes on **AWS or GCP**. It covers four things:

- **Infrastructure as Code:** OpenTofu modules for AWS (VPC + EKS) and GCP (VPC + GKE).
- **GitOps delivery:** Argo CD reconciles the platform and every service from this repo.
- **Progressive rollouts:** Argo Rollouts runs canaries, checks Prometheus error-rate
  analysis at each step, and **rolls back automatically**.
- **Reliability automation:** Alertmanager alerts go to a guarded **self-healing
  remediator**. An **MCP server** gives AI assistants read-only access to investigate
  incidents, backed by an **evaluated** root-cause classifier.

```
services/orders/values.yaml ──PR──► CI (schema, render, kubeconform, tofu validate, kind e2e)
        │ merge
        ▼
Argo CD ApplicationSet ──► golden-path Helm chart ──► Rollout 20% → 50% → 100%
                                                        │  Prometheus error-rate analysis
                                                        └─► abort + rollback on failure
Alertmanager ──webhook──► remediator (allowlist · dry run · cooldown · hourly budget · audit log)
AI assistant ──MCP──► platform MCP server (read-only tools + dry-run remediation proposals)
```

See [docs/architecture.md](docs/architecture.md) for the full diagram and the failure-handling layers.

## What a team gets

```
pave new-service orders --team storefront --image ghcr.io/acme/orders:1.4.2
```

That one command writes a service definition, and merging it deploys a service with:

- **Canary rollouts** with automatic rollback on a high error rate
- **mTLS certificates** from the platform CA (cert-manager), rotated automatically
- **Default-deny ingress** NetworkPolicy, a non-root read-only container, and no service-account token
- **HPA**, a **PodDisruptionBudget**, readiness/liveness probes and Prometheus scraping
- Values checked against a **JSON schema**: typos, unpinned `latest` images and out-of-range settings fail in CI

## Repository layout

| Path | What it is |
|---|---|
| `infra/modules/` | OpenTofu modules: `network-aws`, `cluster-aws` (EKS, IRSA), `network-gcp`, `cluster-gcp` (GKE, Workload Identity, Dataplane V2), `platform-bootstrap` (Argo CD + root app) |
| `infra/envs/` | `aws-dev` and `gcp-dev` environments with remote, locked state |
| `gitops/` | Argo CD app-of-apps: platform components, internal CA, alert rules, remediator, and the services ApplicationSet |
| `charts/service/` | Golden-path Helm chart: Rollout, AnalysisTemplate, Certificate, NetworkPolicy, HPA, PDB, ServiceMonitor |
| `services/` | One folder per service, each with a `values.yaml` (the demo is `demo-api`) |
| `tools/platform_tools/` | `pave` CLI, remediator, RCA engine, evals and MCP server (Python) |
| `evals/rca_cases.yaml` | 20 labelled incidents used to score the RCA classifier |
| `docs/runbooks/` | What the automation does for each alert, and what on-call does next |

## Run it

**Unit tests and checks** (no cluster needed):

```
pip install -e "./tools[dev,server]"
make test        # 25 tests: remediator guards, RCA, MCP tools, scaffolding
make eval        # RCA classifier score on the labelled incidents
pave check       # validate every service definition
```

**Local platform on kind** (needs Docker, kind, kubectl, helm):

```
make up              # kind cluster -> Argo CD -> GitOps syncs everything else
make demo-rollback   # ship a version that fails 60% of requests and watch it roll back
make mcp             # MCP server against your current kube context
```

**Cloud** (creates billable resources):

```
cd infra/envs/aws-dev && tofu init && tofu apply -var 'api_allowed_cidrs=["<your-ip>/32"]'
cd infra/envs/gcp-dev && tofu init && tofu apply -var project_id=<project> -var 'api_allowed_cidrs=["<your-ip>/32"]'
```

## The remediator: automation that knows when to stop

Each alert maps to a runbook action (`gitops/platform-config/remediator-policy.yaml`).
Before acting, the remediator checks, in order:

1. **Allowlist:** only namespaces that opted in to automation
2. **Dry run:** the policy ships with `dryRun: true`; decisions are logged until you trust them
3. **Cooldown:** the same action on the same workload at most once per window
4. **Hourly budget:** past the cap it **escalates to on-call** instead of continuing
5. **Bounds:** for example, `scale_up` never exceeds `max_replicas`, and `abort_rollout` only applies to Rollouts

Every decision is written to a JSON-lines audit log with an RCA category and the
evidence it was based on. The service account can patch only the resources and
verbs its actions need.

## AI-assisted operations

- **MCP server** (`tools/platform_tools/mcp_server.py`) with five tools:
  `workload_status`, `recent_events`, `pod_logs`, `root_cause` and
  `propose_remediation`. The last one always runs the policy in dry-run mode, so an
  agent can investigate and suggest a fix but can never change the cluster.
- **RCA classifier** (`tools/platform_tools/rca.py`): there are two
  implementations behind one interface. The rule-based classifier is the default
  and the baseline. The LLM classifier works with any OpenAI-compatible endpoint
  (`LLM_BASE_URL`) and is limited to a closed set of categories.
- **Evaluations** (`pave eval-rca`): scores either classifier on 20 labelled
  incidents. Some are deliberately noisy, for example a log that mentions an old
  OOM next to a new bug. CI fails if accuracy drops below 85%.

```
$ pave eval-rca
classifier: RuleClassifier
accuracy: 18/20 = 90%
misses:
  noisy-oom-not-root: expected bad_deploy, got out_of_memory
  latency-from-db: expected dependency_failure, got capacity
```

The two misses are kept on purpose. They are the cases where keyword rules break
down, and where an LLM classifier should be compared against this baseline
(`pave eval-rca --llm`).

## CI

`.github/workflows/ci.yml` runs on every push:

| Job | Checks |
|---|---|
| python | ruff, 25 unit tests, `pave check`, RCA eval gate (≥ 85%) |
| manifests | `helm lint --strict` against every service; render and validate all objects, including CRDs (Rollout, Certificate, ServiceMonitor, Application), with kubeconform |
| iac | `tofu fmt` and `tofu validate` for both environments |
| kind-smoke | real cluster: installs Argo Rollouts and cert-manager, deploys demo-api with the chart, waits for a Healthy rollout, calls it, checks the issued mTLS certificate, and runs the remediator in-cluster against a test alert |

## Limitations

- The cloud environments are validated in CI but not applied by it, because that would create billable resources.
- Canary weights are replica-based. Precise traffic splitting would add a mesh or
  Gateway API traffic router to the Rollout.
- The LLM classifier has not been scored in CI, since that needs an API key. Run
  `pave eval-rca --llm` locally to compare it with the baseline.
