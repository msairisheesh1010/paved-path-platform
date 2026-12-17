.PHONY: help up down test lint validate eval demo-rollback mcp

help:            ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-15s %s\n", $$1, $$2}'

up:              ## local platform on kind: Argo CD + GitOps bootstrap
	bash scripts/local-up.sh

down:            ## delete the local cluster
	kind delete cluster --name paved-path

test:            ## unit tests for the platform tooling
	cd tools && pytest -q

lint:            ## ruff + tofu fmt + helm lint
	ruff check tools && ruff format --check tools
	tofu fmt -check -recursive infra
	helm lint charts/service --strict -f services/demo-api/values.yaml

validate:        ## service definitions + rendered manifests
	pave check
	helm template demo-api charts/service -n demo-api -f services/demo-api/values.yaml > /dev/null

eval:            ## score the RCA classifier
	pave eval-rca

demo-rollback:   ## ship a bad version and watch the canary roll back
	bash scripts/demo-rollback.sh

mcp:             ## run the MCP server against the current kube context
	cd tools && python -m platform_tools.mcp_server
