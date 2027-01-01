#!/bin/bash
# Checks .github/scripts/publish-manifests against a registry of its own:
# which tags move when main stays, and when it advances part way through.
#
#   test/publish-manifests-test.sh
#
# Needs Docker with buildx and git. Removes what it starts.
set -euo pipefail
cd "$(dirname "$0")/.."
script="$(pwd)/.github/scripts/publish-manifests"
arches="$(components/target-arch list)"
real_docker="$(command -v docker)"
name="publish-manifests-test-$$"
work="$(mktemp -d)"
cleanup() {
    docker rm --force --volumes "${name}" >/dev/null 2>&1 || true
    docker image ls --format '{{.Repository}}:{{.Tag}}' | grep -F "${name}" | xargs --no-run-if-empty docker image rm >/dev/null 2>&1 || true
    rm -rf "${work}"
}
trap cleanup EXIT

docker run --detach --name "${name}" --publish 127.0.0.1::5000 \
    mirror.gcr.io/library/registry:2@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373 >/dev/null
registry="$(docker port "${name}" 5000/tcp | head -n 1)"
registry="localhost:${registry##*:}"
for _ in $(seq 30); do
    curl --silent --fail "http://${registry}/v2/" >/dev/null && break
    sleep 1
done

printf 'FROM scratch\nCOPY Dockerfile /\n' >"${work}/Dockerfile"
for image in a b; do
    for arch in ${arches}; do
        docker buildx build --builder default --quiet --load --provenance=false --platform "linux/${arch}" \
            --label "test.image=${image}" --tag "${name}:${image}-${arch}" "${work}" >/dev/null
    done
done

# A stand-in docker that moves main forward once, after the first command
# whose arguments contain ADVANCE_AFTER.
mkdir "${work}/bin"
cat >"${work}/bin/docker" <<SHIM
#!/bin/bash
if [ -n "\${BAD_ALIAS_DIGEST:-}" ] && [[ "\$*" == *"imagetools inspect"*"/old:"* ]]; then
    echo '"sha256:0"'
    exit
fi
if [ -n "\${FAIL_ONCE_MATCH:-}" ] && [[ "\$*" == *"\${FAIL_ONCE_MATCH}"* ]]; then
    count=0
    [ -f "\${FAIL_COUNT_FILE}" ] && count="\$(cat "\${FAIL_COUNT_FILE}")"
    count=\$((count + 1))
    echo "\${count}" >"\${FAIL_COUNT_FILE}"
    if [ "\${count}" -le "\${FAIL_TIMES:-1}" ]; then
        echo "\${FAIL_MSG:-503 Service Unavailable}" >&2
        exit 1
    fi
fi
"${real_docker}" "\$@" || exit
if [ -n "\${ADVANCE_AFTER:-}" ] && [[ "\$*" == *"\${ADVANCE_AFTER}"* ]] && [ ! -e "\${CASE_DIR}/advanced" ]; then
    touch "\${CASE_DIR}/advanced"
    next="\$(git -C "\${CASE_DIR}/repo" commit-tree -p HEAD -m next 'HEAD^{tree}')"
    git -C "\${CASE_DIR}/repo" push --quiet origin "\${next}:refs/heads/main"
fi
SHIM
chmod +x "${work}/bin/docker"

# holds <image>:<tag>: sorted child manifest digests in the index, "none" when
# the tag is genuinely absent (MANIFEST_UNKNOWN/NAME_UNKNOWN/not found/404), or
# "ERROR" on any other lookup or parse failure so a broken registry never
# satisfies a negative assertion.
holds() {
    local out_file err_file rc found
    out_file="$(mktemp)"
    err_file="$(mktemp)"
    set +e
    docker buildx imagetools inspect --raw "${registry}/${name}/$1" >"${out_file}" 2>"${err_file}"
    rc=$?
    set -e
    if [ "${rc}" -ne 0 ]; then
        if grep -Eiq 'MANIFEST_UNKNOWN|NAME_UNKNOWN|manifest unknown|repository name not known|status code 404|HTTP/[0-9.]+ 404|: not found$' "${err_file}"; then
            rm -f "${out_file}" "${err_file}"
            echo "none"
            return 0
        fi
        echo "publish-manifests-test: unexpected imagetools inspect failure for ${registry}/${name}/$1:" >&2
        cat "${err_file}" >&2
        rm -f "${out_file}" "${err_file}"
        echo "ERROR"
        return 0
    fi
    if ! found="$(python3 - "${out_file}" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    doc = json.load(fh)
digests = sorted(m["digest"] for m in doc["manifests"])
print(" ".join(digests))
PY
    )"; then
        echo "publish-manifests-test: failed to parse manifest index for ${registry}/${name}/$1" >&2
        rm -f "${out_file}" "${err_file}"
        echo "ERROR"
        return 0
    fi
    rm -f "${out_file}" "${err_file}"
    echo "${found:-ERROR}"
}

# publish <case> [<advance after>]: a repository whose commit is the head of
# its origin's main, published as that commit for the images <case>/a and
# <case>/b, and a also under its former name <case>/old. Each case has its own
# images, so no case sees another's tags.
# Sets short_sha and date.
publish() {
    local dir="${work}/$1" sha image arch
    for image in a b; do
        for arch in ${arches}; do
            # One candidate per image and architecture, as the build jobs push them.
            docker tag "${name}:${image}-${arch}" "${registry}/${name}/$1/${image}:run-${arch}"
            docker push --quiet "${registry}/${name}/$1/${image}:run-${arch}" >/dev/null
        done
    done
    mkdir -p "${dir}/repo/.github/scripts" "${dir}/repo/components"
    cp "${script}" "${dir}/repo/.github/scripts/"
    cp components/target-arch "${dir}/repo/components/"
    git init --quiet --bare "${dir}/origin.git"
    git -C "${dir}/repo" init --quiet --initial-branch main
    git -C "${dir}/repo" add .
    git -C "${dir}/repo" -c user.name=test -c user.email=test@example.org commit --quiet -m "$1"
    git -C "${dir}/repo" remote add origin "${dir}/origin.git"
    git -C "${dir}/repo" push --quiet origin main
    sha="$(git -C "${dir}/repo" rev-parse HEAD)"
    short_sha="$(printf '%.7s' "${sha}")"
    date="$(TZ=UTC git -C "${dir}/repo" show --no-patch --date=format-local:%Y-%m-%d --format=%cd HEAD)"
    PATH="${work}/bin:${PATH}" CASE_DIR="${dir}" ADVANCE_AFTER="${2:-}" GITHUB_SHA="${sha}" \
        PUBLISH_RETRY_DELAYS="1" \
        PUBLISH_DIGESTS_OUT="${dir}/digests.json" PUBLISH_ALIASES="$1/old=$1/a" \
        GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.org GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.org \
        "${dir}/repo/.github/scripts/publish-manifests" "${registry}/${name}" run "$1/a" "$1/b" || return $?
    python3 - "${dir}/digests.json" "${registry}/${name}/$1" "${short_sha}" ${arches} <<'PY'
import json, subprocess, sys
path, repo, tag, *arches = sys.argv[1:]
data = json.load(open(path))
case = repo.rsplit("/", 1)[1]
assert set(data) == {f"{case}/{name}" for name in ("a", "b", "old")}, data
assert data[f"{case}/old"] == data[f"{case}/a"], data
for name in ("a", "b"):
    image = f"{repo}/{name}"
    def inspect(ref, fmt):
        return json.loads(subprocess.check_output(["docker", "buildx", "imagetools", "inspect", ref, "--format", fmt]))
    manifest = inspect(f"{image}:{tag}", "{{json .Manifest}}")
    assert data[f"{case}/{name}"] == manifest["digest"], (data, manifest)
    children = sorted((m["platform"]["architecture"], m["digest"]) for m in manifest["manifests"])
    expected = sorted((arch, inspect(f"{image}:run-{arch}", "{{json .Manifest.Digest}}")) for arch in arches)
    assert children == expected, (image, children, expected)
PY
}

# digest <image>:<tag>: the digest a pull of that tag resolves to.
digest() {
    docker buildx imagetools inspect "${registry}/${name}/$1" --format '{{json .Manifest.Digest}}'
}

failed=0
# expect <what> <tag> <tag it must equal, or none>
expect() {
    local got want=none
    [ "$3" = none ] || want="$(holds "$3")"
    got="$(holds "$2")"
    if [ "${got}" != ERROR ] && [ "${want}" != ERROR ] && [ "${got}" = "${want}" ] \
        && { [ "$3" = none ] || [ "${want}" != none ]; }; then
        echo "ok: $1"
    else
        echo "FAIL: $1 ($2 holds ${got}, expected ${want})" >&2
        failed=1
    fi
}

publish joining "imagetools inspect"
expect "main advanced while the images were joined: a's old name has its short SHA" "joining/old:${short_sha}" "joining/a:${short_sha}"
expect "main advanced while the images were joined: old:latest stays" "joining/old:latest" none
expect "main advanced while the images were joined: a:latest stays" "joining/a:latest" none
expect "main advanced while the images were joined: b:latest stays" "joining/b:latest" none
expect "main advanced while the images were joined: a:${date} stays" "joining/a:${date}" none

publish tagging "tagging/a:latest"
expect "main advanced after a's rolling tags moved: a:latest moved" "tagging/a:latest" "tagging/a:${short_sha}"
expect "main advanced after a's rolling tags moved: b:latest stays" "tagging/b:latest" none

publish steady
expect "main stayed: a:latest moved" "steady/a:latest" "steady/a:${short_sha}"
expect "main stayed: b:latest moved" "steady/b:latest" "steady/b:${short_sha}"
expect "main stayed: b:${date} moved" "steady/b:${date}" "steady/b:${short_sha}"
expect "main stayed: old:latest moved with a" "steady/old:latest" "steady/a:${short_sha}"
expect "main stayed: old:${date} moved with a" "steady/old:${date}" "steady/a:${short_sha}"
if [ "$(digest "steady/old:latest")" = "$(digest "steady/a:latest")" ]; then
    echo "ok: the old name serves the digest of a"
else
    echo "FAIL: steady/old:latest and steady/a:latest differ in digest" >&2
    failed=1
fi

# Transient registry errors during rolling-tag updates retry and succeed.
fail_file="${work}/transient_count"
FAIL_ONCE_MATCH="transient/b:latest" FAIL_MSG="503 Service Unavailable" FAIL_TIMES=1 FAIL_COUNT_FILE="${fail_file}" \
    publish transient
expect "transient 503 retried: b:latest moved" "transient/b:latest" "transient/b:${short_sha}"
if [ "$(cat "${fail_file}")" -eq 2 ]; then
    echo "ok: transient 503 triggered exactly one retry"
else
    echo "FAIL: expected 2 calls for transient 503 retry, got $(cat "${fail_file}")" >&2
    failed=1
fi

# Auth errors fail fast without retrying.
auth_file="${work}/auth_count"
if FAIL_ONCE_MATCH="authfail/a:" FAIL_MSG="UNAUTHORIZED: authentication required" FAIL_TIMES=3 FAIL_COUNT_FILE="${auth_file}" \
    publish authfail >"${work}/authfail.log" 2>&1; then
    echo "FAIL: auth error should have failed" >&2
    failed=1
elif [ "$(cat "${auth_file}")" -eq 1 ]; then
    echo "ok: auth error failed fast without retrying"
else
    echo "FAIL: auth error retried ($(cat "${auth_file}") calls)" >&2
    failed=1
fi

# An alias with another digest stops the run before any rolling tag moves.
if BAD_ALIAS_DIGEST=1 publish mismatch >"${work}/mismatch.log" 2>&1; then
    echo "FAIL: an alias with another digest was accepted" >&2
    failed=1
elif grep -q '^publish-manifests: .*/old:.* is "sha256:0", not sha256:' "${work}/mismatch.log"; then
    echo "ok: an alias with another digest is refused"
else
    cat "${work}/mismatch.log" >&2
    failed=1
fi
expect "the alias has another digest: a was joined before the alias check" "mismatch/a:${short_sha}" "mismatch/old:${short_sha}"
expect "the alias has another digest: a:latest stays" "mismatch/a:latest" none

# A bad alias stops the run before anything is published.
for alias in a=b old=missing =a "old=a old=b"; do
    rc=0
    PUBLISH_ALIASES="${alias}" GITHUB_SHA="$(git -C "${work}/steady/repo" rev-parse HEAD)" \
        "${work}/steady/repo/.github/scripts/publish-manifests" "${registry}/${name}" run a b 2>"${work}/alias.log" || rc=$?
    if [ "${rc}" -ne 2 ] || ! grep -q 'must be <unused name>=<image being published>' "${work}/alias.log"; then
        echo "FAIL: PUBLISH_ALIASES=${alias} returned ${rc}" >&2
        cat "${work}/alias.log" >&2
        failed=1
    else
        echo "ok: PUBLISH_ALIASES=${alias} is refused"
    fi
done

exit "${failed}"
