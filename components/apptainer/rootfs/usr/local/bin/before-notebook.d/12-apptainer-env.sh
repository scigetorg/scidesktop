# Sourced by start.sh: Apptainer settings for the Jupyter server, which the
# kernels, terminals and desktop it starts inherit. Explicit values are kept.
#
# APPTAINER_HOME: the notebook user's home. Without it Apptainer looks the
# home up in the password database for the host uid in /proc/self/uid_map;
# under rootless Podman that uid has no entry here, and every container fails
# with "failed to add  as session directory: path . is not an absolute path".
#
# APPTAINER_NV: 1 when the NVIDIA driver is loaded and the notebook user can
# open its devices (/dev/nvidiactl and a /dev/nvidiaN), so Apptainer binds
# them and the driver's libraries. The driver's version file alone is also
# visible in CPU-only containers on an NVIDIA host. An X server on that driver
# selects NVIDIA's GLX library, which tool containers do not ship. Set
# APPTAINER_NV=0 when a host library needs a newer glibc than a tool container
# has.
#
# SCIDESKTOP_DEV_ROOT, SCIDESKTOP_PROC_ROOT allow overriding /dev and /proc in
# tests.
if [ -z "${APPTAINER_HOME:-}" ]; then
    if [ "$(id -u)" -eq 0 ]; then
        _apptainer_home="$(getent passwd "${NB_USER:-jovyan}" | cut -d: -f6)"
    else
        _apptainer_home="${HOME:-}"
    fi
    if [ -n "${_apptainer_home}" ] && [ -d "${_apptainer_home}" ]; then
        export APPTAINER_HOME="${_apptainer_home}"
    fi
    unset _apptainer_home
fi
_apptainer_dev="${SCIDESKTOP_DEV_ROOT:-/dev}"
_apptainer_readable() {
    if [ "$(id -u)" -eq 0 ] && [ -x /opt/scidesktop/run-as-user ]; then
        /opt/scidesktop/run-as-user test -r "$1" 2>/dev/null
    else
        test -r "$1"
    fi
}
if [ -z "${APPTAINER_NV+x}" ] && [ -f "${SCIDESKTOP_PROC_ROOT:-/proc}/driver/nvidia/version" ] \
    && _apptainer_readable "${_apptainer_dev}/nvidiactl"; then
    for _apptainer_nvdev in "${_apptainer_dev}"/nvidia[0-9]*; do
        if [[ "${_apptainer_nvdev##*/}" =~ ^nvidia[0-9]+$ ]] && _apptainer_readable "${_apptainer_nvdev}"; then
            export APPTAINER_NV=1
            break
        fi
    done
    unset _apptainer_nvdev
fi
unset -f _apptainer_readable
unset _apptainer_dev
