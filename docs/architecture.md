# Architecture

```mermaid
flowchart LR
  dev[Developer] -- "pave new-service / PR" --> git[(GitHub repo)]
  ci[GitHub Actions] -- "lint, schema, tofu validate, tests, kind e2e" --> git
  subgraph cloud[AWS EKS or GCP GKE, provisioned by OpenTofu]
    argo[Argo CD] -- sync --> platform[cert-manager, Argo Rollouts, Prometheus, remediator]
    argo -- "ApplicationSet: one app per services/*" --> svc[Service Rollout]
    svc -- metrics --> prom[Prometheus]
    prom -- "canary analysis" --> rollouts[Argo Rollouts]
    rollouts -- "abort on high error rate" --> svc
    prom -- alerts --> am[Alertmanager] -- webhook --> rem[Remediator]
    rem -- "guarded actions + audit log" --> svc
  end
  git --> argo
  agent[AI assistant] -- MCP --> mcp[Platform MCP server] -- "read-only + dry-run" --> cloud
```

## Request path of a change

1. A team edits `services/<name>/values.yaml` (or creates it with `pave new-service`).
2. CI validates the values against the chart's JSON schema, renders the chart and
   checks every object against Kubernetes and CRD schemas.
3. After merge, the ApplicationSet syncs the service. Argo Rollouts shifts
   20% → 50% → 100% of replicas, pausing at each step.
4. The background AnalysisRun queries Prometheus every 30s. An error rate above
   `rollout.maxErrorRate` fails the analysis and aborts the rollout: the stable
   version keeps serving and nobody had to be paged to roll back.

## Failure handling layers

| Layer | Handles | Mechanism |
|---|---|---|
| Kubernetes | crashed containers, failed probes | restarts, readiness gating, PDB |
| Argo Rollouts | bad releases | canary analysis → automatic abort |
| Remediator | known alert patterns | runbook actions behind allowlist, dry run, cooldown, hourly budget |
| On-call | everything else | escalation with an RCA summary attached |

## Security defaults in the golden path

- Non-root, read-only root filesystem, all capabilities dropped, seccomp `RuntimeDefault`
- Workload certificates from an internal CA (cert-manager), renewed before expiry, for mTLS
- Ingress NetworkPolicy: only the owning team's pods and Prometheus
- ServiceAccount tokens are not mounted unless a service asks for them
- Remediator RBAC limited to the exact verbs its actions use
- Kubernetes API endpoints restricted to allowlisted CIDRs (validated in OpenTofu)
