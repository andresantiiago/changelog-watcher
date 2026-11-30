REGISTRY ?= ghcr.io/andresantiiago
TAG ?= local
# Empty: the Docker host's own platform (arm64 for kind on Apple Silicon). E.g. PLATFORM=linux/amd64
PLATFORM ?=
KIND_CLUSTER ?= lab

BACKEND := $(REGISTRY)/changelog-watcher:$(TAG)
FRONTEND := $(REGISTRY)/changelog-watcher-frontend:$(TAG)
BUILD := docker build $(if $(PLATFORM),--platform $(PLATFORM))

.PHONY: build build-backend build-frontend push kind-load

build: build-backend build-frontend

build-backend:
	$(BUILD) -t $(BACKEND) .

build-frontend:
	$(BUILD) -t $(FRONTEND) frontend

push:  # the local tag is for kind; releases come from .github/workflows/release.yaml
	@test "$(TAG)" != "local" || { echo "refusing to push TAG=local: set TAG=..."; exit 1; }
	docker push $(BACKEND)
	docker push $(FRONTEND)

kind-load:
	kind load docker-image $(BACKEND) $(FRONTEND) --name $(KIND_CLUSTER)
