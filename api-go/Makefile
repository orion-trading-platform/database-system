# Load environment variables from .env file
ifneq (,$(wildcard ./.env))
    include .env
    export
endif

# Construction of derived variables
IMAGE_TAG=$(ARTIFACT_REGISTRY_LOCATION)-docker.pkg.dev/$(PROJECT_ID)/cloud-run-source-deploy/$(SERVICE_NAME):latest

.PHONY: all auth build push deploy clean logs

all: build push deploy

# Authenticate Docker with the Registry
auth:
	gcloud auth configure-docker us-central1-docker.pkg.dev --quiet

# Build the image for the correct platform (linux/amd64 for Cloud Run)
build:
	docker build --platform linux/amd64 -t $(IMAGE_TAG) .

# Push the image to Artifact Registry
push:
	docker push $(IMAGE_TAG)

# Deploy to Cloud Run
deploy:
	gcloud run deploy $(SERVICE_NAME) \
		--image $(IMAGE_TAG) \
		--project $(PROJECT_ID) \
		--region $(REGION) \
		--service-account $(SERVICE_ACCOUNT) \
		--set-env-vars BIGTABLE_PROJECT_ID=$(PROJECT_ID),BIGTABLE_INSTANCE_ID=$(BIGTABLE_INSTANCE_ID) \
		--max-instances 1 \
		--memory 256Mi \
		--cpu 1 \
		--quiet

# Helper for viewing logs
logs:
	gcloud logs read "resource.type=cloud_run_revision AND resource.labels.service_name=$(SERVICE_NAME)" --project=$(PROJECT_ID) --limit=20
