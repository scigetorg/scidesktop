#!/bin/bash
# The contract every OS layer (components/os-*) must meet. Checks behaviour,
# not package names, so the same script runs against any distribution.
set -uo pipefail
FAILED=0
check() {
    local what="$1"; shift
    if "$@" >/dev/null 2>&1; then
        printf '  ok    %s\n' "${what}"
    else
        printf '  FAIL  %s\n' "${what}"; FAILED=$((FAILED + 1))
    fi
}
has() { command -v "$1"; }
# The list is read once and searched from memory: under pipefail,
# `ldconfig -p | grep -q` fails when grep finds its match and exits before
# ldconfig has written the rest of a long list.
LIBRARIES="$(ldconfig -p)"
lib() { grep -q "$1" <<<"${LIBRARIES}"; }

echo "os-contract: $(. /etc/os-release && echo "${PRETTY_NAME}") $(uname -m)"

# core
for b in bash curl setpriv tini usermod groupmod useradd locale-gen; do check "core: ${b}" has "${b}"; done
check "core: sudo omitted" bash -c '! command -v sudo'
check "core: CA bundle" test -s /etc/ssl/certs/ca-certificates.crt
for l in libjson-c.so libssl.so liblua5.4.so; do check "core: ${l}" lib "${l}"; done

# locale
check "locale: C.UTF-8" bash -c 'LC_ALL=C.UTF-8 locale 2>&1 | grep -qv "Cannot set"'
check "locale: en_US.UTF-8" bash -c 'locale -a | grep -qi "en_US.utf8"'

# user
check "user: ${NB_USER:-jovyan} is UID 1000" test "$(id -u "${NB_USER:-jovyan}")" = 1000
check "user: primary group GID 100" test "$(id -g "${NB_USER:-jovyan}")" = 100
check "user: home exists and is owned" test -O "/home/${NB_USER:-jovyan}" -o "$(stat -c %u "/home/${NB_USER:-jovyan}")" = 1000
check "user: /etc/passwd group-writable" bash -c '[ "$(stat -c %A /etc/passwd | cut -c6)" = w ]'
check "security: no SUID or SGID binaries" bash -c '
    set -eo pipefail
    bad=$(find / -xdev \( -perm -4000 -o -perm -2000 \) -type f)
    [ -z "${bad}" ]'
check "security: no POSIX file capabilities" bash -c '
    set -euo pipefail
    command -v getfattr >/dev/null
    list=$(mktemp)
    trap "rm -f \"\${list}\"" EXIT
    find / -xdev -type f -perm /111 -print0 > "${list}"
    while IFS= read -r -d "" f; do
        err=""
        if err=$(getfattr -n security.capability --only-values "${f}" 2>&1 >/dev/null); then
            echo "unexpected file capability on ${f}" >&2
            exit 1
        elif [[ "${err}" != *"No such attribute"* ]]; then
            echo "getfattr scan error on ${f}: ${err}" >&2
            exit 1
        fi
    done < "${list}"'

# x11
for b in Xvfb xrandr cvt dbus-launch; do check "x11: ${b}" has "${b}"; done
for l in libX11-xcb.so libXtst.so libXfixes.so libXdamage.so libxkbcommon.so; do check "x11: ${l}" lib "${l}"; done

# gl
for l in libGL.so libEGL.so libGLESv2.so libdrm.so libva.so libva-drm.so libva-x11.so; do check "gl: ${l}" lib "${l}"; done

# desktop
for b in icewm-session icewm thunar xfce4-terminal xsettingsd fzf; do check "desktop: ${b}" has "${b}"; done
check "desktop: IceWM theme" test -f /etc/X11/icewm/themes/Arc-Dark/default.theme
check "desktop: IceWM toolbar launchers" bash -c '
    set -euo pipefail
    tb=/etc/X11/icewm/toolbar
    test -f "${tb}"
    check_launcher() {
        local label="$1" cmd="$2" require_icon="${3:-1}" tail_re="${4:-}" found=0 icon="" rest=""
        while IFS= read -r line; do
            if [[ "${line}" =~ ^[[:space:]]*prog[[:space:]]+\"([^\"]+)\"[[:space:]]+([^[:space:]]+)[[:space:]]+([^[:space:]]+)([[:space:]]+(.*))?$ ]]; then
                if [ "${BASH_REMATCH[1]}" = "${label}" ] && [ "${BASH_REMATCH[3]}" = "${cmd}" ]; then
                    icon="${BASH_REMATCH[2]}"
                    rest="${BASH_REMATCH[5]:-}"
                    found=1
                    break
                fi
            fi
        done < "${tb}"
        [ "${found}" -eq 1 ] && [[ "${icon}" = /* ]] || return 1
        [ "${require_icon}" -eq 0 ] || test -s "${icon}" || return 1
        [ -z "${tail_re}" ] || [[ "${rest}" =~ ${tail_re} ]]
    }
    # sciget.svg is installed later by components/sciget (checked by test_smoke.py).
    check_launcher "Apps (sciget)" "xfce4-terminal" 0 "(^|[[:space:]])-x[[:space:]]+/usr/local/bin/sciget($|[[:space:]])"
    check_launcher "Terminal" "xfce4-terminal"
    check_launcher "Files" "thunar"'

# audio
for b in pipewire pipewire-pulse wireplumber; do check "audio: ${b}" has "${b}"; done
check "audio: libpulse" lib libpulse.so

# fuse and apptainer runtime
for b in fusermount3 squashfuse fuse-overlayfs newuidmap fakeroot; do check "fuse: ${b}" has "${b}"; done

# cvmfs
check "cvmfs: cvmfs2" has cvmfs2
check "cvmfs: mount helper" test -x /sbin/mount.cvmfs -o -x /usr/sbin/mount.cvmfs

# tools base components and interactive workflows call (jupyterlab-git: git, ssh, an editor; tar -J: xz)
for b in git ssh nano xz tmux rg fd file sqlite3; do check "tools: ${b}" has "${b}"; done

# lmod runtime
check "lmod: lua5.4" has lua5.4
check "lmod: lua posix" lua5.4 -e 'require("posix")'
check "lmod: lua filesystem" lua5.4 -e 'require("lfs")'
check "lmod: tclsh" has tclsh

# slurm runtime (PMIx, YAML output, hwloc, NUMA) and its account
for l in libpmix.so libyaml-0.so libhwloc.so libnuma.so; do check "slurm: ${l}" lib "${l}"; done
check "slurm: account on UID 64030" test "$(id -u slurm 2>/dev/null)" = 64030

# login shells components provide (components/tcsh)
for s in /bin/tcsh /usr/bin/tcsh /bin/csh /usr/bin/csh; do check "shells: ${s}" grep -qx "${s}" /etc/shells; done

# pinning: packages were installed from a snapshot, recorded in the manifest;
# at runtime the package manager points at the live archive again
check "pinning: snapshot recorded in manifest" bash -c 'grep -q "\"package_snapshot\": \"[0-9]" /opt/scidesktop/manifest.d/os-*.json'
check "pinning: runtime sources are live" bash -c '! grep -rqs "snapshot\." /etc/apt/sources.list.d /etc/yum.repos.d'

# drop-in points other components rely on
check "shell: interactive bash sources /etc/bash.bashrc.d" bash -c 'grep -qs "bash.bashrc.d" /etc/bash.bashrc /etc/bashrc'
check "hooks: CVMFS startup hook" test -x /usr/local/bin/before-notebook.d/20-cvmfs
check "hooks: CVMFS legacy compat hook" bash -c '
    set -euo pipefail
    hook=/usr/local/bin/before-notebook.d/17-cvmfs-compat.sh
    test -r "${hook}"
    [ "$(env -u SCIDESKTOP_CVMFS_MODE CVMFS_DISABLE=false bash -c ". ${hook}; echo \"\${SCIDESKTOP_CVMFS_MODE:-unset}\"")" = internal ]
    [ "$(env -u SCIDESKTOP_CVMFS_MODE CVMFS_DISABLE=FALSE bash -c ". ${hook}; echo \"\${SCIDESKTOP_CVMFS_MODE:-unset}\"")" = internal ]
    [ "$(env -u SCIDESKTOP_CVMFS_MODE CVMFS_DISABLE=0 bash -c ". ${hook}; echo \"\${SCIDESKTOP_CVMFS_MODE:-unset}\"")" = internal ]
    [ "$(env -u SCIDESKTOP_CVMFS_MODE CVMFS_DISABLE=true bash -c ". ${hook}; echo \"\${SCIDESKTOP_CVMFS_MODE:-unset}\"")" = unset ]
    [ "$(SCIDESKTOP_CVMFS_MODE=external CVMFS_DISABLE=false bash -c ". ${hook}; echo \"\${SCIDESKTOP_CVMFS_MODE:-unset}\"")" = external ]
    [ "$(SCIDESKTOP_CVMFS_MODE=disabled CVMFS_DISABLE=false bash -c ". ${hook}; echo \"\${SCIDESKTOP_CVMFS_MODE:-unset}\"")" = disabled ]
    # Direct invocation of 20-cvmfs applies the same CVMFS_DISABLE=false fallback.
    out_false="$(env -u SCIDESKTOP_CVMFS_MODE CVMFS_DISABLE=false SCIDESKTOP_CVMFS_REPOSITORIES="" /usr/local/bin/before-notebook.d/20-cvmfs)"
    grep -qE "^\[cvmfs\] (internal mode needs |no /dev/fuse)" <<<"${out_false}"
    out_true="$(env -u SCIDESKTOP_CVMFS_MODE CVMFS_DISABLE=true /usr/local/bin/before-notebook.d/20-cvmfs)"
    grep -qE "^\[cvmfs\] (using mounted /cvmfs:|/cvmfs is empty;)" <<<"${out_true}"
'
check "hooks: CVMFS config renderer and precedence" bash -c '
    set -euo pipefail
    dropin=/etc/cvmfs/default.d/60-scidesktop.conf
    local_cfg=/etc/cvmfs/default.local
    backup_dir="$(mktemp -d)"
    had_dropin=0
    had_local=0
    if [ -e "${dropin}" ]; then cp -a "${dropin}" "${backup_dir}/dropin"; had_dropin=1; fi
    if [ -e "${local_cfg}" ]; then cp -a "${local_cfg}" "${backup_dir}/local"; had_local=1; fi
    cleanup() {
        if [ "${had_dropin}" -eq 1 ]; then mv -f "${backup_dir}/dropin" "${dropin}"; else rm -f "${dropin}"; fi
        if [ "${had_local}" -eq 1 ]; then mv -f "${backup_dir}/local" "${local_cfg}"; else rm -f "${local_cfg}"; fi
        rm -rf "${backup_dir}"
    }
    trap cleanup EXIT
    SCIDESKTOP_CVMFS_REPOSITORIES=example.invalid \
        /usr/local/bin/before-notebook.d/20-cvmfs --render-config "${dropin}"
    cfg="$(cvmfs_config showconfig example.invalid)"
    grep -q "^CVMFS_PREFETCH_FILEBUNDLES=yes " <<<"${cfg}"
    grep -q "^CVMFS_LOW_SPEED_LIMIT=10240 " <<<"${cfg}"
    grep -q "^CVMFS_TIMEOUT=5 " <<<"${cfg}"
    grep -q "^CVMFS_TIMEOUT_DIRECT=10 " <<<"${cfg}"
    grep -q "^CVMFS_MAX_RETRIES=2 " <<<"${cfg}"
    grep -q "^CVMFS_HOST_RESET_AFTER=1800 " <<<"${cfg}"
    # Overrides and validation work; operator default.local wins over default.d.
    CVMFS_PREFETCH_FILEBUNDLES=no CVMFS_BUNDLE_POOL_SIZE=12 CVMFS_TIMEOUT=bogus \
        /usr/local/bin/before-notebook.d/20-cvmfs --render-config "${dropin}" 2>/dev/null
    cfg2="$(cvmfs_config showconfig example.invalid)"
    grep -q "^CVMFS_PREFETCH_FILEBUNDLES=no " <<<"${cfg2}"
    grep -q "^CVMFS_BUNDLE_POOL_SIZE=12 " <<<"${cfg2}"
    grep -q "^CVMFS_TIMEOUT=5 " <<<"${cfg2}"
    pool_err="$(CVMFS_BUNDLE_POOL_SIZE=999 /usr/local/bin/before-notebook.d/20-cvmfs --render-config - 2>&1 >/dev/null)"
    grep -q "leaving client default" <<<"${pool_err}"
    if [ "${had_local}" -eq 0 ]; then
        printf "CVMFS_PREFETCH_FILEBUNDLES=yes\nCVMFS_TIMEOUT=30\n" > "${local_cfg}"
        cfg3="$(cvmfs_config showconfig example.invalid)"
        grep -q "^CVMFS_PREFETCH_FILEBUNDLES=yes " <<<"${cfg3}"
        grep -q "^CVMFS_TIMEOUT=30 " <<<"${cfg3}"
    fi
    # External mode warns when internal-only client settings are set, and disabled stays silent.
    ext_out="$(SCIDESKTOP_CVMFS_MODE=external CVMFS_PREFETCH_FILEBUNDLES=yes /usr/local/bin/before-notebook.d/20-cvmfs)"
    grep -q "external mode uses the host/CSI /cvmfs mount" <<<"${ext_out}"
    [ -z "$(SCIDESKTOP_CVMFS_MODE=disabled CVMFS_PREFETCH_FILEBUNDLES=yes /usr/local/bin/before-notebook.d/20-cvmfs)" ]'

# imlib2, IceWM's image library, loads images without its PostScript loader
check "desktop: imlib2 has no PostScript loader" bash -c '! ls /usr/lib/*/imlib2/loaders/ps.so 2>/dev/null | grep -q .'

# nothing a desktop image should not carry
check "no development headers" bash -c '! ls /usr/include/qt*/QtCore /usr/include/glib-2.0 2>/dev/null | grep -q .'
check "no kernel or C library headers" bash -c '! ls /usr/include/linux /usr/include/stdio.h 2>/dev/null | grep -q .'
check "no Ghostscript" bash -c '! ldconfig -p | grep "libgs\.so"'

if [ "${FAILED}" -gt 0 ]; then
    echo "os-contract: ${FAILED} check(s) failed"; exit 1
fi
echo "os-contract: all checks passed"
