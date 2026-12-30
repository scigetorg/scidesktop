#!/bin/bash
# Exercise the installed launcher without downloading anything. Only curl is
# replaced; the release parsing, integrity checks, unpacking and exec are real.
set -euo pipefail
agent=$1
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export HOME="$work/home" PATH="$work:$PATH"
mkdir -p "$HOME"
cd "$work"
original=$("$agent" --version)
cat > curl <<'SH'
#!/bin/bash
set -eu
while [[ $1 != -o ]]; do shift; done
case "$3" in
    */codex-*.tgz|*/cli-linux-*.tgz|https://*/cli.tar.gz|https://*/claude) cp payload "$2" ;;
    */@openai/codex) cp releases.json "$2" ;;
    */@openai/codex/latest|*/@openai/codex/*-linux-*) cp codex.json "$2" ;;
    */@opencode/cli-linux-*/latest) cp opencode.json "$2" ;;
    */claude-code-releases/stable) test -e claude.json; echo 99.0.0 > "$2" ;;
    */manifest.json) cp claude.json "$2" ;;
    */manifests/linux_*.json) cp agy.json "$2" ;;
    *) exit 1 ;;
esac
SH
chmod +x curl
case "$agent" in
    codex) version="codex-cli 99.0.0" ;;
    claude) version="99.0.0 (Claude Code)" ;;
    opencode) version="opencode v99.0.0" ;;
    agy) version="99.0.0" ;;
esac
cat > new <<SH
#!/bin/bash
if [[ $agent == agy && \$AGY_CLI_DISABLE_AUTO_UPDATE != 1 ]]; then exit 1; fi
if [[ \$1 == --version ]]; then
    # An agent may leave a helper running, which must not hold the update lock.
    sleep 3 </dev/null >/dev/null 2>&1 &
    echo '$version'
else echo "new \$*"; cat; fi
SH
# npm's metadata for the package in "payload".
npm_metadata() {
    jq -n --arg version "$1" --arg hash "$(openssl dgst -sha512 -binary payload | base64 -w0)" \
        '{$version, dist: {integrity: "sha512-\($hash)"}}'
}
# A Codex package for both architectures, holding release $1.
codex_package() {
    local machine
    rm -rf package
    for machine in aarch64 x86_64; do
        mkdir -p "package/vendor/$machine-unknown-linux-musl/bin"
        sed "s/99.0.0/$1/" new > "package/vendor/$machine-unknown-linux-musl/bin/codex"
        cp new-host "package/vendor/$machine-unknown-linux-musl/bin/codex-code-mode-host"
    done
    chmod -R +x package
    tar -czf payload package
    npm_metadata "$1" > codex.json
}
case "$agent" in
    codex)
        printf '#!/bin/bash\necho code-mode host\n' > new-host
        codex_package 99.0.0
        ;;
    opencode)
        mkdir -p package/bin
        cp new package/bin/opencode
        tar -czf payload package
        npm_metadata 99.0.0 > opencode.json
        ;;
    claude)
        cp new payload
        hash=$(sha256sum payload | cut -d' ' -f1)
        printf '{"platforms":{"linux-x64":{"checksum":"%s"},"linux-arm64":{"checksum":"%s"}}}' "$hash" "$hash" > claude.json
        ;;
    agy)
        cp new antigravity
        tar -czf payload antigravity
        hash=$(sha512sum payload | cut -d' ' -f1)
        printf '{"version":"99.0.0","url":"https://storage.googleapis.com/antigravity-public/antigravity-cli/test/cli.tar.gz","sha512":"%s"}' "$hash" > agy.json
        # Reject dot-segment traversal out of the antigravity-cli GCS prefix.
        printf '{"version":"99.0.0","url":"https://storage.googleapis.com/antigravity-public/antigravity-cli/../../other-bucket/cli.tar.gz","sha512":"%s"}' "$hash" > agy-traversal.json
        mv agy.json agy.good.json
        mv agy-traversal.json agy.json
        if "$agent" update >/dev/null 2>&1; then echo "accepted GCS traversal URL" >&2; exit 1; fi
        mv agy.good.json agy.json
        ;;
esac
cp payload good
echo corrupt > payload
if "$agent" update; then echo "accepted a corrupt download" >&2; exit 1; fi
[ "$("$agent" --version)" = "$original" ]
mv good payload
# A sound release that is not the one the vendor announced.
metadata=$agent.json
cp "$metadata" announced
perl -pi -e 's/(sha512-|"checksum":"|"sha512":")(.)/$1 . ($2 eq "a" ? "b" : "a")/ge' "$metadata"
if cmp -s "$metadata" announced; then echo "the digest was not changed" >&2; exit 1; fi
if "$agent" update; then echo "accepted a release with another digest" >&2; exit 1; fi
[ "$("$agent" --version)" = "$original" ]
mv announced "$metadata"
rm "$HOME/.local/share/scidesktop/agents/.refused-$agent"
if [[ $agent == codex ]]; then
    # An upgrade without its code-mode host cannot run tools; update replaces it.
    mkdir -p "$HOME/.local/share/scidesktop/agents"
    install -m 0700 new "$HOME/.local/share/scidesktop/agents/codex"
    [ "$(codex --version)" = "$original" ]
fi
# What an update killed with its container left is removed.
mkdir -p "$HOME/.local/share/scidesktop/agents/.update-$agent.aaaaaaaa"
"$agent" update
test ! -e "$HOME/.local/share/scidesktop/agents/.update-$agent.aaaaaaaa"
[ "$("$agent" --version)" = "$version" ]
[ "$(echo hello | "$agent" serve --test)" = $'new serve --test\nhello' ]
# A second update must succeed without trying to fetch the archive again.
mv payload unavailable
[ "$("$agent" update)" = "$agent 99.0.0 is up to date." ]
exec 8> "$HOME/.local/share/scidesktop/agents/.update-$agent.lock"
flock 8
if "$agent" update 2>busy; then echo "ignored a running update" >&2; exit 1; fi
grep -Fxq "Another $agent update is running." busy
exec 8>&-
if "$agent" update --force </dev/null 2>usage; then echo "forwarded update flags" >&2; exit 1; fi
grep -Fxq "Usage: $agent update [--automatic|--remove]" usage
candidate="$HOME/.local/share/scidesktop/agents/$agent"
if [[ $agent == codex ]]; then
    # Codex runs the code-mode host found beside its resolved executable.
    host="$(dirname "$(readlink -f "$candidate")")/codex-code-mode-host"
    cmp "$host" new-host
    test -x "$host"
    mv unavailable payload
    agents=$(dirname "$candidate")
    # Reinstalling after a rollback leaves the directory a session may still run.
    running=$(dirname "$(readlink -f "$candidate")")
    rm "$candidate"
    codex update
    test -x "$running/codex"
    [ "$(codex --version)" = "$version" ]
    # Overlapping updates keep the release they replace and remove older ones,
    # and one that cannot be removed does not fail the update.
    rm -rf "$agents"/codex*
    mkdir "$agents/codex-1.0.0.aaaaaaaa" "$agents/codex-2.0.0.bbbbbbbb" "$agents/codex-98.0.0.cccccccc"
    touch "$agents/codex-2.0.0.bbbbbbbb/file"
    chmod 500 "$agents/codex-2.0.0.bbbbbbbb"
    sed 's/99.0.0/98.0.0/' new > "$agents/codex-98.0.0.cccccccc/codex"
    cp new-host "$agents/codex-98.0.0.cccccccc/codex-code-mode-host"
    chmod +x "$agents/codex-98.0.0.cccccccc/codex"
    ln -s codex-98.0.0.cccccccc/codex "$candidate"
    updates=()
    for delay in 0 0.05 0.1 0.2; do
        { sleep "$delay"; codex update; } > "update-$delay" 2>&1 &
        updates+=($!)
    done
    for update in "${updates[@]}"; do wait "$update" || true; done
    cat update-*
    [ "$(cat update-* | grep -c '^Installed codex')" = 1 ]
    if grep "previous version is unchanged" update-*; then exit 1; fi
    chmod 700 "$agents/codex-2.0.0.bbbbbbbb"
    [ "$("$agents/codex-98.0.0.cccccccc/codex" --version)" = "codex-cli 98.0.0" ]
    test ! -e "$agents/codex-1.0.0.aaaaaaaa"
    [ "$(codex --version)" = "$version" ]
fi
[[ $agent == codex ]] || mv unavailable payload
for change in 0.0.1 99.0.0-beta broken; do
    sed "s/99.0.0/$change/" new > "$candidate"
    [ "$("$agent" --version)" = "$original" ]
done
if [[ $agent != agy ]]; then
    printf '#!/bin/bash\necho 99.0.0\n' > "$candidate"
    [ "$("$agent" --version)" = "$original" ]
fi

# The background update at a session's start (antigravity-acp has no worker of
# its own). Every other agent's download fails here, and must not stop it.
[[ $agent != agy ]] || exit 0
worker=/opt/coding-agents/libexec/update-agents
agents=$(dirname "$candidate")
rm -rf "$candidate"
touch "$agents/no-automatic-updates"
"$worker" 0
[ "$("$agent" --version)" = "$original" ]
rm "$agents/no-automatic-updates"
if [[ $agent == codex ]]; then
    # The newest Codex is outside the range that codex-acp accepts.
    minor=${original#codex-cli }
    minor=${minor%.*}
    codex_package "$minor.9999"
    version="codex-cli $minor.9999"
    jq -n --arg minor "$minor" '{versions: ({} | .["\($minor).9998"] = {} | .["\($minor).9999"] = {} |
        .["\($minor).10000-alpha.1"] = {} | .["99.0.0"] = {})}' > releases.json
fi
worker_refuses() {
    "$worker" 0
    grep "^No automatic $agent update: $1" "$agents/update.log"
    [ "$("$agent" --version)" = "$original" ]
    rm "$2"
}
# Too little space, a home that does not say, and one without locks.
printf '#!/bin/bash\necho Avail; echo " 100"\n' > "$work/df"
chmod +x df
worker_refuses "100 MiB free" df
printf '#!/bin/bash\necho Avail\n' > "$work/df"
chmod +x df
worker_refuses "Avail MiB free" df
printf '#!/bin/bash\nexit 1\n' > flock
chmod +x flock
worker_refuses "this home does not support locks" flock
"$worker" 0
cat "$agents/update.log"
[ "$("$agent" --version)" = "$version" ]
[ "$(grep -c "was not updated.$" "$agents/update.log")" = 2 ]

# A checked release starts without another check of its version.
cat > slow-timeout <<'SH'
#!/bin/bash
echo "checked again" >&2
exit 124
SH
chmod +x slow-timeout
mv slow-timeout timeout
[ "$("$agent" --version)" = "$version" ]
rm timeout
# A copy from a machine of another architecture is replaced, even when
# emulation can run it.
sed -i -E 's/^([^ ]+) [^ ]+/\1 other/' "$agents/.verified-$agent"
[ "$("$agent" --version)" = "$original" ]
"$worker" 0
[ "$("$agent" --version)" = "$version" ]
# A release that fails its check is not downloaded again for a day.
rm -rf "$candidate" "$agents/.verified-$agent"
cp "$metadata" announced
perl -pi -e 's/(sha512-|"checksum":"|"sha512":")(.)/$1 . ($2 eq "a" ? "b" : "a")/ge' "$metadata"
"$worker" 0
grep -q "^Could not verify or install the $agent" "$agents/update.log"
worker_refuses "[0-9.]* failed its check" announced
touch -d "2 days ago" "$agents/.refused-$agent"
"$worker" 0
grep -q "^Could not verify or install the $agent" "$agents/update.log"
# A copy that does not answer may belong to another session: it stays.
rm "$agents/.refused-$agent"
if [[ $agent == claude ]]; then
    cp curl curl.new
    sed -i 's/echo 99.0.0 >/echo 0.0.2 >/' curl
    printf '#!/bin/bash\nexit 1\n' > "$candidate"
    chmod +x "$candidate"
    claude update
    test -e "$candidate"
    # The image has caught up with a copy that does.
    sed "s/99.0.0/0.0.1/" new > "$candidate"
    chmod +x "$candidate"
    claude update
    test ! -e "$candidate"
    mv curl.new curl
fi
# Copies that an administrator recalls.
sed "s/99.0.0/0.0.1/" new > "$candidate"
chmod +x "$candidate"
mkdir -p "$agents/codex-0.0.1.aaaaaaaa"
exec 8> "$agents/.update-$agent.lock"
flock 8
"$worker" --remove
test -e "$candidate"
exec 8>&-
sed "s/99.0.0/999.0.0/" new > "$candidate"
if [[ $agent == codex ]]; then
    mv "$candidate" "$agents/codex-0.0.1.aaaaaaaa/codex"
    chmod +x "$agents/codex-0.0.1.aaaaaaaa/codex"
    install -m 0755 new-host "$agents/codex-0.0.1.aaaaaaaa/codex-code-mode-host"
    ln -s codex-0.0.1.aaaaaaaa/codex "$candidate"
fi
[ "$("$agent" --version)" != "$original" ]
[ "$(SCIDESKTOP_AGENT_UPDATES=image "$agent" --version)" = "$original" ]
if SCIDESKTOP_AGENT_UPDATES=image "$agent" update; then echo "updated a recalled agent" >&2; exit 1; fi
"$worker" --remove
[ "$(find "$agents" -mindepth 1 ! -name ".*")" = "$agents/update.log" ]
[ "$("$agent" --version)" = "$original" ]
