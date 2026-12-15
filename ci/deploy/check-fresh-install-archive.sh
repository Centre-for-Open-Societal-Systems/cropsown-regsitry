#!/usr/bin/env bash
# Offline check of the archive step in ci/deploy/fresh-install-crop-dev.sh. kubectl, helm, ssh and the
# PostgreSQL tools are stubs, so nothing touches a cluster. It checks that the ID-generator database is
# read from the release's Deployment (or taken from IDGEN_DB), that the script stops before the Job
# when no name is known, and that the Job finds both databases before it dumps either one and says
# which is missing.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
script=$PWD/ci/deploy/fresh-install-crop-dev.sh
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
mkdir "$dir/bin"
for tool in helm ssh python3 pg_restore; do printf '#!/usr/bin/env bash\nexit 0\n' > "$dir/bin/$tool"; done
cat > "$dir/bin/kubectl" <<'STUB'
#!/usr/bin/env bash
case "$1" in
  get) if [[ "$2" == deployment ]]; then [[ -n "${STUB_DEPLOYMENT_DB:-}" ]] && printf '%s' "$STUB_DEPLOYMENT_DB"; fi ;;
  apply) cat > "$STUB_DIR/job.yaml" ;;
  wait) exit 99 ;; # the archive Job is never run here; the script stops after applying it
esac
exit 0
STUB
cat > "$dir/bin/psql" <<'STUB'
#!/usr/bin/env bash
for db in $STUB_DATABASES; do
  if [[ "$*" == *"datname = '$db'"* ]]; then echo 1; fi
done
exit 0
STUB
printf '#!/usr/bin/env bash\necho "$*" >> "$STUB_DIR/dumps"; touch "${@: -1}"\n' > "$dir/bin/pg_dump"
chmod +x "$dir"/bin/*
export PGHOST=postgres.test STUB_DIR=$dir PATH="$dir/bin:$PATH" KUBECONFIG=unused AWS_ACCOUNT_ID=000000000000 BACKUP_SSH_KEY=unused

fail() { echo "FAIL: $*" >&2; exit 1; }

# Runs the install script up to the Job, leaving the applied manifest in $dir/job.yaml.
apply_job() {
  rm -f "$dir/job.yaml" "$dir/dumps"
  bash "$script" test-tag > "$dir/out" 2>&1 || true
}
# Runs the script the Job would run, against the databases in STUB_DATABASES.
run_job() {
  local pod=$dir/pod
  rm -rf "$pod" "$dir/dumps"
  mkdir "$pod"
  touch "$pod/DONE"
  sed -n '/^ *- |$/,$p' "$dir/job.yaml" | sed 1d | sed -e 's/^ \{14\}//' -e "s#^cd /tmp#cd $pod#" > "$dir/job.sh"
  bash "$dir/job.sh" > "$dir/job.out" 2>&1
}

# The name comes from the Deployment.
export STUB_DEPLOYMENT_DB=cropsown_registry_idgen
apply_job
grep -q 'value: "cropsown_registry_idgen"' "$dir/job.yaml" || fail 'IDGEN_DB was not read from the Deployment'
! grep -q cropsown_registry_idgenerator "$dir/job.yaml" || fail 'a stale database name is back'

# IDGEN_DB overrides the Deployment, and REGISTRY_DB can be overridden too.
IDGEN_DB=other_idgen REGISTRY_DB=other_registry apply_job
grep -q 'value: "other_idgen"' "$dir/job.yaml" || fail 'IDGEN_DB override ignored'
grep -q 'value: "other_registry"' "$dir/job.yaml" || fail 'REGISTRY_DB override ignored'

# No name anywhere: stop before the Job, say what to set.
STUB_DEPLOYMENT_DB= apply_job
[[ ! -e "$dir/job.yaml" ]] || fail 'a Job was applied without an ID-generator database name'
grep -q 'Set IDGEN_DB' "$dir/out" || fail 'no clear message when the name is unknown'

# Both databases exist: both are dumped.
apply_job
REGISTRY_DB=cropsown_registry IDGEN_DB=cropsown_registry_idgen STUB_DATABASES='cropsown_registry cropsown_registry_idgen' run_job || { cat "$dir/job.out" >&2; fail 'the Job failed with both databases present'; }
[[ $(grep -c . "$dir/dumps") -eq 2 ]] || fail 'both databases should be dumped'

# One missing: nothing is dumped and the message names it.
for missing in cropsown_registry cropsown_registry_idgen; do
  present=cropsown_registry
  [[ $missing == cropsown_registry ]] && present=cropsown_registry_idgen
  if REGISTRY_DB=cropsown_registry IDGEN_DB=cropsown_registry_idgen STUB_DATABASES=$present run_job; then
    fail "the Job should fail when $missing is missing"
  fi
  [[ ! -e "$dir/dumps" ]] || fail "$missing missing: a database was dumped anyway"
  grep -q "Database $missing does not exist" "$dir/job.out" || fail "no clear message for missing $missing"
done
echo 'fresh-install archive checks passed'
