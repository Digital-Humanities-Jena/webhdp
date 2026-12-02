#!/usr/bin/env bash
# Render the release profiles with the public example configuration.
set -euo pipefail

root_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
project_dir="$(mktemp -d)"
trap 'rm -rf -- "$project_dir"' EXIT
for profile in docker-compose{,.prod,.local,.offline,.plesk,.model-publication,.edm-validator,.hpc,.webhdp-link}.yml; do
  cp "$root_dir/$profile" "$project_dir/"
done
cp "$root_dir/hpc-link/docker-compose.deploy.yml" "$project_dir/gateway.yml"
cp "$root_dir/.env.example" "$project_dir/.env"
cat >> "$project_dir/.env" <<'ENV'

WEBHDP_INSTANCE_PATH=./instance
WEBHDP_LINK_PUBLIC_BASE_URL=https://webhdp.example.invalid
FRONTEND_URL=https://webhdp.example.invalid
WEBHDP_LINK_HPC_WAIT_SECONDS=2400
HPC_LINK_PARTITION_ATTEMPT_TIMEOUT_SECONDS=1200
WEBHDP_LINK_STOP_GRACE_SECONDS=7200
ENV
cd "$project_dir"
clean_env=(env -i "PATH=$PATH" "HOME=$HOME" "COMPOSE_PROJECT_NAME=release-check")

render() {
  "${clean_env[@]}" docker compose "$@" config --quiet
}

render -f docker-compose.yml
render -f docker-compose.prod.yml
render -f docker-compose.prod.yml -f docker-compose.model-publication.yml
render -f docker-compose.yml -f docker-compose.edm-validator.yml
"${clean_env[@]}" LOCAL_EDM_VALIDATOR_URL=http://local-edm-validator:8080 docker compose \
  -f docker-compose.prod.yml -f docker-compose.model-publication.yml -f docker-compose.edm-validator.yml config --quiet
render -f docker-compose.yml -f docker-compose.hpc.yml
render -f docker-compose.prod.yml -f docker-compose.webhdp-link.yml

"${clean_env[@]}" python3 "$root_dir/scripts/check_advisory_compose.py" -f docker-compose.prod.yml
reviewed_image=example.invalid/webhdp/backend:release-check
"${clean_env[@]}" WEBHDP_BACKEND_IMAGE="$reviewed_image" python3 "$root_dir/scripts/check_advisory_compose.py" \
  -f docker-compose.yml -f docker-compose.plesk.yml --backend-image "$reviewed_image"


# The gateway requires authentication settings to render. Use throwaway values
# for interpolation; neither Compose check starts a gateway or contacts a cluster.
fixture_value="$(python3 -c 'from secrets import token_urlsafe; print(token_urlsafe(32))')"
gateway_env=(VPN_SERVER=vpn.example.invalid VPN_USER=fixture HPC_HOST=cluster.example.invalid HPC_USER=fixture
             "AUTH_TOKEN_SECRET=$fixture_value" "ADMIN_PASSWORD=$fixture_value")
gateway_ref=example.invalid/webhdp/gateway:release-check
for selection in "" "$gateway_ref"; do
  images="$("${clean_env[@]}" "${gateway_env[@]}" HPC_LINK_IMAGE="$selection" docker compose -f gateway.yml config --images)"
  if ! grep -Fqx "${selection:-release-check-app-core}" <<< "$images"; then
    echo "Gateway Compose image selection differs from the release configuration." >&2
    exit 1
  fi
done

# Exercise the exact first-run commands without inheriting operator overrides.
for mode in connected offline; do
  (
    mkdir -p "$mode/scripts"
    cp docker-compose{.prod,.local,.offline}.yml "$mode/"
    cp "$root_dir/scripts/init_local_compose.py" "$mode/scripts/"
    cp "$root_dir/version.json" "$mode/"
    cd "$mode"
    args=(--port 18080)
    if [[ "$mode" == offline ]]; then
      args+=(--offline --image-tag rehearsal)
    fi
    "${clean_env[@]}" python3 scripts/init_local_compose.py "${args[@]}" >/dev/null
    "${clean_env[@]}" docker compose config --format json | python3 -c '
import json, sys
config = json.load(sys.stdin)
services = config["services"]
offline = sys.argv[1] == "offline"
assert set(services) == {"backend", "frontend", "worker", "hpc-queue", "redis"}
assert bool(config["networks"]["hdp-network"].get("internal")) == offline
assert services["frontend"]["ports"][0]["host_ip"] == "127.0.0.1"
assert str(services["frontend"]["ports"][0]["published"]) == "18080"
assert all(m["type"] == "volume" for svc in services.values() for m in svc.get("volumes", []))
assert services["backend"]["environment"]["WEBHDP_ADVISORY_ENABLED"] == "false"
assert ("local-browser" in services["frontend"]["networks"]) == offline
if offline:
    assert all(svc.get("platform") == "linux/amd64" for svc in services.values())
    assert services["redis"]["image"] == "webhdp-redis:rehearsal"
else:
    assert all("platform" not in svc for svc in services.values())
    assert "@sha256:" in services["redis"]["image"]
' "$mode"
    "${clean_env[@]}" python3 "$root_dir/scripts/check_advisory_compose.py"
  )
done
