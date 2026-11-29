#!/bin/bash
# The JRE trust store follows update-ca-certificates: runs on the OS layer as
# root, offline, with a local TLS server signed by a test CA.
set -euo pipefail
work="$(mktemp -d)"
cd "${work}"
local_dir=/usr/local/share/ca-certificates
local_ca="${local_dir}/scidesktop-test-ca.crt"
unmanaged=/etc/ssl/certs/scidesktop-test-unmanaged.pem

fail() { echo "workflow-engines CA test: $*" >&2; exit 1; }
fp_of() { openssl x509 -noout -fingerprint -sha256 -in "$1" | sed 's/.*=//; s/://g' | tr 'A-F' 'a-f'; }
# The SHA-256 fingerprints Java trusts, and those the system bundle holds.
store_fps() {
    keytool -list -cacerts </dev/null 2>/dev/null \
        | sed -n 's/^Certificate fingerprint (SHA-256): //p' | tr -d : | tr 'A-F' 'a-f' | sort -u
}
bundle_fps() {
    local d
    d="$(mktemp -d)"
    awk -v d="${d}" '/-----BEGIN CERTIFICATE-----/ { n++; f = sprintf("%s/%05d.pem", d, n) } f { print > f }' \
        /etc/ssl/certs/ca-certificates.crt
    for c in "${d}"/*.pem; do fp_of "${c}"; done | sort -u
    rm -rf "${d}"
}
# Java trusts exactly the system's roots.
matches_system() {
    [ "$(store_fps)" = "$(bundle_fps)" ] || fail "Java's trust store differs from the system bundle ($1)"
}
trusts() { store_fps | grep -qx "$(fp_of "$1")"; }
has_alias() { keytool -list -cacerts -alias "$1" </dev/null >/dev/null 2>&1; }
update() { update-ca-certificates "$@" >/dev/null 2>&1; }
new_ca() {
    openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$1" -keyout "$1.key" -out "$1.crt" \
        -addext basicConstraints=critical,CA:true -addext keyUsage=keyCertSign 2>/dev/null
}
# A TLS server on a free loopback port with a certificate signed by CA $1.
serve() {
    openssl req -newkey rsa:2048 -nodes -subj /CN=localhost -keyout srv.key -out srv.csr 2>/dev/null
    openssl x509 -req -in srv.csr -CA "$1.crt" -CAkey "$1.key" -CAcreateserial -days 2 -out srv.crt \
        -extfile <(printf 'subjectAltName=DNS:localhost\n') 2>/dev/null
    [ -z "${server:-}" ] || kill "${server}" 2>/dev/null || true
    for _ in 1 2 3 4 5; do
        port="$(shuf -i 20000-39999 -n 1)"
        openssl s_server -quiet -accept "127.0.0.1:${port}" -cert srv.crt -key srv.key -www >/dev/null 2>&1 &
        server=$!
        for _ in $(seq 1 50); do
            kill -0 "${server}" 2>/dev/null || break
            if (: <>"/dev/tcp/127.0.0.1/${port}") 2>/dev/null; then return 0; fi
            sleep 0.1
        done
        kill "${server}" 2>/dev/null || true
    done
    fail "no TLS server started"
}
# HTTPS through Java's default trust store, read as the JVM reads it:
# Nextflow's Groovy.
https() {
    printf "try { new URL('https://localhost:%s/').text; println 'HTTPS-OK' } catch (e) { println \"HTTPS-FAIL \${e}\" }\n" \
        "${port}" > probe.nf
    NXF_OFFLINE=true NXF_HOME="${work}/nxf" nextflow -q run probe.nf 2>&1 | grep -m1 -o 'HTTPS-.*' || true
}
https_ok() { local r; r="$(https)"; [ "${r}" = HTTPS-OK ] || fail "HTTPS failed ($1): ${r}"; }
https_untrusted() {
    local r
    r="$(https)"
    grep -q '^HTTPS-FAIL.*PKIX path building failed' <<<"${r}" || fail "HTTPS was not refused as untrusted ($1): ${r}"
}
trap '[ -z "${server:-}" ] || kill "${server}" 2>/dev/null; rm -rf "${local_ca}" "${local_dir}/scidesktop-test-"* "${unmanaged}"' EXIT

# The shipped store holds the system CAs, readable without a password.
matches_system shipped
[ "$(store_fps | wc -l)" -ge 50 ] || fail "the shipped store holds under 50 CAs"

new_ca ca-one
serve ca-one
https_untrusted "before the CA is added"
cp ca-one.crt "${local_ca}" && update
https_ok "after the CA is added"
update --fresh
https_ok "after --fresh"
matches_system "after a CA is added"

# A CA replaced in place under the same file name replaces the trusted one.
new_ca ca-two
cp ca-two.crt "${local_ca}" && update
https_untrusted "after the CA is replaced"
serve ca-two
https_ok "with the replacement CA"

# A removed CA is no longer trusted.
rm -f "${local_ca}" && update
https_untrusted "after the CA is removed"

# A local CA without a final newline, and two with one file name in different
# directories, are all trusted; a PEM in /etc/ssl/certs that the system bundle
# lacks is not.
new_ca ca-three && new_ca ca-four && new_ca ca-five && new_ca ca-six
printf '%s' "$(cat ca-three.crt)" > "${local_dir}/scidesktop-test-nonl.crt"
mkdir -p "${local_dir}/scidesktop-test-a" "${local_dir}/scidesktop-test-b"
cp ca-four.crt "${local_dir}/scidesktop-test-a/site.crt"
cp ca-five.crt "${local_dir}/scidesktop-test-b/site.crt"
cp ca-six.crt "${unmanaged}"
update
for ca in ca-three ca-four ca-five; do trusts "${ca}.crt" || fail "${ca} is not trusted"; done
if trusts ca-six.crt; then fail "a PEM outside the system bundle is trusted"; fi
matches_system "with local CAs"
rm -rf "${local_dir}/scidesktop-test-"* "${unmanaged}" && update

# A root deselected in /etc/ca-certificates.conf leaves the store.
root="$(grep -m1 '^mozilla/ISRG_Root_X1\.crt$' /etc/ca-certificates.conf)"
has_alias debian:isrg_root_x1.pem || fail "ISRG Root X1 is not in the store"
sed -i "s|^${root}$|!${root}|" /etc/ca-certificates.conf && update
if has_alias debian:isrg_root_x1.pem; then fail "a deselected root is still in the store"; fi
matches_system "with a root deselected"
sed -i "s|^!${root}$|${root}|" /etc/ca-certificates.conf && update
has_alias debian:isrg_root_x1.pem || fail "a reselected root is not in the store"
matches_system "with the root reselected"
echo "workflow-engines: the JRE trust store follows the system CAs"
