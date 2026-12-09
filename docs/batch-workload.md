# Batch workloads

Run a research workload (your own code, data and models) as GPU jobs on a cluster, without
anything leaving the cluster's own registry and storage: the image is built in the cluster
from a local directory, inputs are copied straight into volumes, and results are copied back.

The roles are generic. Everything specific to one experiment lives in a workload file that
belongs to the experiment's repository and is passed with `-e @file`.
`scenarios/batch-workload/example.yml` shows every variable.

## Run

```bash
# namespace, volumes, image, inputs, jobs
ansible-playbook playbooks/batch-workload.yml -e @/path/to/experiment/workload.yml

# later: results back to this machine
ansible-playbook playbooks/batch-workload-fetch.yml -e @/path/to/experiment/workload.yml
```

Each step is also a playbook of its own (`playbooks/step-batch-*.yml`), with the same `-e`.
The playbooks can be rerun at any point: every role checks first, changes only what is
missing, and checks again.

## What each role checks and does

All follow the three-phase convention of [ARCHITECTURE.md](../ARCHITECTURE.md).

| Role | Preconditions (read-only) | Deploy | Postconditions |
|---|---|---|---|
| `batch_experiment_namespace` | which of namespace, quota, service account exist | creates the missing ones | all three exist |
| `batch_volumes` | list is well formed; namespace and storage classes exist; an existing claim is not smaller than asked | creates missing claims | every claim exists with the size and access mode asked; `Bound`, or `Pending` under a wait-for-first-consumer class |
| `batch_image` | context and Containerfile exist; integrated registry is managed; is the tag already built from this exact context | stages the context without excluded paths, runs a binary build, records the context digest on the image stream | the tag exists and is recorded as built from the context as it is now |
| `batch_data_sync` | sources exist; destinations stay inside their claim; claims exist and are large enough; which items are already recorded as copied, unchanged | starts a transfer pod, copies each item that needs it, lists it inside the pod and compares with the local listing, records it, removes the pod | every item is recorded with the digest of its source as it is now; no transfer pod left |
| `batch_jobs` | names are DNS labels and unique; image and claims exist; some node offers the largest GPU request; no existing job would be overwritten | submits the jobs that do not exist yet | every job exists with the submitted spec and none has failed (with `batch_jobs_wait`: all succeeded) |
| `batch_results_fetch` | claims exist; no job of the group is still running | lists each result set on the claim and locally, checks free space, copies what differs | every local copy lists exactly as its source did; no transfer pod left |

Three rules are built in because breaking them loses work:

- **A job is never overwritten.** A job of the same name with a different spec stops the run;
  a failed job with the same spec stops the run unless `batch_jobs_replace_failed` is set.
  Jobs are not retried (`backoffLimit: 0`): a rerun over partial output is a decision.
- **A copy is complete only when both sides list alike.** `listing.py` runs on this machine
  and in the pod and the two digests must be equal (names and sizes by default, contents
  with `batch_sync_verify_content` / `batch_fetch_verify_content`).
- **Results are not fetched into a volume without room.** The fetch refuses to copy unless
  `batch_fetch_free_margin_bytes` would remain free, and never deletes a local file.

## Sessions

The batch playbooks use the `login_cluster` role, which checks the `oc` session only. They
never talk to the cloud provider, and a submission or a fetch hours later must not stop
because a cloud session expired. Set `login_cluster_api_url` to pin the cluster.

## Sharing GPUs between small jobs

```bash
ansible-playbook playbooks/step-gpu-time-slicing.yml -e gpu_time_slicing_replicas=4   # 1 = off
```

`gpu_time_slicing` makes each card schedulable several times (NVIDIA time-slicing). It is
cluster-wide and gives no memory isolation: the pods on one card must fit in its memory
together. It refuses to change the setting while a running pod holds a GPU, and its
postcondition is that every GPU node advertises its physical count times the replica count.
Replicas 1 writes a configuration with no sharing block (the NVIDIA device plugin rejects
`replicas: 1` and then advertises no GPUs), and any change restarts the device plugin and
feature discovery so the node labels follow.
Raise `batch_gpu_quota`, and lower each job's `cpu` and `memory`, to use the extra slots.

## A GPU pool of one's own

When several workloads share a cluster, each can get its own fixed-size pool that only its
jobs may use, and that costs nothing while it has no node:

```bash
# once: create the pool with no node (fixed size, tainted)
ansible-playbook playbooks/step-gpu-machinepool.yml -e @workload.yml \
  -e gpu_pool_name=my-pool -e gpu_instance_type=g6e.2xlarge \
  -e gpu_pool_autoscaling=false -e gpu_pool_replicas=0 -e gpu_pool_max_replicas=1 \
  -e gpu_pool_taint=nvidia.com/gpu=my-pool:NoSchedule

# before a run / after it
ansible-playbook playbooks/step-gpu-pool-scale.yml -e @workload.yml -e gpu_pool_name=my-pool -e gpu_pool_replicas=1
ansible-playbook playbooks/step-gpu-pool-scale.yml -e @workload.yml -e gpu_pool_name=my-pool -e gpu_pool_replicas=0
```

- **Why the taint key is `nvidia.com/gpu`.** The GPU operator's daemonsets (driver, device
  plugin, validator) tolerate that key, so they run on the new node; a pod that only
  requests `nvidia.com/gpu` does not get a toleration for it, so other workloads stay off.
- **The workload's jobs** then need the toleration and a selector on the pool's node label
  (ROSA HCP: `hypershift.openshift.io/nodePool: <cluster>-<pool>`):
  `batch_job_tolerations: [{key: nvidia.com/gpu, operator: Equal, value: my-pool, effect: NoSchedule}]`
  and `batch_job_node_selector: {"hypershift.openshift.io/nodePool": "<cluster>-my-pool"}`.
- **`gpu_pool_scale`** resizes a fixed-size pool only. It refuses to scale down while a pod
  that requests a GPU is Pending or Running on the pool's nodes (`gpu_pool_scale_force=true`
  overrides), and its postcondition is that the pool has exactly the asked number of nodes,
  each Ready and advertising GPUs. Offline test: `cd tests/gpu_pool_scale && ansible-playbook test.yml`.
- **Time-slicing is cluster-wide**: the new node advertises its cards times the replica count
  too. On a one-card node, a job that requests every slot has the card to itself.
- **Builds** run wherever the scheduler puts them; set `batch_image_build_node_selector`
  (e.g. the worker pool's `hypershift.openshift.io/nodePool` label) to keep them off other
  workloads' GPU nodes.
- **`login`** compares the `oc` session with `rosa_cluster_name`; set it to the cluster the
  session is on, or the role tries other credentials.

## Things to know

- **ReadWriteOnce storage.** EBS-backed classes mount on one node. Several pods on that node
  can share the claim, so jobs on one GPU node are fine; pin the transfer pod there too with
  `batch_transfer_node_selector`. Running a transfer while jobs hold the claim on another
  node fails with a multi-attach error.
- **Quota.** `batch_experiment_namespace` sets a quota on CPU and memory, so every pod must
  declare both. The roles do (build pod, transfer pod, jobs); raise `batch_cpu_quota` and
  `batch_memory_quota` to what the jobs need in total.
- **Images.** `batch_image` needs the integrated registry. Without it, set
  `batch_image_build: false` and `batch_image_ref` to an image the cluster can pull.
- **Exclusions** follow rsync: `/data` drops only the top-level `data`; `data` drops every
  path component of that name (a package called `data` included).
- **Fetching large results.** Results come back as one compressed stream per item, retried
  if the connection breaks. Give one item per run directory rather than one for a whole tree,
  so that a broken stream costs one directory.
- **Volume permissions.** Pods are pinned to the `restricted-v2` policy, which assigns the
  namespace's volume group; without it a pod created by a cluster admin runs under a looser
  policy and cannot write to a new volume.
- **Archives from macOS.** Archives are made with `--no-xattrs`: the build's extractor rejects
  the extended-attribute headers macOS adds.
- **Trees of links.** A Hugging Face cache stores files as links into a shared store. Give
  such an item `dereference: true`: the files are copied, and both listings follow links.
- **Gated models.** `batch_model_cache` downloads on the cluster and needs a token there.
  To keep a token off the cluster, copy the local model cache with `batch_data_sync` and run
  the jobs offline.
- **The transfer image** is pinned in `versions.yml` (`batch.transfer_image`); it needs
  `python3` and `tar`.
- **`oc start-build` and `oc rsync`** return no structured result. As for `rosa`, that is the
  documented exception; the authoritative checks are the postconditions.

## Tests

```bash
cd tests/batch_workload && ansible-playbook test.yml
```

Offline: the listing (equal trees, exclusions, content against size), the quantity filter,
the job template, and what a rerun decides for a job that already exists in four states.

## Status

Exercised end to end on a ROSA HCP cluster (one `g6e.12xlarge`, four L40S) on 8 December
2026: in-cluster build, 20 GB of inputs copied and verified, four GPU jobs to completion,
20 GB of results fetched and verified, time-slicing applied. The offline tests cover the
decisions that need no cluster.
