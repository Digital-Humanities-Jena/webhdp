# Advisory CPU runtime

The optional HPC-Link worker proposes source-field IDs for a bounded set of EDM, CIDOC-CRM, METS/MODS and Zenodo mapping decisions. The standard-profile definitions and model-specific instructions live in `hpc-link/app/services/advisory_profiles.json`. WebHDP stores proposals against their source revision. Only independently verified mappings qualify for export.

## Choose the installation mode

Verified rules-only mapping needs the WebHDP advisory worker, an operator-approved source contract for the desired outputs, and access to those public catalogue endpoints. Leave `WEBHDP_ADVISORY_MODEL_PROFILES` unset or empty for this mode. A standalone WebHDP installation can run it without an HPC-Link gateway, Slurm account, C++ build or model files. If the tier list contains an unknown value, WebHDP disables all CPU proposals and logs the configuration error. The rules panel and local processing remain available.

For CPU proposals, the site supplies its own authenticated HPC-Link gateway, SSH access from that gateway to a Linux cluster running Slurm, an authorized session owner, a suitable CPU partition and storage visible to eligible compute nodes. The WebHDP node and gateway container can run separately from that storage. The worker starts the executable inside a Slurm step. The service account needs read access to the selected checkpoint, executable and libraries. Sites can offer the compact E4B tier, the larger 26B-A4B tier, or both.

## Provision a runtime

Enable only tiers installed and qualified for the gateway service account. Reserve space for the selected checkpoint, its installation temporary file if replacing an existing copy, the server and libraries, and the build workspace. The web application stores run evidence and artifacts in its database. [Installation modes and disk planning](upgrade_alpha5.md)

Choose a shared installation directory readable by the gateway's Slurm account on eligible compute nodes. The installation administrator must control write access. Keep the directory separate from uploaded files and session workspaces. The worker expects this layout.

```text
advisory/
  bin/llama-server
  bin/lib*.so*
  models/gemma-4-E4B_q4_0-it.gguf
  models/gemma-4-26B_q4_0-it.gguf
```

Install the desired tiers. The installer verifies SHA-256 before making a checkpoint visible. The pinned Q4_0 files have the following identities.

| Tier | Bytes | SHA-256 |
| --- | ---: | --- |
| `e4b` | 5,154,941,280 | `676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee` |
| `26b` | 14,439,363,584 | `3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d` |

Set `ADVISORY_ROOT` to the chosen shared directory. Run the command for each selected tier from the WebHDP checkout. An operator with an existing copy can specify `--source /path/to/checkpoint.gguf`.

```sh
python3 hpc-link/scripts/install_advisory_model.py --root "$ADVISORY_ROOT" --tier e4b
python3 hpc-link/scripts/install_advisory_model.py --root "$ADVISORY_ROOT" --tier 26b
```

The installer creates files readable by their owner. If a separate service account runs jobs, grant it read access through the installation group or an ACL. Keep model files read-only for that account.

The pinned Google checkpoints are [Gemma 4 E4B Q4_0](https://huggingface.co/google/gemma-4-E4B-it-qat-q4_0-gguf/tree/4b4a2c1d584be7264f87aac328a1bc739ce81b6c) and [Gemma 4 26B-A4B Q4_0](https://huggingface.co/google/gemma-4-26B-A4B-it-qat-q4_0-gguf/tree/d1c082be9cf3c8a514acf63b8761f4b41935842e).

Build the pinned server on a representative Linux CPU with Git, CMake and a C++ compiler supported by that llama.cpp revision. The Draco build used GCC 12.1.1 on a Xeon Gold 6248R. The same binary completed live inference on Gold 6248R (E4B and 26B) and Platinum 8360Y (E4B). A native build must only be scheduled on processors that support its instruction set. Use the same CPU feature constraint on the WebHDP allocation. Alternatively build for the common instruction set and qualify that binary on each permitted architecture.

```sh
git clone https://github.com/ggml-org/llama.cpp.git llama-src
git -C llama-src checkout --detach a28feb45892a417176f5c3665c786715aff3c12a
cmake -S llama-src -B llama-build -DCMAKE_BUILD_TYPE=Release \
  -DGGML_NATIVE=ON -DGGML_CUDA=OFF \
  -DLLAMA_OPENSSL=OFF -DLLAMA_CURL=OFF \
  -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_SERVER=ON -DLLAMA_BUILD_TOOLS=ON \
  -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF -DGGML_CCACHE=OFF
cmake --build llama-build --target llama-server -j "${SLURM_CPUS_PER_TASK:-1}"
mkdir -p "$ADVISORY_ROOT/bin"
cp -a llama-build/bin/. "$ADVISORY_ROOT/bin/"
LD_LIBRARY_PATH="$ADVISORY_ROOT/bin" "$ADVISORY_ROOT/bin/llama-server" --version
```

Draco’s GCC build added `-DCMAKE_CXX_STANDARD_LIBRARIES=-lstdc++fs` for its filesystem library. Use that option when the target toolchain needs it. A native build may use CPU extensions unavailable on other nodes. Qualify each eligible processor type and configure the site’s Slurm feature constraint accordingly. The running gateway needs the site’s SSH host, trusted host key, service identity and network route. The execution environment needs `sbatch`, `squeue`, `srun` and `scancel` for the supported lease workflow. The compute step needs Python 3, Linux CPU-affinity and topology information, a writable local `/tmp` supporting private Unix sockets, GNU `timeout`, and util-linux `flock`. The provisioning script uses only the Python 3.8+ standard library.

Run the following command as the compute account on its target processor before enabling a model. It checks the installed weight hash, executes the local server’s help command with the worker’s library path, checks the required server options, and returns model and runtime digests. It makes no downloads or scheduler requests. The installation can be staged offline by copying the pinned llama.cpp source and an approved checkpoint, then using `--source` with that local file. Only the provisioning host needs upstream network access when retrieving the originals.

```sh
python3 hpc-link/scripts/install_advisory_model.py --root "$ADVISORY_ROOT" --tier e4b --check
```

A successful check covers the local files, loader and advertised server options. A submitted non-sensitive test row separately verifies the site’s authorization, partition, physical affinity, available memory and real inference. The model path accepts worksheet text only. Image projectors and image decoding are outside the evaluation.

## Enable and verify

Set `WEBHDP_ADVISORY_RUNTIME_ROOT` to the absolute shared installation path in the HPC-Link environment. An unset or empty value disables CPU model allocation and inference. Set `WEBHDP_ADVISORY_ENABLED=true` on WebHDP and grant HPC access to the authorized session owner. Set `WEBHDP_ADVISORY_CPU_PARTITIONS` to the eligible Slurm partitions for this site and `WEBHDP_ADVISORY_CPU_CONSTRAINT` to a qualified feature when the binary needs one. The Draco test used the site-specific values `interactive` and `cpu6248r` respectively. Set `WEBHDP_ADVISORY_MODEL_PROFILES=e4b` when only the smaller model is installed, or `e4b,26b` when both are ready. An unset or empty profile list disables model tiers, as in the example environment. Omitting the variable entirely offers both tier names on an enabled installation with HPC access. Configuration and model installation are independent of session startup.

Use a CPU advisory lease for the requested tier. Both tiers use 16 physical cores, one inference slot and zero GPUs. E4B requests 16 GiB and 26B requests 40 GiB. The hold requests `--cpus-per-task=16 --hint=nomultithread`. Each Slurm step uses `--cpus-per-task=16 --threads-per-core=1 --cpu-bind=threads`. Slurm can count both hardware threads for a core in allocated TRES. The worker checks its actual CPU affinity and checkpoint digest before starting the process. Its API socket and temporary key live in a private compute-node directory. The server drops its prompt cache and exits after each batch.

A batch contains one to eight rows from one profile. Each row has up to four target roles, 48 fields and 4,096 UTF-8 bytes of labels and values. Field labels allow 160 characters and values allow 1,000 characters. WebHDP sends populated cells from the installed contract’s approved `model_columns` using standard input. A target-specific `model_target_columns` policy can withhold an otherwise valid field ID. The run evidence preserves both the model selection and any applied target restriction. The output grammar allows one supplied field ID or `REVIEW` for each requested target. Results carry hashes of the checkpoint, runtime binary and libraries, and exact prompt request.

Verify a non-sensitive row in an opted-in project and inspect its source evidence. Confirm automated release for a run-owned lease. For an explicitly preclaimed named reservation, detach the claim separately and verify the operator’s job remains available. A 409 may mean an incompatible lease, another batch occupying the slot, or less than 60 seconds remaining. A 502 indicates the result failed integrity checks. A 503 indicates unavailable configuration or a failed CPU step. Check node ISA compatibility, physical affinity, shared path access, file digests and memory.

A worker that completes its deadline cleanup returns a typed 504 (`detail.code=advisory_worker_deadline`). WebHDP checkpoints a smaller batch limit for that run and tries the pending work on the same lease during subsequent passes. The largest possible batch falls from eight rows to four, two and finally one. A confirmed single-row deadline skips that profile on the row and permits later rows to proceed. Previous proposals remain available. Each new call requires current authorization, unchanged worksheet and policy, and at least 320 seconds on the same lease. An unconfirmed 504, lost connection, failed integrity check or expired lease ends the model stage with incomplete coverage. The manifest's proposal summary records the number of confirmed deadlines and the reduced batch limit.

## Use an operator-held CPU allocation

An operator can lend an existing single-node Slurm job to a WebHDP session. The job must belong to the gateway's Unix account, be running on an eligible CPU partition and have at least 16 physical cores, the model's RAM requirement and sufficient remaining time. Register the job through the gateway's authenticated administrator endpoint `POST /api/apps/webhdp/reservations`, supplying its Slurm `job_id` and the invited gateway service account's `owner_username`. The operator then registers the resulting reservation ID and grants the named accounts access in WebHDP's HPC reservation administration.

A grantee can list CPU reservations at `GET /api/v1/hpc-link/reservations?purpose=advisory` and claim one through `POST /api/v1/hpc-link/reservations/<reservation_id>/claim`. For example, an account that owns upload session 71 can claim an E4B reservation with this request body.

```json
{"session_id": 71, "purpose": "advisory", "model_profile": "e4b"}
```

The gateway verifies Slurm's job identity, CPU features, memory and actual physical affinity. WebHDP binds one active run to the granted CPU lease. The run borrows the claim. Releasing it after the run detaches the private workspace and leaves the operator's Slurm job running. Operator registration and claims require a named gateway account. The restricted legacy API key supports ordinary keyed CPU allocations.

## Recover or release a run-owned allocation

An ordinary model run requests its own CPU job when its session has no compatible claim. Existing account and cluster allocation limits also apply to CPU jobs. Each partition attempt uses a durable request ID. The gateway records the Slurm receipt in the private job directory. After a lost submission response, polling recovers the same job. Cancellation fences a delayed submit, and a release acknowledgement or confirmed scheduler absence frees the allocation slot. While confirmation is unavailable, the slot stays occupied and the worker retries cleanup. Inspect the allocation's partition history and scheduler reason in WebHDP when a request outlasts the configured partition wait.

On 30 November 2026, a Draco operator hold on `interactive` reported 32 Slurm CPU TRES and 16 GiB on a Xeon Gold 6248R node. The E4B claim verified 16 distinct physical cores and opened in 8.2 seconds after the job was running. A step executed on the reserved node. Detach left the Slurm job running. The same reservation refused the 40 GiB tier and an incompatible node feature.

The queue service also reconciles advisory leases after a session is deleted, access is revoked, or the feature is switched off. During maintenance it runs this cleanup without dispatching jobs. Disabling HPC-Link still permits cancellation at the originally configured gateway. If the gateway URL has changed or the cancellation response is lost, the allocation remains recorded for retry. A withdrawn model grant preserves the authorized owner's verified local mapping and discards any outstanding proposal response.
