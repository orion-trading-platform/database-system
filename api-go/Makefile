# Load environment variables from .env file
ifneq (,$(wildcard ./.env))
    include .env
    export
endif

# Construction of derived variables
IMAGE_TAG=$(ARTIFACT_REGISTRY_LOCATION)-docker.pkg.dev/$(PROJECT_ID)/cloud-run-source-deploy/$(SERVICE_NAME):latest

.PHONY: all auth build push deploy cloudbuild bootstrap bootstrap-bigtable-access bigtable-instance-up bigtable-instance-down logs

# Tables the api-go service opens (see database/bigtable.go constants).
BIGTABLE_TABLES := Accounts Holdings Ledger MarketData Orders Snapshots Tickers Users Watchlists
BIGTABLE_ZONE   := us-central1-a
BIGTABLE_STORAGE_TYPE := HDD

all: build push deploy

# Authenticate Docker with the Registry
auth:
	gcloud auth configure-docker $(ARTIFACT_REGISTRY_LOCATION)-docker.pkg.dev --quiet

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
		--allow-unauthenticated \
		--set-env-vars USE_LOCAL_DB=false,BIGTABLE_PROJECT_ID=$(BIGTABLE_PROJECT_ID),BIGTABLE_INSTANCE_ID=$(BIGTABLE_INSTANCE_ID),FROM_EMAIL=$(FROM_EMAIL),RESET_PASSWORD_URL=$(RESET_PASSWORD_URL) \
		--set-secrets ACCESS_SECRET_KEY=access-secret-key:latest,REFRESH_SECRET_KEY=refresh-secret-key:latest,RESEND_API_KEY=resend-api-key:latest,RECAPTCHA_SECRET_KEY=recaptcha-secret-key:latest \
		--max-instances 1 \
		--memory 256Mi \
		--cpu 1 \
		--quiet

# One-shot: build + push + deploy via Cloud Build (no local Docker needed)
cloudbuild:
	gcloud builds submit --project $(PROJECT_ID) --config=cloudbuild.yaml \
		--substitutions=_SERVICE_NAME=$(SERVICE_NAME),_REGION=$(REGION),_ARTIFACT_LOCATION=$(ARTIFACT_REGISTRY_LOCATION),_BIGTABLE_PROJECT_ID=$(BIGTABLE_PROJECT_ID),_BIGTABLE_INSTANCE_ID=$(BIGTABLE_INSTANCE_ID),_SERVICE_ACCOUNT=$(SERVICE_ACCOUNT),_FROM_EMAIL=$(FROM_EMAIL),_RESET_PASSWORD_URL=$(RESET_PASSWORD_URL)

# First-time GCP setup: enable APIs, create registry, service account, secrets.
# Idempotent — safe to re-run. Reads secret values from .env.
bootstrap:
	@echo "==> Enabling APIs (non-fatal; requires serviceusage.serviceUsageAdmin)"
	-@gcloud services enable --project $(PROJECT_ID) \
		run.googleapis.com \
		cloudbuild.googleapis.com \
		artifactregistry.googleapis.com \
		bigtable.googleapis.com \
		secretmanager.googleapis.com 2>/dev/null || echo "  (skipped — assuming APIs already enabled project-wide)"
	@echo "==> Creating Artifact Registry repo (if missing)"
	gcloud artifacts repositories describe cloud-run-source-deploy --project $(PROJECT_ID) --location=$(ARTIFACT_REGISTRY_LOCATION) >/dev/null 2>&1 || \
		gcloud artifacts repositories create cloud-run-source-deploy --project $(PROJECT_ID) --repository-format=docker --location=$(ARTIFACT_REGISTRY_LOCATION)
	@echo "==> Creating service account (if missing)"
	gcloud iam service-accounts describe $(SERVICE_ACCOUNT) --project $(PROJECT_ID) >/dev/null 2>&1 || \
		gcloud iam service-accounts create $(word 1,$(subst @, ,$(SERVICE_ACCOUNT))) --project $(PROJECT_ID) --display-name="Trading API Cloud Run"
	@echo "==> Granting roles to service account"
	@if [ "$(BIGTABLE_PROJECT_ID)" = "$(PROJECT_ID)" ]; then \
		gcloud projects add-iam-policy-binding $(PROJECT_ID) --member=serviceAccount:$(SERVICE_ACCOUNT) --role=roles/bigtable.user --condition=None --quiet >/dev/null; \
	else \
		echo "  (Bigtable is in $(BIGTABLE_PROJECT_ID); run 'make bootstrap-bigtable-access' to grant cross-project access)"; \
	fi
	gcloud projects add-iam-policy-binding $(PROJECT_ID) --member=serviceAccount:$(SERVICE_ACCOUNT) --role=roles/secretmanager.secretAccessor --condition=None --quiet >/dev/null
	@echo "==> Creating secrets from .env values"
	@$(MAKE) _secret NAME=access-secret-key VALUE='$(ACCESS_SECRET_KEY)'
	@$(MAKE) _secret NAME=refresh-secret-key VALUE='$(REFRESH_SECRET_KEY)'
	@$(MAKE) _secret NAME=resend-api-key VALUE='$(RESEND_API_KEY)'
	@$(MAKE) _secret NAME=recaptcha-secret-key VALUE='$(RECAPTCHA_SECRET_KEY)'
	@echo "==> Bootstrap complete"

# Grant the Cloud Run SA access to a Bigtable instance in a different project.
# Run once, with credentials that have IAM admin on $(BIGTABLE_PROJECT_ID).
bootstrap-bigtable-access:
	@if [ "$(BIGTABLE_PROJECT_ID)" = "$(PROJECT_ID)" ]; then \
		echo "BIGTABLE_PROJECT_ID == PROJECT_ID; nothing to do (bootstrap already handled it)."; \
	else \
		echo "==> Granting $(SERVICE_ACCOUNT) roles/bigtable.user on $(BIGTABLE_PROJECT_ID)"; \
		gcloud projects add-iam-policy-binding $(BIGTABLE_PROJECT_ID) --member=serviceAccount:$(SERVICE_ACCOUNT) --role=roles/bigtable.user --condition=None --quiet >/dev/null; \
	fi

# Create a Bigtable instance in $(BIGTABLE_PROJECT_ID) and all tables with the `cf_data` column family.
# Idempotent — safe to re-run; skips what already exists.
bigtable-instance-up:
	@echo "==> Creating Bigtable instance $(BIGTABLE_INSTANCE_ID) in $(BIGTABLE_PROJECT_ID) (if missing)"
	@gcloud bigtable instances describe $(BIGTABLE_INSTANCE_ID) --project=$(BIGTABLE_PROJECT_ID) >/dev/null 2>&1 || \
		gcloud bigtable instances create $(BIGTABLE_INSTANCE_ID) \
			--project=$(BIGTABLE_PROJECT_ID) \
			--display-name="Orion Trading" \
			--cluster=$(BIGTABLE_INSTANCE_ID)-c1 \
			--cluster-zone=$(BIGTABLE_ZONE) \
			--cluster-num-nodes=1 \
			--cluster-storage-type=$(BIGTABLE_STORAGE_TYPE)
	@echo "==> Creating tables with column family cf_data (if missing)"
	@for t in $(BIGTABLE_TABLES); do \
		gcloud bigtable instances tables describe $$t --instance=$(BIGTABLE_INSTANCE_ID) --project=$(BIGTABLE_PROJECT_ID) >/dev/null 2>&1 || \
			gcloud bigtable instances tables create $$t --instance=$(BIGTABLE_INSTANCE_ID) --project=$(BIGTABLE_PROJECT_ID) --column-families=cf_data; \
	done
	@echo "==> Bigtable ready"

# Tear down the Bigtable instance (and all its tables/data) to stop node charges.
# Use between dev sessions. Re-run `make bigtable-instance-up` to recreate (empty).
bigtable-instance-down:
	@echo "==> Deleting Bigtable instance $(BIGTABLE_INSTANCE_ID) from $(BIGTABLE_PROJECT_ID)"
	gcloud bigtable instances delete $(BIGTABLE_INSTANCE_ID) --project=$(BIGTABLE_PROJECT_ID) --quiet

# Internal: create secret if missing, otherwise add a new version.
.PHONY: _secret
_secret:
	@gcloud secrets describe $(NAME) --project $(PROJECT_ID) >/dev/null 2>&1 || \
		gcloud secrets create $(NAME) --project $(PROJECT_ID) --replication-policy=user-managed --locations=us-central1
	@printf '%s' "$(VALUE)" | gcloud secrets versions add $(NAME) --project $(PROJECT_ID) --data-file=- >/dev/null
	@echo "  secret $(NAME): version added"

# Helper for viewing logs
logs:
	gcloud run services logs read $(SERVICE_NAME) --project=$(PROJECT_ID) --region=$(REGION) --limit=20

# App Engine deploy (alternative to Cloud Run — public by default, not blocked by DRS org policy).
# Reads config from app.yaml (gitignored). Copy app.yaml.example → app.yaml and fill in secrets.
appengine-deploy:
	gcloud app deploy app.yaml --project=$(PROJECT_ID) --quiet

appengine-logs:
	gcloud app logs tail -s $(SERVICE_NAME) --project=$(PROJECT_ID)

appengine-browse:
	gcloud app browse -s $(SERVICE_NAME) --project=$(PROJECT_ID)
