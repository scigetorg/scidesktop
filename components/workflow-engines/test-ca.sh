#!/bin/bash
# The JRE trust store follows update-ca-certificates. Runs as root on the OS
# layer. keytool reads the store without a password, as the JVM does.
set -euo pipefail
cd "$(mktemp -d)"
ca=/usr/local/share/ca-certificates/scidesktop-test.crt
trap 'rm -f "${ca}"' EXIT

fail() { echo "workflow-engines CA test: $*" >&2; exit 1; }
java_fps() { keytool -list -cacerts </dev/null 2>/dev/null | sed -n 's/^Certificate fingerprint (SHA-256): //p'; }
trusted() { java_fps | grep -x "$(openssl x509 -noout -fingerprint -sha256 -in "$1" | cut -d= -f2)" >/dev/null; }
matches_system() {
    [ "$(java_fps | wc -l)" -eq "$(grep -c 'BEGIN CERTIFICATE' /etc/ssl/certs/ca-certificates.crt)" ] \
        || fail "Java's CA count differs from the system bundle ($1)"
}
new_ca() { openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=$1" -keyout /dev/null -out "$1.crt" 2>/dev/null; }
update() { update-ca-certificates "$@" >/dev/null 2>&1; }

matches_system shipped
[ "$(java_fps | wc -l)" -ge 50 ] || fail "the shipped store holds under 50 CAs"

# A CA replaced in place under the same file name replaces the trusted one.
new_ca one && cp one.crt "${ca}" && update
trusted one.crt || fail "an added CA is not trusted"
new_ca two && cp two.crt "${ca}" && update
trusted two.crt || fail "a replacement CA is not trusted"
if trusted one.crt; then fail "a replaced CA is still trusted"; fi

# A removed CA leaves the store, and --fresh keeps the system CAs.
rm -f "${ca}" && update --fresh
if trusted two.crt; then fail "a removed CA is still trusted"; fi
matches_system "after --fresh"

# A root deselected in /etc/ca-certificates.conf leaves the store.
isrg=/usr/share/ca-certificates/mozilla/ISRG_Root_X1.crt
trusted "${isrg}" || fail "ISRG Root X1 is not trusted"
sed -i 's|^mozilla/ISRG_Root_X1\.crt$|!&|' /etc/ca-certificates.conf && update
if trusted "${isrg}"; then fail "a deselected root is still trusted"; fi
matches_system "with a root deselected"
sed -i 's|^!\(mozilla/ISRG_Root_X1\.crt\)$|\1|' /etc/ca-certificates.conf && update
echo "workflow-engines: the JRE trust store follows the system CAs"
