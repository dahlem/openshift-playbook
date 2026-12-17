# ServeGuard demo on ROSA

This page takes you from an empty AWS account to the ServeGuard OpenShift AI demo
on ROSA HCP, with one playbook run. The demo shows a proof-carrying LoRA adapter
being admitted by a receiver Job, gated by a Kubernetes `ValidatingAdmissionPolicy`,
and served by vLLM under KServe standard (RawDeployment) mode. Four tampering
attempts are refused.

The demo is defined in the serveguard repository
(`integrations/openshift-ai`; chapter `docs/playbook/serveguard/openshift-ai.md`
there). It ships as the Ansible collection `serveguard.openshift_ai`
(`integrations/openshift-ai/ansible/`). This repository provides the platform
under it and runs the collection's roles:

| Layer | Owner | What |
|-------|-------|------|
| ROSA HCP cluster, serving machine pool | this repo (`rosa_cluster`, `gpu_machinepool`) | 2x `m5.2xlarge` workers + 1 serving node |
| Operators | this repo (`operators`) | cert-manager, RHOAI (`rhods-operator`), and NFD + NVIDIA GPU for `gpu.yml` |
| DataScienceCluster | this repo (`ai_platform`, `ai_platform_mode: standard`) | DSC v2, `kserve` Managed (NIM Removed), every other component Removed |
| Registry, StorageClass, cluster capacity checks | this repo (`serveguard_checks`) | read-only; the workload's requests come from the collection's role defaults |
| Workload | `serveguard.openshift_ai`, in its `playbooks/demo.yml` order: `preflight` -> `trust_anchor` -> `tool_image` -> `serving_consumer` (prepare) -> `public_verifier` (approve) -> `publisher` -> `public_verifier` (admit) -> `serving_consumer` (serve) -> `stories`; `teardown` | trust anchor, receiver build into the internal registry, publisher, public verifier (admission), serving consumer, stories, each with its own pre/postconditions |
| Admission policy | `serveguard.openshift_ai` | `ValidatingAdmissionPolicy serveguard-admitted-adapters-<namespace>` |

The playbooks never run the integration's environment setup (`make env-up`). Do not
run `env-up` on a cluster this playbook installed: it would add a second `OperatorGroup` in
`redhat-ods-operator` and `cert-manager-operator`, and OLM refuses a namespace with
two `OperatorGroup`s.

> **Status: validated offline only.** All playbooks pass `ansible-playbook
> --syntax-check`. `tests/serveguard/run.sh` runs the check decisions on fixture
> JSON, the preflight sequence over whole-account fixtures, the Mistral identity
> check, and the interface with the **real** `serveguard.openshift_ai` collection
> from `../serveguard`: variables, entry points, order and pool sizing. It also
> runs the workload's failure paths against a minimal stub. Nothing here has run
> against a cluster or an AWS account yet, so the output shown below is the
> *expected* form. See
> [What to confirm on the first run](#what-to-confirm-on-the-first-run).

## Scenarios

| Scenario | Serving | Serving pool | Operators |
|----------|---------|--------------|-----------|
| `scenarios/serveguard/cpu.yml` | `registry.redhat.io/rhaii/vllm-cpu-rhel9:3.5.0` (x86_64 CPU, custom runtime) | 1x `m6i.2xlarge` (8 vCPU, 32 GiB) | cert-manager, RHOAI |
| `scenarios/serveguard/gpu.yml` | `registry.redhat.io/rhaii/vllm-cuda-rhel9:3.5.0`, 1x `nvidia.com/gpu` | 1x `g6.2xlarge` (1x L4, 8 vCPU, 32 GiB) | cert-manager, NFD, NVIDIA GPU, RHOAI |

The model, its revision and every workload resource request are the collection's
role defaults. This repository pins only the platform side (`versions.yml`,
`serveguard:`): RHOAI channel, the vLLM images per scenario and the pool types.

Sizing. The predictor requests and limits `serveguard_predictor_cpu` /
`serveguard_predictor_memory`, which default to 4 vCPU and 8 GiB in the
collection. The quota and capacity checks read these values from the collection;
nothing in this repository restates them. Override both in a scenario or with `-e`:
the checks and the collection then use the override. A 4 vCPU node cannot hold that next to
the node's own daemons. So the serving pool is 8 vCPU. For GPU that means
`g6.2xlarge`, not `g6.xlarge`. The two default `m5.2xlarge` workers carry the
operators, KServe, the receiver build and the Jobs. That matches the RHOAI 3.5
multi-node minimum of 2 workers with 8 vCPU and 32 GiB each.

The serving pool is untainted, because the rendered predictor has no
`nvidia.com/gpu` toleration. Other pods can therefore land on the GPU node too.

## Cost and time

These are estimates from us-east-1 on-demand list prices (October 2026). ROSA HCP
costs $0.25/h per cluster plus $0.171/h per 4 worker vCPU. EC2 prices are AWS list
prices. Check both against the AWS pricing pages for your region.

| Item | CPU scenario | GPU scenario |
|------|-------------:|-------------:|
| ROSA HCP cluster fee | $0.25 | $0.25 |
| 2x `m5.2xlarge` workers: EC2 ($0.384 each) + ROSA fee ($0.342 each) | $1.45 | $1.45 |
| Serving node: EC2 | `m6i.2xlarge` $0.38 | `g6.2xlarge` $0.98 |
| Serving node: ROSA fee (8 vCPU) | $0.34 | $0.34 |
| **Total, per hour** | **about $2.45** | **about $3.00** |

On top of that come EBS root volumes (about $0.03/h per node), the NAT gateway
and load balancers of the VPC (about $0.05 to $0.10/h), and data transfer. Budget
**about $2.60/h (CPU)** or **$3.20/h (GPU)** while the cluster exists. A full run
plus a teardown costs roughly $3 to $5.

Wall-clock time from an empty account, expected:

| Step | Time |
|------|------|
| One-time account setup (roles, VPC, OIDC) | 10 min |
| ROSA HCP cluster ready | 15 to 30 min |
| Serving pool node Ready | 5 to 10 min |
| cert-manager + RHOAI + DSC Ready | 10 to 15 min |
| GPU stack (NFD, driver build) - `gpu.yml` only | 10 to 20 min |
| workload: trust anchor, tool image build, publisher, public verifier, serving consumer (vLLM image pull) | 20 to 30 min |
| workload: stories | 10 to 15 min |
| **Total** | **about 75 to 110 min** |

## Prerequisites

Workstation:

| Tool | Version | Why |
|------|---------|-----|
| Python | 3.10+ | Ansible |
| `ansible-core` | 2.15+ (checked with 2.20) | playbooks |
| Python packages `kubernetes`, `jmespath` | current | `kubernetes.core` modules and `json_query` |
| `aws` CLI | v2 | account setup, preconditions |
| `rosa` CLI | `>=1.2.60` (`versions.yml`) | cluster and machine pools |
| `ocm` CLI | current | OCM login and access grants |
| `oc` | 4.19+ | the demo targets OpenShift 4.19+ (`versions.yml` requires 4.17+ for the other scenarios) |
| `serveguard.openshift_ai` collection | from `requirements.yml` (git) or `requirements-dev.yml` (sibling checkout) | the workload; its `preflight` role checks its own tools |
| `uv` | current | runs the collection's CLI from the checkout (`serveguard_cli`) |

No container engine is needed: the tool image is built in the cluster.

Accounts and credentials:

- An AWS account with ROSA enabled and linked to your Red Hat account (AWS
  console, *Red Hat OpenShift Service on AWS*, *Get started*).
- An [OCM API token](https://console.redhat.com/openshift/token).
- EC2 quota, region `us-east-1` by default:
  - *Running On-Demand Standard (A, C, D, H, I, M, R, T, Z) instances*: at least
    24 vCPU (2 workers + the CPU serving node). For `gpu.yml`, 16.
  - `gpu.yml` only: *Running On-Demand G and VT instances*: at least 8 vCPU. New
    accounts often start at 0. The `gpu_machinepool` preconditions check this and
    print the quota request command.
- For local development, the serveguard repository checked out **next to** this
  one (`../serveguard`). It is installed from there with `requirements-dev.yml`.
- The operator-approved KZG SRS file and its SHA-256
  ([Approved SRS](#approved-srs)). It is never downloaded.

The vLLM images come from `registry.redhat.io`. The ROSA cluster's global pull
secret already covers it, so the vault needs only the OCM token.

## Reproducible sequence

### 1. Workstation

```bash
git clone <openshift-playbook-url> openshift-playbook
cd openshift-playbook
python3 -m pip install 'ansible-core>=2.15' kubernetes jmespath
ansible-galaxy collection install -r requirements.yml       # includes serveguard.openshift_ai from git
```

`requirements.yml` installs `serveguard.openshift_ai` from
`https://github.com/dahlem/serveguard.git#/integrations/openshift-ai/ansible`
(branch `main`).

> **Note:** serveguard `main` carries collection 0.4.0; this repository requires
> `versions.yml` `collection_min` (0.5.0), which is on the serveguard branch
> `serveguard/open-items` until it is merged. Until then the preflight reports
> `< required 0.5.0` for the git source. Use a checkout of that branch:

To work against a local checkout instead:

```bash
git clone https://github.com/dahlem/serveguard.git ../serveguard   # sibling of openshift-playbook
ansible-galaxy collection install -r requirements-dev.yml --force   # type: dir; re-run after changing it
```

Both install into `./collections` (`ansible.cfg`). The preflight's `workload` rows
show which version is in use and from where.

### 2. Vault

```bash
ansible-vault create inventory/group_vars/all/vault.yml
```

```yaml
---
vault_ocm_token: <your-ocm-token>
```

Optionally, store the vault password in `.vault_pass` (gitignored, `chmod 600`).
Then you can drop `--ask-vault-pass` from the commands below.

### 3. One-time AWS account setup

These commands create AWS resources. Run each one once per account.

```bash
aws configure                          # or: rh-aws-saml-login / aws sso login
rosa login --token=<your-ocm-token>
rosa verify quota --region us-east-1
aws iam create-service-linked-role --aws-service-name elasticloadbalancing.amazonaws.com \
  || true                              # already exists in most accounts
rosa create account-roles --mode auto --hosted-cp --yes
rosa create network                    # VPC with public + private subnets (CloudFormation); see rosa create network --help
```

`rosa create network` exists only in recent `rosa` releases. Check
`rosa create network --help`. You can use any VPC that has
one public and one private subnet in the same AZ instead. The OIDC config is
created by the bootstrap step if none exists.

### 4. Bootstrap `site.yml`

```bash
ansible-playbook playbooks/bootstrap.yml --ask-vault-pass -e rosa_cluster_name=serveguard
```

This finds the OIDC config, the HCP account roles and a subnet pair, then writes
`inventory/group_vars/all/site.yml`. It prompts when there is more than one
candidate.

### 5. Preflight (read-only)

```bash
ansible-playbook playbooks/serveguard-demo-preflight.yml -e @scenarios/serveguard/cpu.yml --ask-vault-pass
```

This runs every platform precondition below against the account and, if it
exists, the cluster. It then runs the collection's own read-only
`serveguard.openshift_ai.preflight` role, once the cluster is reachable. It prints
one table and changes nothing: no cluster, pool, admin user,
operator or namespace is created. Cluster-side rows show `N/A` until the cluster
exists and `oc` is logged in to it. The playbook exits non-zero if any row is
`FAIL` or `CONFLICT`. Fix those rows, re-run until it says `Ready to deploy`, then
deploy. See [Safety](#safety-preconditions-postconditions-and-skips) for what
each status means.

### 6. Deploy

```bash
# CPU (default)
ansible-playbook playbooks/serveguard-demo.yml -e @scenarios/serveguard/cpu.yml --ask-vault-pass

# or GPU (1x L4)
ansible-playbook playbooks/serveguard-demo.yml -e @scenarios/serveguard/gpu.yml --ask-vault-pass
```

Platform steps run as *pre → step → post* (`playbooks/includes/serveguard-demo-steps.yml`):

1. `login`, then the read-only checks: local tools, the workload requests
   (`serveguard.openshift_ai` role defaults), the AWS account, cluster, serving
   pool, and quotas/instance types.
2. `rosa_cluster` creates the HCP cluster (OpenShift `versions.cluster.openshift_version`),
   only if it is absent or still installing. `login` then logs `oc` in.
3. `cluster_access`: OCM role grants (`profiles/`).
4. `gpu_machinepool` runs with the serving pool's variables: `sg-cpu`
   (`m6i.2xlarge`) or `sg-gpu` (`g6.2xlarge`), 1 node, no taint. It runs only if
   the pool is absent or has no Ready node yet.
5. `operators` runs only for the operators that are not yet `Succeeded` on the
   requested channel: `[cert_manager, rhoai]`, plus `nfd` and `gpu` for `gpu.yml`.
6. `gpu_stack` (`gpu.yml` only): NFD instance and ClusterPolicy, unless
   `nvidia.com/gpu` is already allocatable.
7. `ai_platform` with `ai_platform_mode: standard`. It waits for the cert-manager
   webhook and the RHOAI CSV, then for the operator's `default-dsci`, and creates
   one only if the operator has not. It applies the DSC v2 unless it is already
   `Ready` with the required component states.
8. The registry, StorageClass and capacity checks for the workload.
9. The workload (`playbooks/includes/serveguard-demo-workload.yml`): the
   collection's roles in the order of its own `playbooks/demo.yml`. Each role's
   precondition, postcondition, skip and conflict rule are in the collection's README,
   *Roles* (installed at `collections/ansible_collections/serveguard/openshift_ai/README.md`);
   this list gives only the order:
   1. `preflight`
   2. `trust_anchor`
   3. `tool_image`
   4. `serving_consumer` `tasks_from: prepare`. With `gpu.yml` this ends with the kernel
      qualification Job (`serveguard-qualify-kernels`): vLLM's own LoRA kernels, in the
      pinned CUDA image on the pool's GPU, are checked against the bounds core certifies for
      the bf16 path (`cuda-bf16-vllm-lora-v_proj`); a violation stops the run. It needs the
      GPU before the predictor does, and `serveguard_qualify_kernels: false` skips it.
   5. `public_verifier` `tasks_from: approve`
   6. `publisher`
   7. `public_verifier` `tasks_from: admit`
   8. `serving_consumer` `tasks_from: serve`
   9. `stories`

   Each step acts as its persona (collection 0.4). `trust_anchor` is the platform
   operator, your `oc` login: it creates the three domains, their RBAC, the admission
   policies and one `serveguard-operator` account per domain (`edit` in that namespace only),
   and mints each a short-lived token. Every later call in a domain's namespace uses that
   domain's token, so the serving-namespace stories are attempted with a real namespace
   editor's identity, not cluster-admin. The summary groups the stories by persona and names
   the layer that decided each. To act everywhere as your login, set
   `serveguard_personas: false`.

   The three trust domains get their own namespaces: `sg-publisher`,
   `sg-verifier` and `serveguard-demo`. Each role checks its own pre- and
   postconditions, skips what already holds and stops on conflicts. The playbook
   does not re-read the cluster for the demo. It asserts on the roles' results:
   - after `serving_consumer`, `serveguard_serving_result` must be ready, with
     guard exit code 0 and an `adapter_ref` (the guard's `SERVEGUARD_ADAPTER_REF`)
     equal to the publisher's digest-pinned `serveguard_adapter_ref`. A collection
     without the supply chain carries the verdict in the
     `serveguard.dahlem.github.io/admitted`, `adapter-digest`, `package-root` and
     `base-hash` annotations instead;
   - after `stories`, `serving_consumer` `tasks_from: serve` re-observes the
     service. The same must hold, with the same served adapter reference;
   - the `stories` role fails by itself on any unexpected verdict. The banner,
     built from its `serveguard_stories_result`, prints in `always:` either way.
     The refused services are among the stories. Variables a scenario or `-e` sets
   (`serveguard_predictor_cpu`, `serveguard_vllm_image`, ...) reach the roles;
   everything else is the collection's default.
10. The story banner and the table of every platform check.

Pass `-e serveguard_run_stories=false` to stop before the stories. The
collection's own variables (for example re-admitting) are documented in its
README. If you already have a ROSA HCP cluster, use the same command with
`playbooks/serveguard-demo-on-cluster.yml`. It never creates a cluster: a missing
one is a `FAIL`.

### 7. Expected output

Observed on ddahlem-compute (ROSA HCP, RHOAI 3.6 EA) on 2026-12-16, cpu+receiver scenario,
collection 0.4.0 (abridged; `outputs/rhoai-e2e/ddahlem-compute/cpu-receiver/deploy.log` in the
serveguard checkout that ran it). The stories are grouped by the persona who attempts them,
and each line names the layer that decided it:

```
============================================================
  ServeGuard on OpenShift AI: all stories as expected
============================================================

  as end-user:
    admitted     admitted  [serving (vLLM)]
                 answered
  as deployer:
    admitted     receiver-admitted  [consumer guard]
                 admitted; composition certificate re-checked on the served write factor
    admitted     restore  [consumer guard]
                 admitted; composition certificate re-checked on the served write factor
  as verifier:
    denied       verifier-cannot-read-private  [API authorization (RBAC)]
                 denied: all 4 access reviews
  as publisher:
    denied       publisher-cannot-write-verdict  [API authorization (RBAC)]
                 denied: all 3 access reviews
    refused      wrong-monitor-digest  [public verifier]
                 layer 0: monitor digest differs from the anchor
    refused      amplified-write  [consumer guard]
                 layer 0: write factor exceeds the receiver amplification cap
    refused      receiver-tau-looser  [public verifier]
                 receiver tau 2.479 is looser than the anchor's
    ...
  as registry-writer:
    refused      wrong-signer  [public verifier]
                 no confinement statement for sha256:13907286153f... signed by a trusted identity (no signature by a pinned key
    ...
  as serving-insider:
    denied       forged-verdict  [API admission policy]
                 inferenceservices.serving.kserve.io \
    ...
    denied       nobody-else-acts-as-the-verifier  [API authorization (RBAC)]
                 denied: all 16 access reviews
    refused      after-admission  [consumer guard]
                 layer 0: served (A, C, rho) do not open the commitment

  not run in this configuration: write-typed-admitted, blind-write, replay-edit

  adapter:      oci://image-registry.openshift-image-registry.svc:5000/sg-publisher/serveguard-adapter@sha256:17723f76...
  VSA:          admitted for oci://.../serveguard-adapter@sha256:17723f76... (certificate verified; VSA issued)
  levels:       SERVEGUARD_CONFINEMENT_V1, SERVEGUARD_COMPOSITION_V1
  receiver:     detector 9a58d7fc... (4/4 receiver stories as expected)
  caps:         beta 4.0, gamma 16.0
  trust anchor: 01000246cc0389f1dc1928568f87fa0966a247297fdf04288522f2e830a96be2 (operator-signed)
============================================================
```

In this run the admission-policy lines showed only `inferenceservices.serving.kserve.io \`:
kubernetes.core quotes the API body as a Python bytes literal, which the 0.4.0 reason
formatter did not unquote. Fixed after the run (serveguard `384ca6e1`); in the gpu and
gpu+receiver runs later that day (certified bf16 path, every story as expected) the line reads
as the policy's message, here `only the public verifier (system:serviceaccount:sg-verifier:serveguard-verifier)
may create a KServe serving object here or change its spec, labels or annotations (the
ServeGuard verdict among them)`. Reasons are cut at 120 characters. The story table with
each story's attempt, persona and deciding layer is in the collection's README (*Personas:
who acts, and the story table*).

`beta` and `gamma` are the anchor's caps on `||B_s||_2` and `||B_s C||_2`; the VSA is the
verifier's signed SLSA verification summary for the adapter digest; its levels are explained
in the collection's README (*What the VSA levels mean*).

A story passes when its verdict equals its expected verdict and the expected component
decided it. Any other story is marked `(expected ...)`, the header says how many were not as
expected, and the playbook fails after printing the banner. If the `stories` role fails
itself, the banner still prints whatever it recorded.

### 8. Teardown

```bash
# Workload + platform + serving pool (keeps the cluster)
ansible-playbook playbooks/serveguard-demo-teardown.yml -e @scenarios/serveguard/cpu.yml --ask-vault-pass

# Workload only (keeps RHOAI, cert-manager and the serving pool)
ansible-playbook playbooks/serveguard-demo-teardown.yml -e @scenarios/serveguard/cpu.yml -e teardown_platform=false --ask-vault-pass

# Everything, including the ROSA cluster (stops all charges except the VPC's NAT gateway)
ansible-playbook playbooks/serveguard-demo-teardown.yml -e @scenarios/serveguard/cpu.yml -e teardown_cluster=true --ask-vault-pass
```

Pass the scenario you deployed: it selects which operators and which pool to
remove. The teardown runs `serveguard.openshift_ai.teardown` (the workload,
including the cluster-scoped policy and binding), then checks that `serveguard-demo`,
`sg-publisher`, `sg-verifier` and `sg-attestations` and the policy are gone. The
collection's teardown does not remove `sg-attestations` nor, with `enforcer: kyverno`,
the ClusterPolicy `serveguard-require-vsa-serveguard-demo`, so the playbook deletes
exactly those two by name first. It then deletes the DSC and DSCI, the operator subscriptions
and CSVs, and the serving pool. CRDs are left in place. To remove the one-time
account resources afterwards, delete the network stack (`rosa create network`
printed its CloudFormation stack name), the OIDC config (`rosa delete oidc-config`)
and the account roles (`rosa delete account-roles --mode auto`).

## On a shared cluster whose platform is not yours

`playbooks/serveguard-demo-existing-platform.yml` runs only the workload, on a cluster
whose OpenShift version, operators and DSC belong to someone else. It never creates or
changes a cluster, pool, operator, DSC, GPU stack, Kyverno or RHTAS:

- **Platform, read-only** (`pre_existing_platform`): `oc` talks to `login_cluster_api_url`;
  exactly one DSC, `Ready`, with `kserve` `Managed`; RHOAI and cert-manager CSVs
  `Succeeded`. Other DSC components, the OpenShift version and the RHOAI channel are
  reported as *left as is*, not judged.
- **Own pool**: the predictor, every Job and loader Pod carry `serveguard_node_selector`
  and `serveguard_tolerations` (collection >= the placement change); the image builds carry
  `serveguard_build_node_selector`. The check requires a Ready node of the pool (with a GPU
  for `nvidia`), and capacity is computed on that pool only; the build on the worker pool.
  Create the pool tainted with `step-gpu-machinepool.yml` and scale it with
  `step-gpu-pool-scale.yml` (see `docs/batch-workload.md`, *A GPU pool of one's own*).
- **Namespaces and quota**: `serveguard_namespace_quotas` (`{namespace: hard}`) creates the
  four trust-domain namespaces with a `ResourceQuota` before the workload.
- **Supply chain**: keypair + VAP only. The `ValidatingAdmissionPolicy` and its binding are
  cluster-scoped but select only the demo's namespace; the collection's teardown removes them.
- **Teardown**: with `serveguard_platform_shared: true`, `serveguard-demo-teardown.yml`
  removes only the workload and refuses `teardown_platform` / `teardown_cluster`.

```bash
W=<workload dir with common.yml>
ansible-playbook playbooks/serveguard-demo-existing-platform.yml -i <inventory> \
  -e @scenarios/serveguard/gpu.yml -e @$W/common.yml -e serveguard_existing_platform_preflight_only=true
ansible-playbook playbooks/serveguard-demo-existing-platform.yml -i <inventory> \
  -e @scenarios/serveguard/gpu.yml -e @$W/common.yml
ansible-playbook playbooks/serveguard-demo-teardown.yml -i <inventory> \
  -e @scenarios/serveguard/gpu.yml -e @$W/common.yml
```

## Safety: preconditions, postconditions and skips

Every platform step is guarded by `roles/serveguard_checks`. The workload steps
are guarded by the `serveguard.openshift_ai` roles themselves. Before a platform
step, the checks read the
current state, read-only (`rosa describe`, `aws ... describe/get`, `oc get`). It
then decides one of:

| Status | Meaning | Effect |
|--------|---------|--------|
| `OK` | a precondition holds | continue |
| `SATISFIED` | the step's end state already holds | **the step is skipped** ("already satisfied") |
| `TODO` | missing | the step creates it |
| `WAIT` | exists and is converging | the step re-applies nothing new and waits |
| `OVERRIDE` | conflicting, accepted by an `serveguard_allow_*` variable | as documented per row |
| `N/A` | cannot be checked yet (an earlier step has not run) | checked again when the step is reached |
| `WARN` | worth reading | continue |
| `CONFLICT` | exists in a state the step would have to change or break | **stop before changing anything** |
| `FAIL` | a precondition does not hold | **stop before changing anything** |

After a step, its postcondition waits a bounded time, then re-reads the state and
requires `SATISFIED`. On timeout it prints read-only diagnostics (conditions,
events, CSV phase, logs) and fails. The step is safe to re-run once the cause is
fixed. The deploy stops at the first blocking row. The preflight reports all rows.

| Step | Precondition (fails or conflicts when ...) | Skipped when | Postcondition (bounded wait, diagnostics) |
|------|-------------------------------------------|--------------|---------------------------------------------|
| local | `rosa` >= 1.2.60, `aws` >= 2, `oc` >= 4.19, `ansible-core` >= 2.15, `ocm` missing/old; Python `kubernetes`/`jmespath` not importable (the workload's tools: its `preflight` role) | - | - |
| workload requests | `serveguard.openshift_ai` not installed; its role defaults lack `serveguard_predictor_cpu`/`_memory` (other requests missing: `WARN`, their capacity rows are left out) | - | - |
| AWS account (bootstrap output) | no AWS session or ROSA login; site.yml incomplete; OIDC config, installer/support/worker roles or ELB service-linked role missing; subnets missing or in different VPCs; < 8 free subnet tags | - | - |
| quotas | instance type not offered in the private subnet's AZ or not ROSA-supported; Standard (`L-1216C47A`) or G/VT (`L-DB2E81BA`) vCPU quota minus running vCPUs < vCPUs this run adds (2 workers if the cluster is new + the serving pool if new); serving type cannot hold predictor + one Job (vCPU/memory minus `serveguard_node_overhead`); `nvidia` on a non-GPU type | - | - |
| receiver | required but the descriptor is unset, missing, not JSON, of another schema or without a 64-hex detector digest; a pinned anchor whose receiver differs from this run's (`CONFLICT` unless `serveguard_overrides.trust_anchor`) | - | - |
| approved SRS | `serveguard_srs_path` unset or missing on the controller, the effective `serveguard_srs_sha256` (collection default kzg19, or an override) not 64 hex, or the file's SHA-256 differs; never downloaded | - | - |
| OpenShift version (new cluster) | `rosa list versions --hosted-cp` offers no enabled stable version in the range (`guide`: 4.19.9 <= v < 4.21, default; `article`: < 4.23) | the cluster exists | - |
| cluster | exists but ROSA classic, other region, state `error`/`uninstalling`, or OpenShift outside the range (`serveguard_openshift_range`, `serveguard_allow_cluster_version`); on-cluster playbook: absent | `ready` at a supported version | `ready` (`cluster_wait_timeout`), oc logged in to its API; diag: `rosa describe`, `rosa logs install` |
| serving pool | exists with another instance type, replicas/autoscaling, taints, labels or subnet (`serveguard_allow_pool_mismatch` uses it as is) | exists as specified with a Ready node | a Ready node of the type (`node_wait_timeout`); diag: pool status, nodes, node events |
| operators (each) | package or channel not in the catalog; package subscribed elsewhere; 2+ OperatorGroups in the namespace; an OperatorGroup with another target mode; Subscription on another channel (`serveguard_allow_channel_change`) or another package/source; CSV `Failed` | Subscription on the requested channel and CSV `Succeeded` (a compatible foreign OperatorGroup is reused, never duplicated) | installedCSV set and `Succeeded` (`crd_wait_timeout`); diag: OperatorGroup/Subscription/InstallPlan/CSV, Subscription conditions, CSV reason, warning events |
| GPU stack (gpu.yml) | no Ready GPU node | `nvidia.com/gpu` allocatable and ClusterPolicy `ready` | `nvidia.com/gpu` allocatable (20 min); diag: ClusterPolicy status, non-running operator pods, events |
| DSCI / DSC | DSC CRD missing; 2+ DSCIs or a DSCI not named `default-dsci`; a DSC under another name; `default-dsc` with other component states, e.g. a Knative install with the dashboard Managed (`serveguard_allow_dsc_update`) | `default-dsc` `Ready`, kserve Managed, NIM and the 16 others Removed, KServe controller ready | DSC `Ready` (20 min); diag: DSC status, DSCI phase, RHOAI CSV, deployments, non-running pods, events, cert-manager pods |
| internal registry | not `Managed`, no storage, no ready `image-registry` (n/a when the collection's `serveguard_image` names an external image) | - | - |
| StorageClass | no default (or the named `serveguard_storage_class`) StorageClass; no dynamic provisioner; the collection's `serveguard_store_access_mode` is ReadWriteMany on EBS | - | - |
| quotas: node sizes | the serving type cannot hold predictor + a co-located Job, or no node type (worker or serving) can hold each of build, tools, approve, publish, admit (vCPU/memory minus `serveguard_node_overhead`) | - | - |
| signing | mode not `keypair`/`keyless`, enforcer not `vap`/`kyverno`; keypair: a partial key set (`CONFLICT`); keyless: OpenShift outside RHTAS's 4.16–4.21 | - | - |
| Kyverno / RHTAS / ClusterImagePolicy | see [Supply-chain attestation](#supply-chain-attestation) | prerequisite already as required | see there |
| capacity | no Ready, untainted, schedulable node has free requests (allocatable minus running pods, init containers counted; pods of the trust-domain and attestation namespaces not counted) for each workload read from the collection: receiver build, tools Job, approve and publish (+ `serveguard_work_size` ephemeral), admit, the predictor (+ guard init, + 1 GPU for nvidia, `serveguard_min_node_ephemeral` 30Gi), and predictor + a co-located story Job. Reported `N/A` while the serving pool is still to be created | - | - |
| workload | the collection's roles (`preflight` ... `stories`) | the collection's roles | the collection's roles; then every story's verdict equals its expected verdict (banner) |

The decisions are in `roles/serveguard_checks/filter_plugins/serveguard_checks.py`,
as pure functions of what was read. `tests/serveguard/run.sh` runs them offline
on fixture JSON: 109 decision cases and 4 whole-account worlds (including keyless
+ kyverno) through the preflight sequence. It also runs the RHTAS trust-config
export against a fixture TUF repository on localhost, three times: plain, with a
signing config, and corrupted. It also runs the Mistral identity check and the interface
test against the real collection (`../serveguard`; skipped if absent), twice: with
the defaults, and with a `serveguard_predictor_cpu=6` override, which the
pool-sizing check correctly rejects. Last, it runs the workload's failure paths
(guard exit 1, digest changed, unexpected story) against a minimal stub in
`tests/serveguard/fixtures/collections`.

## OpenShift version

The two Red Hat sources disagree on which OpenShift versions RHOAI 3.5 supports:

| Source | OpenShift for RHOAI 3.5 |
|--------|-------------------------|
| *Installing and uninstalling OpenShift AI Self-Managed* 3.5 | 4.19 to 4.20 |
| *Red Hat OpenShift AI: Supported Configurations for 3.x* | 4.19.9 to 4.22 |

The default (`serveguard_openshift_range: guide`) is what both support:
4.19.9 <= v < 4.21. When the cluster does not exist, the preflight resolves the
newest enabled, stable, HCP-enabled version in that range from
`rosa list versions --hosted-cp`, which today is the latest 4.20.z, and the
cluster is created at it. An existing cluster outside the range is a `CONFLICT`.
`-e serveguard_openshift_range=article` allows 4.21 and 4.22, with a `WARN` row
that only the article covers them. `versions.yml` `cluster.openshift_version`
(4.21.3) remains the pin of the Mistral/Knative scenarios and is not used here.

## Approved SRS

The proofs use a KZG structured reference string (SRS). The collection copies an
operator-approved SRS from the controller into each trust domain's store and
checks its SHA-256 there. Nothing downloads it. For `serveguard_logrows: 19`
(the collection default) that is `kzg19.srs`. The collection pins its digest:
`serveguard_srs_sha256` defaults to
`d1a1655b4366a766d1578beb257849a92bf91cb1358c1a2c37ab180c5d3a204d`, the kzg19
entry of EZKL v23.0.5's upstream list. Supply only the file's path, in
`inventory/group_vars/all/site.yml` (not committed) or with `-e`:

```yaml
serveguard_srs_path: ~/.ezkl/srs/kzg19.srs
# serveguard_srs_sha256: <only for another approved SRS>
```

The preflight accepts the default digest (row "collection default") or an
override (row "override"). Either way it hashes the local file, and the
`approved SRS file` row fails if the path is unset or missing, or if the file's
SHA-256 differs. The collection repeats the check before copying.

## Supply-chain attestation

The collection carries ServeGuard's results as standard supply-chain attestations
(serveguard ADR-0001, `docs/architecture/ADR-0001-supply-chain-attestation.md`). The adapter is an OCI artifact, pulled by digest. The publisher
attaches signed attestations to it: OpenSSF Model Signing, SLSA provenance and a
ServeGuard confinement statement. The public verifier signs a SLSA Verification
Summary Attestation (VSA) after the zero-knowledge base certificate verifies. The
guard init-container verifies that VSA itself before vLLM starts. This repository
installs or checks the cluster prerequisites; the collection does the signing.

**Enforcement, in every mode:**
1. **The guard.** It verifies the VSA, the confinement statement and the OMS
   signature for the pulled digest, then runs the ServeGuard guard on the bytes.
   This is the binding check, and it always runs.
2. **Kyverno (optional, `serveguard_enforcer: kyverno`).** It refuses at the API
   server an `InferenceService` whose adapter has no verifier-signed VSA.
3. **The VAP.** It stays the cheap first gate: a digest-pinned adapter reference,
   and only the verifier's service account may create serving objects.

**Trust anchor.** The trust anchor is an operator-signed in-toto statement. It is
carried in the `serveguard-trust-anchor` ConfigMap, together with `anchor.json`.
It is signed with the operator key pair (`operator.key` in
`serveguard_signing_keys_dir`) in **every** mode, including keyless; the operator
key never leaves the controller. The verifier and the guard accept the anchor only
under that pinned key.

**Attestation URI base.** `serveguard_attestation_uri_base` defaults to
`https://github.com/dahlem/serveguard/attestation`. Predicate types, the VSA policy
URI and verifier ids live under it. Only a value under the reserved `.invalid` TLD
(the old placeholder) still makes the preflight and the banner warn.

**Write caps.** The anchor pins two caps that the consumer's guard enforces:
β = `serveguard_max_write_norm` (default 4.0) on ‖B_s‖₂, and
γ = `serveguard_max_typed_gain` (default 16.0) on ‖B_s C‖₂. The preflight lists
both and fails on a non-positive value. The banner shows them.

**Labels and annotations.** The collection's keys use the prefix
`serveguard.dahlem.github.io/`; `serveguard.io/` is gone. A URL with slashes is
not a valid Kubernetes prefix. This repository matches that prefix everywhere.

### Declared write basis and compiled floor (optional)

`-e @scenarios/serveguard/write-basis.yml` declares a write basis of 8 directions per
key/value head at every protected layer (`serveguard_write_width`). The publisher ships the
write-typed projection `U D`, the guard checks `B = U D` exactly, and the stories role adds
`write-typed-admitted` (admitted) and `blind-write` (refused by the guard only: the
certificate binds `B` by digest, so the public verifier admits it). It does not compose with
`receiver.yml`: the collection refuses a trust anchor that declares both write bases and a
detector.

`-e @scenarios/serveguard/compiled-floor.yml` makes the anchor version 2 with the compiled
floor required: the guard certifies `‖V₀ P_ker(M)‖₂` at every protected layer and records
the bound in its verdict. No maximum is set, so no story changes; the floor is the base's,
so a maximum below it would refuse every adapter alike. It composes with `receiver.yml`
and `write-basis.yml`.

Both change the anchor digest, so a pinned anchor is a `CONFLICT` unless
`serveguard_overrides.trust_anchor` is set. Both render offline with the collection
(checked 2026-12-16, cpu and gpu). Both ran together on ddahlem-compute on 2026-12-16
(cpu, collection 0.5.0): every story as expected, the write stories included, and the
compiled floor certified.

### The seven-role private path (optional)

`-e @scenarios/serveguard/cpu.yml -e @scenarios/serveguard/private-path.yml` runs the
collection's `private_path` role instead of the Value path (`serveguard_value_path: false`):
preflight, trust anchor (which now also applies the fourth domain, `sg-private`, and its
admission gate), the tool image, then approve → publish → pins → static admission → native
serving → audit, and the private stories (`private-admitted`, `private-untyped-read`,
`private-swapped-artifact`, `private-ungated-service`, `private-tampered-transcript`; with
`write-basis.yml` also `private-blind-write`). The receiver builds `serveguard-native`
(transformers, FROM the tool image digest) on the worker pool; its predictor and every Job
run on the workload's own pool. `sg-private` gets `serveguard_private_namespace_quota` only
when the private path runs. The evidence is `private-stories.json` in the work directory.
Not yet run on a cluster.

### Receiver composition certificate (optional)

With `-e @scenarios/serveguard/receiver.yml`, the anchor requires a receiver.
That sets `serveguard_receiver_required: true` and points
`serveguard_receiver_descriptor` at `evidence/receiver-smollm2.json`, the
descriptor fitted for the default SmolLM2 model and policy. The collection's
default is off. This is the factored composition certificate of the serveguard
playbook's Chapter 8:

- the anchor pins the descriptor's detector digest, τ and the per-layer bound
  ceilings, so **its digest changes**. Anchors without a receiver keep their old
  digest;
- every publication certifies its composition (`serveguard_receiver_block`
  `{detector_digest, bounds: {layer: "n/d"}}`), and the publisher namespace gains
  the ConfigMap `serveguard-receiver-detector`;
- the VSA gains `SERVEGUARD_COMPOSITION_V1` next to `SERVEGUARD_CONFINEMENT_V1`,
  and `serveguard_vsa.receiver` names the detector. With `enforcer: kyverno` the
  ClusterPolicy also requires the composition level (a second `AnyIn` condition);
- the guard re-checks every witness on the served write factor;
- the stories role runs four more stories (`receiver-admitted`,
  `receiver-tampered-witness`, `receiver-tau-looser`, `receiver-missing`). With a
  receiver, `serveguard_rendered.stories` lists 4 more names, and every one of
  them must come back judged;
- consumers recompute ω and refuse a declared ω below it. A larger declared ω is
  still accepted. The receiver file records exactly the recomputed value.

The preflight's `receiver` rows check four things. First, the descriptor exists,
is JSON with the `serveguard-openshift-ai.receiver.v1` schema and a 64-hex
`detector_digest`. Second, they read the anchor already pinned in `sg-verifier`
(`serveguard-trust-anchor`, `anchor.json`). Third, if that anchor's receiver
differs from what this run requires (added, dropped or another detector), the row
is a `CONFLICT`: `trust_anchor` would refuse it. Set
`-e '{"serveguard_overrides": {"trust_anchor": true}}'` to replace it, and expect a
fresh approve and a new VSA. Fourth, with Kyverno, they note the second policy
condition. The receiver stories create the serving Secrets
`story-receiver-{tampered-witness,tau-looser,missing}-private`, the
InferenceServices `story-receiver-{admitted,tampered-witness,tau-looser,missing}`
and the ConfigMaps `story-pins-receiver-*`. All of them are namespaced, so the
teardown's namespace deletion removes them. The guard Jobs of these stories use
the tools-Job requests and co-locate with the predictor, which the capacity
check's "predictor + story Job" row already covers.

### Modes

| Mode | How to select it | Signing | Admission | Extra cluster prerequisites |
|------|------------------|---------|-----------|------------------------------|
| keypair + vap (default) | nothing | P-256 key pairs on the controller (`serveguard_signing_keys_dir`: `operator.key/.pub`, `publisher.key/.pub`, `verifier.key/.pub`; the publisher and verifier keys become per-domain Secrets); no transparency log | VAP (digest-pinned adapter reference, writer = verifier SA); the guard verifies the VSA | none |
| keyless + vap | `-e @scenarios/serveguard/keyless.yml` | publisher and verifier sign as their service accounts through RHTAS (Fulcio `kubernetes` issuer; entries in RHTAS's Rekor); the operator still signs the trust anchor with `operator.key/.pub` | as above | RHTAS operator 1.3.x + `Securesign` |
| keyless + kyverno | `-e @scenarios/serveguard/keyless-kyverno.yml` | as keyless | as above, plus a Kyverno `ClusterPolicy` that refuses an `InferenceService` whose adapter has no verifier-signed VSA (`PASSED`, policy digest = trust-anchor digest) | RHTAS + Kyverno >= 1.12 |

Put the mode file **after** `cpu.yml` or `gpu.yml`. The mode variables
(`serveguard_signing_mode`, `serveguard_enforcer`) are the collection's. This
repository reads them like every other workload variable and adds the matching
operators to the install list. They are never part of a scenario's
`operators_enabled`.

What each mode proves (given its signer is trusted; ADR-0001 §8):

- **Every mode:**
  - the VSA says the verifier ran `verify_base_certificate` and the claim checks
    for this exact digest under this trust anchor;
  - the guard shows the loaded bytes open the commitment and satisfy
    `A = C·M_dep` with the caps;
  - the attestations sit in a separate repository in `sg-attestations`;
  - none of this covers runtime execution after load, or model behaviour.
- **Keypair:** trust rests on the controller's key files. The signatures carry no
  transparency-log entry, so a verifier must be told to skip the log.
- **Keyless:** each signature is bound to a service-account identity and logged in
  the cluster's own Rekor. The public-good Sigstore instance is never used.
- **Kyverno:** the API server also refuses an unattested adapter. Without it, such
  an `InferenceService` is created, but its predictor never starts, because the
  guard refuses.

### Prerequisites the playbook installs or checks

| # | Prerequisite | When | Pre (preflight row) | Install | Post |
|---|--------------|------|---------------------|---------|------|
| 1 | Registry | always | internal registry `Managed` with storage and a ready deployment, also when only the adapter (not the tool image) uses it; the internal registry's OCI referrers support is unverified, so the collection uses the tag-schema fallback (`OK`); an external registry is `WARN` unless it is Quay. Optional Red Hat Quay: set `serveguard_quay: {namespace, name}`; requires QuayRegistry `currentVersion` >= 3.12 and `FEATURE_REFERRERS_API: true` in its config bundle (read without logging it). Quay is never installed | - | - |
| 2 | Kyverno >= 1.12 | `serveguard_enforcer: kyverno` | `clusterpolicies.kyverno.io` from a Kyverno this playbook did not subscribe (for example Helm) is a `CONFLICT` unless `serveguard_allow_existing_kyverno=true`; version from the admission-controller image; catalog package and channel (`versions.yml` `operators.kyverno`) | OLM Subscription to Nirmata Enterprise for Kyverno (Red Hat Marketplace), then `serveguard_kyverno_instance` if given | CRD present, admission controller ready (bounded; diagnostics) |
| 3 | RHTAS 1.3.x | `serveguard_signing_mode: keyless` | OpenShift in 4.16 <= v < 4.22 (RHTAS 1.3.6 supports 4.16–4.21, so `serveguard_openshift_range=article` with 4.22 fails); service-account issuer from `authentication.config.openshift.io/cluster` `spec.serviceAccountIssuer` (on ROSA HCP the cluster's OIDC config URL), or `serveguard_rhtas_oidc_issuer`; an existing `Securesign` that does not trust that issuer with `Type: kubernetes` is a `CONFLICT` unless `serveguard_allow_securesign_update=true` (adds it, keeps the others) | OLM Subscription `rhtas-operator`, then `Securesign` `securesign` in `trusted-artifact-signer` with Fulcio (issuer `Type: kubernetes`, client ID `serveguard_fulcio_audience`), Rekor, CTlog, Trillian and TUF | each component `Ready` (bounded; diagnostics); the Sigstore `ClientTrustConfig` exported to `serveguard_rhtas_trust_config_export` and passed to the collection as `serveguard_rhtas_trust_config`, with the issuer as `serveguard_rhtas_oidc_issuer` |
| 4 | ClusterImagePolicy for the tool image | `serveguard_cluster_image_policy: true` | OpenShift >= 4.20 (GA), or 4.19 with `serveguard_allow_cip_tech_preview=true`; `serveguard_tool_image_public_key` present; an existing policy of the same name with another spec is a `CONFLICT`; `WARN`: support on ROSA HCP node pools is unverified; keyless roots (`FulcioCAWithRekor`) are not implemented here | `ClusterImagePolicy` `serveguard-tools` (`PublicKey`, scope = the tool image repository) | read back with the same spec |

**Key files.** The collection generates absent pairs in `serveguard_signing_keys_dir`
(`<role>.key`, `<role>.pub`). It generates `operator` in every mode, plus
`publisher` and `verifier` in keypair mode, and skips a role whose `<role>.key`
exists. The preflight reuses complete pairs and reports roles still to be
generated as `TODO`. A half pair (a `.key` without its `.pub`, or the other way
round) is a `CONFLICT`: the collection would not regenerate it, and it would pin
mismatched identities.

**Kyverno and the internal registry.** The collection grants Kyverno's namespace
(`serveguard_kyverno_namespace`, default `kyverno`) `system:image-puller` on the
attestation repository. Kyverno reads registries with the Secrets named by its
admission controller's `--imagePullSecrets` flag, not with its service-account
token. The preflight therefore checks two things. First, Kyverno must run in
`serveguard_kyverno_namespace`; otherwise the grant misses it (`CONFLICT`).
Second, its `--imagePullSecrets` must name existing `kubernetes.io/dockerconfigjson`
Secrets. If none are named and the registry is the internal one, that is a `WARN`:
Kyverno would read anonymously and could not fetch the VSA. To give it access:

```bash
NS=kyverno; SA=kyverno-admission-controller            # check: oc get sa -n $NS
oc create secret docker-registry sg-registry -n $NS \
  --docker-server=image-registry.openshift-image-registry.svc:5000 \
  --docker-username=serviceaccount --docker-password="$(oc create token $SA -n $NS --duration=8760h)"
# then add --imagePullSecrets=sg-registry to the admission controller (operator instance or Helm value
# admissionController.container.extraArgs.imagePullSecrets=sg-registry)
```

The token expires, so renew it before it does. Whether the internal registry also
lets Kyverno resolve the adapter manifest in the publisher's content repository
(pull there is granted to the serving consumer only) is **unverified**. Check the
first admission in `oc get policyreport -A` and in the admission controller's log.

**Exporting the trust config.** The playbook walks RHTAS's TUF repository:
`timestamp.json`, then `<n>.snapshot.json`, then `<m>.targets.json`. It fetches
`trusted_root.json` (and `signing_config.v0.2.json` if served) and requires each
file's SHA-256 to equal the one the targets metadata lists. That checks integrity,
not TUF signatures, so trust rests on the cluster route's TLS. If the repository
serves no signing config, one is built from the Fulcio and Rekor URLs the
components report. The export is refused if it names public-good `sigstore.dev`.

**Kyverno instance.** The Nirmata operator's package name, channel and instance
resource are **not verified** here. The preflight checks the package and channel
against the cluster's catalog and lists what is offered. If the operator does not
start Kyverno by itself, pass the instance it documents as
`serveguard_kyverno_instance` (a full manifest). The fallback, upstream Helm, is
not automated, because Helm is not a dependency of this repository:

```bash
helm repo add kyverno https://kyverno.github.io/kyverno/
helm install kyverno kyverno/kyverno -n kyverno --create-namespace --version <chart for Kyverno >= 1.12>
# then deploy with -e serveguard_allow_existing_kyverno=true
```

### Facts asserted after each role

| After | Fact | Must hold |
|-------|------|-----------|
| `trust_anchor` | `serveguard_rendered` `{anchor_digest, anchor_signed, receiver, stories}` | a SHA-256; operator-signed (every mode); `receiver.required` equals `serveguard_receiver_required`, and with a receiver its `detector_digest` equals the descriptor's, with `tau` and `max_bound` present; the 4 receiver stories are in `stories` exactly when a receiver is required |
| `publisher` | `serveguard_adapter_ref` | `oci://<registry>/<repo>@sha256:<64 hex>`: digest-pinned, never a tag |
| `publisher` | `serveguard_attestations` | `oms` and `confinement` present (`provenance` when built); each value the SHA-256 of its attached bundle |
| `publisher` | `serveguard_receiver_block` | with a receiver, `{detector_digest, bounds}` for the anchor's detector, with non-empty bounds; otherwise none |
| `public_verifier` admit | `serveguard_vsa` = `{adapter_ref, digest, admitted, reason, verified_levels, receiver}` | `admitted`; `digest` (the SHA-256 of the signed VSA bundle) a SHA-256; `adapter_ref` equal to the publisher's; `SERVEGUARD_CONFINEMENT_V1` in `verified_levels`; `SERVEGUARD_COMPOSITION_V1` present exactly when a receiver is required; `receiver` the anchor's detector digest, or `""` |
| `serving_consumer` serve (twice) | `serveguard_serving_result` `{inference_service, adapter_ref, ready, guard_exit_code, annotations}` | ready; guard exit code 0; `adapter_ref` equal to the publisher's, before and after the stories |
| `stories` | `serveguard_stories_result`, `serveguard_receiver_stories_result` | every story the render asked for (narrowed by `serveguard_stories`) judged; the receiver stories are exactly the four when required (else `[]`), all as expected |

The story banner adds:
- the adapter reference;
- the VSA verdict, digest and verified levels;
- the receiver detector, with the receiver stories that came back as expected;
- the caps β and γ;
- the trust-anchor digest.

A collection that predates ADR-0001 (it does not declare `serveguard_signing_mode`)
is detected. For it, the supply-chain assertions are skipped with a note, and the
`serveguard.dahlem.github.io/` annotation checks apply instead.

### Inspecting the VSA

The VSA is a Sigstore bundle attached as an OCI referrer of the adapter digest in
the attestation repository (predicate `https://slsa.dev/verification_summary/v1`):

```bash
REF=$(…serveguard_adapter_ref without oci://…)     # registry/sg-publisher/serveguard-adapter@sha256:…
oras discover "$REF"                                     # lists the attached bundles (referrers or sha256-<hex> tag)
# keypair mode (no transparency log):
cosign verify-attestation --key verifier.pub --insecure-ignore-tlog \
  --type https://slsa.dev/verification_summary/v1 "$REF" | jq -r .payload | base64 -d | jq .predicate
# keyless mode (RHTAS):
cosign verify-attestation --trusted-root <exported trust config's trustedRoot> \
  --certificate-identity https://kubernetes.io/namespaces/sg-verifier/serviceaccounts/<verifier SA> \
  --certificate-oidc-issuer "$(oc get authentication cluster -o jsonpath='{.spec.serviceAccountIssuer}')" \
  --type https://slsa.dev/verification_summary/v1 "$REF"
```

Check `verificationResult: PASSED`, `policy.digest.sha256` (the trust-anchor
digest from the banner), `verifiedLevels` containing `SERVEGUARD_CONFINEMENT_V1`,
and `resourceUri` equal to the adapter reference. The registry needs pull access
to the attestation repository (`oc registry login` for the internal registry).

## Switching to RHOAI 3.6

RHOAI 3.6 is not GA as of 2026-10-21. The channel is one variable:

```bash
ansible-playbook playbooks/serveguard-demo.yml -e @scenarios/serveguard/cpu.yml \
  -e rhoai_channel=stable-3.6 --ask-vault-pass
```

Put `-e rhoai_channel=...` after the scenario file, so it wins. To make 3.6 the
default, set `serveguard.rhoai_channel: stable-3.6` in `versions.yml`.

- The preflight and the operators precondition check the channel against the
  cluster's `rhods-operator` PackageManifest. If it is missing, they fail with the
  list of available channels. You can also list them yourself:
  `make -C ../serveguard/integrations/openshift-ai channels`.
- A cluster that already runs 3.5 has its Subscription on `stable-3.5`. That is a
  `CONFLICT`: the playbook stops and changes nothing. To upgrade in place, add
  `-e serveguard_allow_channel_change=true`. The Subscription is then re-applied
  on the new channel, and OLM upgrades it (install plan approval `Automatic`).
- Use the CPU/CUDA image that the Red Hat AI supported-configurations page lists
  for 3.6: `-e serveguard_vllm_image=registry.redhat.io/rhaii/vllm-cpu-rhel9:<3.6 tag>`
  (or update `versions.yml`).
- If the 3.6 API rejects or drops a DSC component, override the list. For
  example: `-e '{"ai_platform_standard_removed": ["aipipelines", "dashboard", ...]}'`.
  The default list is in `roles/ai_platform/defaults/main.yml`.
- Check that the pinned OpenShift version is supported by 3.6.

## Variables

| Variable | Default (cpu.yml) | Meaning |
|----------|-------------------|---------|
| `rhoai_channel` | `versions.serveguard.rhoai_channel` (`stable-3.5`) | RHOAI Subscription channel |
| `operators_enabled` | `[cert_manager, rhoai]` | operators to install, in order |
| `ai_platform_mode` | `standard` | DSC v2, KServe standard only |
| `ai_platform_standard_removed` | 16 components | DSC components set `Removed` |
| `serveguard_accelerator` | `cpu` (`nvidia` in gpu.yml) | GPU checks and pool; passed to the collection |
| `serveguard_pool_name` / `serveguard_pool_instance_type` | `sg-cpu` / `m6i.2xlarge` | serving machine pool |
| `serveguard_vllm_image` | `versions.serveguard.vllm_cpu_image` (scenario) | passed to the collection |
| `serveguard_run_stories` | `true` | run the `stories` role |
| `serveguard_predictor_cpu` / `serveguard_predictor_memory` | collection default (`"4"` / `8Gi`) | set only to override; the capacity checks follow |
| `serveguard_namespace`, `serveguard_image`, `serveguard_storage_class`, `serveguard_store_access_mode`, `serveguard_<workload>_cpu`/`_memory` (`tools_build`, `job`, `guard`) | collection defaults | read by the platform checks (`serveguard_workload_vars`); set only to override |
| `serveguard_openshift_range` | `guide` | `guide`: 4.19.9 <= v < 4.21 (both sources); `article`: < 4.23 (4.21/4.22) |
| `serveguard_srs_path` / `serveguard_srs_sha256` | unset (required) / kzg19 `d1a1655b…204d` (collection) | the approved KZG SRS on the controller and its SHA-256 |
| `serveguard_max_write_norm` / `serveguard_max_typed_gain` | 4.0 / 16.0 (collection) | the anchor's caps β and γ |
| `serveguard_receiver_required` / `serveguard_receiver_descriptor` | `false` / `""` (collection); `scenarios/serveguard/receiver.yml` sets `true` / `evidence/receiver-smollm2.json` | the receiver composition certificate |
| `serveguard_write_width` | `""` (collection); `scenarios/serveguard/write-basis.yml` sets `"8"` | a declared write basis per protected layer; adds the write stories; not with the receiver |
| `serveguard_require_compiled_floor` / `serveguard_compiled_floor_max` | `false` / `""` (collection); `scenarios/serveguard/compiled-floor.yml` sets `true` | trust anchor v2: the guard certifies and records the compiled floor (with a max, refuses above it) |
| `serveguard_private_path` / `serveguard_value_path` | `false` / `true`; `scenarios/serveguard/private-path.yml` sets `true` / `false` | run the seven-role private path; skip the Value path's steps |
| `serveguard_overrides` | `{}` (collection) | e.g. `{trust_anchor: true}` to replace a pinned anchor |
| `serveguard_repo_dir` / `serveguard_cli` | sibling `../serveguard`, `uv run --project ...` | where the collection builds the tool image from, and its CLI |
| `serveguard_allow_cluster_version` | `false` | accept a cluster outside the range |
| `serveguard_signing_mode` / `serveguard_enforcer` | collection default `keypair` / `vap` (scenario mode files) | supply-chain mode |
| `serveguard_quay` | `{}` | QuayRegistry to check as the registry |
| `serveguard_kyverno_instance` / `serveguard_allow_existing_kyverno` | `{}` / `false` | Kyverno instance manifest; accept a foreign Kyverno |
| `serveguard_allow_securesign_update` | `false` | add the cluster issuer to an existing `Securesign` |
| `serveguard_cluster_image_policy` / `serveguard_tool_image_public_key` / `serveguard_allow_cip_tech_preview` | `false` / `""` / `false` | tool-image ClusterImagePolicy |
| `serveguard_allow_pool_mismatch` | `false` | use an existing pool whose spec differs, as is |
| `serveguard_allow_channel_change` | `false` | move an existing Subscription to the requested channel |
| `serveguard_allow_dsc_update` | `false` | change component states of an existing DSC |

The platform-side `serveguard_*` settings live in
`inventory/group_vars/all/config.yml`. The workload's settings are the
`serveguard.openshift_ai` role defaults. Nothing in this repository restates them.

## What to confirm on the first run

These were not observable offline:

- **Channel names.** `stable-3.5` follows the `stable-x.y` pattern from the RHOAI
  3.5 install guide. The guide gives no 3.x example. The playbook checks the name
  against the catalog before subscribing.
- **OpenShift version.** The ServeGuard playbooks create the newest 4.20.z that
  `rosa list versions --hosted-cp` offers. Check that it is still offered (see
  [OpenShift version](#openshift-version)).
- **`default-dsci`.** The playbook assumes the operator creates it (DSCI v2) and
  creates one only if it is missing after 3 minutes.
- **DSC v2 component names.** They are taken from the opendatahub-operator
  v3.5.0 source via the serveguard integration, not from a live 3.5 CRD.
- **Deployment names.** `kserve-controller-manager` in `redhat-ods-applications`
  (from the 3.5 install guide) and `cert-manager-webhook` in `cert-manager`.
- **Scheduling.** Whether the workloads fit as sized:
  - the 4 vCPU / 8 GiB predictor plus a co-located 1 vCPU / 2 GiB story Job, on
    the 8 vCPU serving node;
  - the 4 vCPU / 16 GiB approve and publish Jobs (measured peaks 11.5 and
    12.4 GB) plus their 16 GiB proving-key volume, on a worker or the serving
    node. They have no node affinity and run one after another. Whether `--dtype=float32` with LoRA works on the CPU image (an open
  point in the serveguard chapter).
- **GPU path.** It is untested end to end. The CUDA image's server command is
  the collection's concern.
- **The `serveguard.openshift_ai` collection.** `tests/serveguard/test_interface.yml`
  checks this repository against the real collection offline. It checks that the
  variables are read from `roles/common/defaults`, that every included entry point
  exists, and that the order equals the collection's `playbooks/demo.yml`. None of
  its roles has run against a cluster from these playbooks yet.
