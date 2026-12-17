# HighErrorRate

**Fires when** more than 5% of a service's requests return 5xx for 2 minutes.

**Automatic response:** the remediator aborts the service's Argo Rollout if one is
in progress, which sends traffic back to the stable version. The decision and its
RCA summary are in the remediator audit log.

**If you are paged:**
1. `kubectl argo rollouts get rollout <svc> -n <ns>`: is a canary in progress or aborted?
2. Ask the MCP server: `root_cause(HighErrorRate, <ns>, <svc>)`, or read the
   remediator audit log for the classification and evidence.
3. If the category is `dependency_failure` or `tls_certificate`, the fix is
   outside this service; page the owner of the dependency.
4. Once fixed, re-run the rollout: `kubectl argo rollouts retry rollout <svc> -n <ns>`.
