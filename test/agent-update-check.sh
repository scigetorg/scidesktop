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
    */codex/releases/latest) cp codex.json "$2" ;;
    */claude-code-releases/latest) echo 99.0.0 > "$2" ;;
    */manifest.json) cp claude.json "$2" ;;
    */manifests/linux_*.json) cp agy.json "$2" ;;
    https://*/codex-code-mode-host-*.tar.gz) cp host "$2" ;;
    https://*/codex-*.tar.gz|https://*/cli.tar.gz|https://*/claude) cp payload "$2" ;;
    *) exit 1 ;;
esac
SH
chmod +x curl
case "$agent" in
    codex) version="codex-cli 99.0.0" ;;
    claude) version="99.0.0 (Claude Code)" ;;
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
case "$agent" in
    codex)
        for machine in aarch64 x86_64; do cp new "codex-$machine-unknown-linux-musl"; done
        tar -czf payload codex-*-unknown-linux-musl
        printf '#!/bin/bash\necho code-mode host\n' > new-host
        chmod +x new-host
        for machine in aarch64 x86_64; do cp new-host "codex-code-mode-host-$machine-unknown-linux-musl"; done
        tar -czf host codex-code-mode-host-*-unknown-linux-musl
        for name in codex codex-code-mode-host; do
            file=payload
            [[ $name == codex ]] || file=host
            for machine in aarch64 x86_64; do
                jq -n --arg name "$name-$machine-unknown-linux-musl.tar.gz" \
                    --arg digest "sha256:$(sha256sum "$file" | cut -d' ' -f1)" '{$name, $digest}'
            done
        done | jq -s '{tag_name: "rust-v99.0.0", assets: .}' > codex.json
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
        ;;
esac
cp payload good
echo corrupt > payload
if "$agent" update; then echo "accepted a corrupt download" >&2; exit 1; fi
[ "$("$agent" --version)" = "$original" ]
mv good payload
if [[ $agent == codex ]]; then
    cp host good-host
    echo corrupt > host
    if codex update; then echo "accepted a corrupt code-mode host" >&2; exit 1; fi
    [ "$(codex --version)" = "$original" ]
    mv good-host host
    # An upgrade without its code-mode host cannot run tools; update replaces it.
    mkdir -p "$HOME/.local/share/scidesktop/agents"
    install -m 0700 new "$HOME/.local/share/scidesktop/agents/codex"
    [ "$(codex --version)" = "$original" ]
fi
"$agent" update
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
grep -Fxq "Usage: $agent update" usage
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
for change in 0.0.1 99.0.0-beta broken; do
    sed "s/99.0.0/$change/" new > "$candidate"
    [ "$("$agent" --version)" = "$original" ]
done
if [[ $agent != agy ]]; then
    printf '#!/bin/bash\necho 99.0.0\n' > "$candidate"
    [ "$("$agent" --version)" = "$original" ]
fi
