# Tell the user, once per terminal, when containerised tools cannot run here
# (written at startup by before-notebook.d/10-apptainer). Verify the marker is
# a regular file owned by root or the current user and print a fixed message
# rather than cat'ing arbitrary bytes from shared /tmp.
_scidesktop_cu=/tmp/.scidesktop-containers-unavailable
if [ -f "${_scidesktop_cu}" ] && [ ! -L "${_scidesktop_cu}" ]; then
    _scidesktop_cu_uid="$(stat -c %u "${_scidesktop_cu}" 2>/dev/null || true)"
    if [ "${_scidesktop_cu_uid}" = "0" ] || [ "${_scidesktop_cu_uid}" = "$(id -u)" ]; then
        printf '\033[1;33m%s\033[0m\n' \
            "Containers are unavailable here: this platform blocks unprivileged user
namespaces, so Apptainer cannot run tools. JupyterLab and the desktop still
work. Operators: see the scidesktop operator runbook, Platform requirements.
With docker run, prefer the shipped profiles: --cap-drop ALL --security-opt no-new-privileges:true --security-opt seccomp=deploy/seccomp-apptainer.json --security-opt apparmor=scidesktop-apptainer" >&2
    fi
fi
unset _scidesktop_cu _scidesktop_cu_uid

# Shells not started from the Jupyter server (docker exec) get the home and
# underlay defaults that before-notebook.d/12-apptainer-env.sh gives the
# server; see there and /etc/profile.d/apptainer.sh.
if [ -z "${APPTAINER_HOME:-}" ] && [ -d "${HOME:-}" ]; then
    export APPTAINER_HOME="${HOME}"
fi
if [ -r /etc/profile.d/apptainer.sh ]; then
    . /etc/profile.d/apptainer.sh
fi
