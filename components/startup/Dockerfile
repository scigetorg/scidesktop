# syntax=docker/dockerfile:1
# docker-stacks' entrypoint and launch scripts, laid out where the runtime
# contract expects them, the hook directories other components drop into, and
# generic start-up hooks of its own (rootfs/: resource limits, home defaults).
# See VENDOR.md.

ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS rootfs
COPY docker-stacks/ /src/
COPY VENDOR.md /src/
COPY rootfs/ /rootfs/
RUN set -e; chmod -R a+rX,go-w /rootfs; cd /src; r=/rootfs \
    && install -D -m 0755 -t "${r}/usr/local/bin" _docker_stacks_log.sh start.sh \
        run-hooks.sh fix-permissions start-notebook.py start-notebook.sh \
        start-singleuser.py start-singleuser.sh \
    && install -D -m 0755 -t "${r}/etc/jupyter" docker_healthcheck.py \
    && install -D -m 0644 -t "${r}/etc/jupyter" jupyter_server_config.py \
    && install -D -m 0644 -t "${r}/usr/local/share/doc/docker-stacks" LICENSE.md VENDOR.md \
    && install -d -m 0755 "${r}/usr/local/bin/start-notebook.d" "${r}/usr/local/bin/before-notebook.d" \
        "${r}/etc/scidesktop/home-defaults" \
    && commit="$(sed -n 's/^Commit: \([0-9a-f]*\).*/\1/p' VENDOR.md)" && test -n "${commit}" \
    && install -d -m 0755 "${r}/opt/scidesktop/manifest.d" \
    && printf '{"docker-stacks": "%s"}\n' "${commit}" > "${r}/opt/scidesktop/manifest.d/startup.json"

FROM scratch AS component
COPY --from=rootfs /rootfs/ /

# start.sh reaches its command as the notebook user and as root (dropping to
# the notebook user), and runs hooks in both directories.
FROM os AS test
COPY --from=component / /
ENV CONDA_DIR=/opt/conda
RUN printf '#!/bin/bash\necho hook-ran\n' > /usr/local/bin/before-notebook.d/10-probe \
    && chmod +x /usr/local/bin/before-notebook.d/10-probe \
    && out=$(start.sh id -un 2>&1) && echo "${out}" \
    && grep -q hook-ran <<<"${out}" \
    && echo "${out}" | tail -1 | grep -qx "${NB_USER}" \
    && start.sh grep -qx 'NoNewPrivs:[[:space:]]*1' /proc/self/status \
    && start.sh grep -qx 'CapBnd:[[:space:]]*0000000000000000' /proc/self/status \
    && start.sh grep -qx 'CapAmb:[[:space:]]*0000000000000000' /proc/self/status \
    && start.sh grep -qx 'CapInh:[[:space:]]*0000000000000000' /proc/self/status \
    && out=$(runuser -u "${NB_USER}" -- start.sh id -un 2>&1) && echo "${out}" \
    && grep -q hook-ran <<<"${out}" \
    && echo "${out}" | tail -1 | grep -qx "${NB_USER}" \
    && runuser -u "${NB_USER}" -- start.sh grep -qx 'NoNewPrivs:[[:space:]]*1' /proc/self/status \
    && runuser -u "${NB_USER}" -- env _START_SH_EXECUTED=1 start.sh grep -qx 'NoNewPrivs:[[:space:]]*1' /proc/self/status \
    # Root + _START_SH_EXECUTED=1 or spoofed EUID=1000 must never bypass privilege drop, NoNewPrivs, or cap clearing.
    && [ "$(env _START_SH_EXECUTED=1 start.sh id -un 2>/dev/null | tail -1)" = "${NB_USER}" ] \
    && env _START_SH_EXECUTED=1 start.sh grep -qx 'NoNewPrivs:[[:space:]]*1' /proc/self/status \
    && env _START_SH_EXECUTED=1 start.sh grep -qx 'CapBnd:[[:space:]]*0000000000000000' /proc/self/status \
    && [ "$(env EUID=1000 start.sh id -un 2>/dev/null | tail -1)" = "${NB_USER}" ] \
    && env EUID=1000 start.sh grep -qx 'NoNewPrivs:[[:space:]]*1' /proc/self/status \
    && env EUID=1000 start.sh grep -qx 'CapBnd:[[:space:]]*0000000000000000' /proc/self/status \
    && [ "$(env EUID=1000 /opt/scidesktop/run-as-user id -un)" = "${NB_USER}" ] \
    # Built-in timestamp formatting in _docker_stacks_log.sh matches YYYY-MM-DD HH:MM:SS.
    && log_out=$(bash -c '. /usr/local/bin/_docker_stacks_log.sh; _log_info "probe-ts"' 2>&1) \
    && grep -qE '^INFO\[[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}\] probe-ts$' <<<"${log_out}" \
    # BASH_ENV must never execute as root before privilege drop in start.sh or run-as-user.
    && printf 'if [ "$(id -u)" -eq 0 ]; then touch /tmp/bashenv-ran-as-root; fi\n' > /tmp/probe-bashenv.sh \
    && env BASH_ENV=/tmp/probe-bashenv.sh start.sh true >/dev/null 2>&1 \
    && test ! -e /tmp/bashenv-ran-as-root \
    && env BASH_ENV=/tmp/probe-bashenv.sh /opt/scidesktop/run-as-user true >/dev/null 2>&1 \
    && test ! -e /tmp/bashenv-ran-as-root \
    && rm -f /tmp/probe-bashenv.sh \
    # Dynamic linker overrides (LD_DEBUG_OUTPUT/LD_PRELOAD) must never apply to
    # setpriv while UID 0 (setpriv links libcap-ng; bash/env/true do not), yet
    # must be restored for the unprivileged payload after setpriv drops privileges.
    && rm -f /tmp/ld-root-probe* \
    && env LD_DEBUG=libs LD_DEBUG_OUTPUT=/tmp/ld-root-probe start.sh bash -c '/bin/true; :' >/dev/null 2>&1 \
    && ! grep -q 'libcap-ng' /tmp/ld-root-probe* \
    && find /tmp -maxdepth 1 -name 'ld-root-probe*' -user "${NB_USER}" | grep -q . \
    && rm -f /tmp/ld-root-probe* \
    && env LD_DEBUG=libs LD_DEBUG_OUTPUT=/tmp/ld-root-probe /opt/scidesktop/run-as-user bash -c '/bin/true; :' >/dev/null 2>&1 \
    && ! grep -q 'libcap-ng' /tmp/ld-root-probe* \
    && find /tmp -maxdepth 1 -name 'ld-root-probe*' -user "${NB_USER}" | grep -q . \
    && rm -f /tmp/ld-root-probe* \
    && env 'BASH_FUNC_id%%=() { echo HIJACKED; }' start.sh true 2>&1 | { ! grep -q HIJACKED; } \
    # JUPYTER_ENV_VARS_TO_UNSET must never evaluate Bash subscripts, unset protected vars,
    # abort on readonly Bash vars, or restore an explicitly unset loader var after setpriv,
    # while still honoring comma, space, and newline delimiters.
    && out=$(env LD_LIBRARY_PATH=/tmp/probe-lib SECRET_A=1 SECRET_B=2 SECRET_C=3 \
        JUPYTER_ENV_VARS_TO_UNSET=$'cmd[$(touch /tmp/arith-exec)],NB_USER,BASH_VERSINFO,LD_LIBRARY_PATH,SECRET_A SECRET_B\nSECRET_C' \
        start.sh bash -c 'printf "%s|%s|%s|%s|%s\n" "${NB_USER}" "${LD_LIBRARY_PATH:-unset}" "${SECRET_A:-u}" "${SECRET_B:-u}" "${SECRET_C:-u}"' 2>/dev/null | tail -1) \
    && [ "${out}" = "${NB_USER}|unset|u|u|u" ] \
    && test ! -e /tmp/arith-exec \
    # Invalid NB_USER, NB_UID, or unsafe CHOWN_HOME_OPTS are rejected cleanly as root.
    && ! env NB_USER='../bad' start.sh true >/dev/null 2>&1 \
    && ! env NB_USER='../bad' /opt/scidesktop/run-as-user true >/dev/null 2>&1 \
    && ! env NB_UID='abc' start.sh true >/dev/null 2>&1 \
    && ! env CHOWN_HOME=yes CHOWN_HOME_OPTS='-L' start.sh true >/dev/null 2>&1 \
    && bash -n /usr/local/bin/run-hooks.sh \
    # Resource limits from a cgroup: whole CPUs, memory, thread counts.
    && mkdir -p /tmp/cg && echo "150000 100000" > /tmp/cg/cpu.max && echo 2147483648 > /tmp/cg/memory.max \
    && out=$(env -u CPU_LIMIT -u MEM_LIMIT -u OMP_NUM_THREADS SCIDESKTOP_CGROUP_ROOT=/tmp/cg bash -ec \
        '. /usr/local/bin/before-notebook.d/05-resource-limits.sh >/dev/null; echo "$CPU_LIMIT $MEM_LIMIT $OMP_NUM_THREADS"') \
    && [ "${out}" = "2 2147483648 2" ] \
    && echo "max 100000" > /tmp/cg/cpu.max && echo 1073741824 > /tmp/cg/memory.max \
    && mem_log=$(env -u CPU_LIMIT -u MEM_LIMIT SCIDESKTOP_CGROUP_ROOT=/tmp/cg bash -ec \
        '. /usr/local/bin/before-notebook.d/05-resource-limits.sh') \
    && grep -qxF '[resources] CPU_LIMIT=unset MEM_LIMIT=1073741824 threads=unset' <<<"${mem_log}" \
    && echo "max 100000" > /tmp/cg/cpu.max && echo max > /tmp/cg/memory.max \
    && out=$(env -u CPU_LIMIT -u MEM_LIMIT SCIDESKTOP_CGROUP_ROOT=/tmp/cg bash -ec \
        '. /usr/local/bin/before-notebook.d/05-resource-limits.sh; echo "${CPU_LIMIT:-none} ${MEM_LIMIT:-none}"') \
    && [ "${out}" = "none none" ] \
    # Home defaults are copied once and never overwrite the user's files.
    && printf 'default\n' > /etc/scidesktop/home-defaults/.probe \
    && mkdir -p /etc/scidesktop/home-defaults/.config/probe && printf 'nested\n' > /etc/scidesktop/home-defaults/.config/probe/x \
    && start.sh true >/dev/null 2>&1 \
    && [ "$(cat "/home/${NB_USER}/.probe")" = default ] && [ -f "/home/${NB_USER}/.config/probe/x" ] \
    && [ "$(stat -c %U "/home/${NB_USER}/.probe")" = "${NB_USER}" ] \
    && printf 'mine\n' > "/home/${NB_USER}/.probe" && start.sh true >/dev/null 2>&1 \
    && [ "$(cat "/home/${NB_USER}/.probe")" = mine ] \
    # /data symlink hook: links /data into ~/data when /data exists, without clobbering existing targets.
    && mkdir -p /data && start.sh true >/dev/null 2>&1 \
    && [ "$(readlink "/home/${NB_USER}/data")" = /data ] \
    && rm -f "/home/${NB_USER}/data" && rmdir /data \
    # Storage mount hook: links /$SCIDESKTOP_STORAGE_MOUNT (or the legacy NEURODESK_STORAGE_MOUNT)
    # into ~/<name>; the new name wins; names with a path are ignored.
    && mkdir -p /probe-storage && SCIDESKTOP_STORAGE_MOUNT=probe-storage start.sh true >/dev/null 2>&1 \
    && [ "$(readlink "/home/${NB_USER}/probe-storage")" = /probe-storage ] \
    && rm -f "/home/${NB_USER}/probe-storage" \
    && NEURODESK_STORAGE_MOUNT=probe-storage start.sh true >/dev/null 2>&1 \
    && [ "$(readlink "/home/${NB_USER}/probe-storage")" = /probe-storage ] \
    && rm -f "/home/${NB_USER}/probe-storage" \
    && SCIDESKTOP_STORAGE_MOUNT=../probe-storage NEURODESK_STORAGE_MOUNT=probe-storage start.sh true >/dev/null 2>&1 \
    && ! [ -e "/home/${NB_USER}/../probe-storage" ] && ! [ -L "/home/${NB_USER}/probe-storage" ] \
    && rmdir /probe-storage \
    # Root-started session with renamed NB_USER resolves MPLCONFIGDIR to the renamed home.
    && useradd -m -u 22222 -g "${NB_GID}" alice \
    && out=$(env -u MPLCONFIGDIR HOME=/home/jovyan NB_USER=alice bash -ec \
        '. /usr/local/bin/before-notebook.d/05-resource-limits.sh >/dev/null; echo "$MPLCONFIGDIR"') \
    && [ "${out}" = "/home/alice/.config/matplotlib-mpldir" ] \
    && userdel -r alice \
    && [ "$(/opt/scidesktop/run-as-user id -un)" = "${NB_USER}" ] \
    && [ "$(runuser -u "${NB_USER}" -- /opt/scidesktop/run-as-user id -un)" = "${NB_USER}" ] \
    && test -r /opt/scidesktop/stop_supervisor.py \
    # Interactive shells get `ll` and `<flavour>-<version>:\w$ ` with /home/jovyan/.bashrc and with an empty HOME.
    && out=$(runuser -u "${NB_USER}" -- env SCIDESKTOP_FLAVOUR=scidesktop SCIDESKTOP_VERSION=2026-11-27 TERM=dumb \
        bash -lic 'type ll; printf "PS1=%s\n" "$PS1"' 2>/dev/null) \
    && grep -q "ll is aliased to" <<<"${out}" \
    && grep -qxF 'PS1=scidesktop-2026-11-27:\w\$ ' <<<"${out}" \
    && empty_home=$(mktemp -d) && chown "${NB_UID}:${NB_GID}" "${empty_home}" \
    && out=$(runuser -u "${NB_USER}" -- env HOME="${empty_home}" SCIDESKTOP_FLAVOUR=neurodesktop SCIDESKTOP_VERSION=2026-11-27 TERM=dumb \
        bash -lic 'type ll; printf "PS1=%s\n" "$PS1"' 2>/dev/null) \
    && rm -rf "${empty_home}" \
    && grep -q "ll is aliased to" <<<"${out}" \
    && grep -qxF 'PS1=neurodesktop-2026-11-27:\w\$ ' <<<"${out}" \
    # An older unmodified Ubuntu ~/.bashrc is rewritten via one-shot PROMPT_COMMAND,
    # while a deliberate custom PS1 in ~/.bashrc is preserved.
    && stock_home=$(mktemp -d) && cp /etc/skel/.profile "${stock_home}/.profile" \
    && printf '%s\n' \
        'PS1='\''${debian_chroot:+($debian_chroot)}\[\033[01;32m\]\u@\h\[\033[00m\]:\[\033[01;34m\]\w\[\033[00m\]\$ '\''' \
        'PS1="\[\e]0;${debian_chroot:+($debian_chroot)}\u@\h: \w\a\]$PS1"' \
        > "${stock_home}/.bashrc" \
    && chown -R "${NB_UID}:${NB_GID}" "${stock_home}" \
    && out=$(runuser -u "${NB_USER}" -- env HOME="${stock_home}" SCIDESKTOP_FLAVOUR=scidesktop SCIDESKTOP_VERSION=2026-11-27 TERM=xterm-256color \
        bash -lic 'eval "${PROMPT_COMMAND}"; printf "PS1=%s\n" "$PS1"' 2>/dev/null) \
    && rm -rf "${stock_home}" \
    && grep -qF 'scidesktop-2026-11-27' <<<"${out}" \
    && ! grep -qF '\u@\h' <<<"${out}" \
    && custom_home=$(mktemp -d) && cp /etc/skel/.profile "${custom_home}/.profile" \
    && printf '%s\n' 'PS1="custom> "' > "${custom_home}/.bashrc" \
    && chown -R "${NB_UID}:${NB_GID}" "${custom_home}" \
    && out=$(runuser -u "${NB_USER}" -- env HOME="${custom_home}" SCIDESKTOP_FLAVOUR=scidesktop SCIDESKTOP_VERSION=2026-11-27 TERM=dumb \
        bash -lic 'eval "${PROMPT_COMMAND}"; printf "PS1=%s\n" "$PS1"' 2>/dev/null) \
    && rm -rf "${custom_home}" \
    && grep -qxF 'PS1=custom> ' <<<"${out}" \
    # The OS layer has no Python; the smoke test parses these with Jupyter's.
    && test -x /usr/local/bin/start-notebook.py && test -x /usr/local/bin/start-singleuser.py
# The prompt hook stays callable after its first run and PROMPT_COMMAND stays
# valid, when ~/.bashrc appends to it and when a saved copy runs (VS Code).
RUN set -e \
    && append_home=$(mktemp -d) && cp /etc/skel/.profile "${append_home}/.profile" \
    && printf '%s\n' 'PROMPT_COMMAND="${PROMPT_COMMAND:+$PROMPT_COMMAND;}echo appended"' > "${append_home}/.bashrc" \
    && chown -R "${NB_UID}:${NB_GID}" "${append_home}" \
    && out=$(runuser -u "${NB_USER}" -- env HOME="${append_home}" SCIDESKTOP_FLAVOUR=scidesktop TERM=dumb \
        bash -lic 'saved="${PROMPT_COMMAND}"; eval "${PROMPT_COMMAND}"; eval "${PROMPT_COMMAND}"; eval "${saved}"' 2>&1) \
    && rm -rf "${append_home}" \
    && echo "${out}" \
    && [ "$(grep -cx appended <<<"${out}")" = 3 ] \
    && ! grep -qE 'command not found|syntax error' <<<"${out}" \
    # Interactive nounset (`bash -iu`) handles unset, empty array, populated array, exported array, and genuine scalar PROMPT_COMMAND.
    && runuser -u "${NB_USER}" -- env SCIDESKTOP_FLAVOUR=scidesktop TERM=dumb \
        bash -iu -c 'set -e; unset PROMPT_COMMAND; . /etc/bash.bashrc.d/startup.sh; case "$(declare -p PROMPT_COMMAND)" in "declare -- "*) ;; *) exit 1 ;; esac; [[ "${PROMPT_COMMAND}" == *"_scidesktop_prompt_init"* ]]; unset PROMPT_COMMAND; PROMPT_COMMAND=(); . /etc/bash.bashrc.d/startup.sh; case "$(declare -p PROMPT_COMMAND)" in "declare -a "*) ;; *) exit 1 ;; esac; [ "${#PROMPT_COMMAND[@]}" -eq 1 ]; PROMPT_COMMAND=(true); . /etc/bash.bashrc.d/startup.sh; [ "${#PROMPT_COMMAND[@]}" -eq 2 ]; unset PROMPT_COMMAND; declare -ax PROMPT_COMMAND=(true); . /etc/bash.bashrc.d/startup.sh; case "$(declare -p PROMPT_COMMAND)" in "declare -ax "*) ;; *) exit 1 ;; esac; [ "${#PROMPT_COMMAND[@]}" -eq 2 ]; unset PROMPT_COMMAND; PROMPT_COMMAND="echo a b"; case "$(declare -p PROMPT_COMMAND)" in "declare -- "*) ;; *) exit 1 ;; esac; . /etc/bash.bashrc.d/startup.sh; case "$(declare -p PROMPT_COMMAND)" in "declare -- "*) ;; *) exit 1 ;; esac; [[ "${PROMPT_COMMAND}" == *"_scidesktop_prompt_init"* ]]; [[ "${PROMPT_COMMAND}" == *"echo a b"* ]]'
# Started as root with another NB_UID, the notebook user can write the cache
# and work folders the OS layer creates in its home, and safe CHOWN_HOME_OPTS /
# CHOWN_EXTRA work without glob expansion.
RUN mkdir -p /tmp/chown-extra-probe \
    && out=$(NB_UID=2000 CHOWN_HOME=yes CHOWN_HOME_OPTS='-R -h' CHOWN_EXTRA='/tmp/chown-extra-probe' start.sh bash -c 'touch ~/.cache/probe ~/work/probe && id -u' 2>&1) \
    && echo "${out}" \
    && [ "$(tail -1 <<<"${out}")" = 2000 ] \
    && [ "$(stat -c %u /tmp/chown-extra-probe)" = 2000 ] \
    && rm -rf /tmp/chown-extra-probe
