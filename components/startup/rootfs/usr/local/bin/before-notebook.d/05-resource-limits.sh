# Sourced by start.sh before Jupyter starts, so what it exports reaches the
# server, its terminals and kernels.
#
# CPU_LIMIT and MEM_LIMIT, which KubeSpawner sets and jupyter-resource-usage
# reads, come from the container's cgroup when the spawner did not set them.
# Thread counts for common numerical libraries follow CPU_LIMIT unless already
# set, so tools use the pod's CPUs rather than every CPU on the node.
#
# SCIDESKTOP_CGROUP_ROOT: where to read the cgroup (default /sys/fs/cgroup).
# start.sh runs with `set -e`; every command here tolerates failure.
while IFS='=' read -r _sd_k _sd_v; do
    case "${_sd_k}" in
        CPU_LIMIT|MEM_LIMIT) [ -n "${_sd_v}" ] && export "${_sd_k}=${_sd_v}" ;;
    esac
done < <(/opt/scidesktop/resource-limits 2>/dev/null || true)
_sd_n=""
if [ -n "${CPU_LIMIT:-}" ]; then
    # KubeSpawner may pass a fraction ("1.5"); thread counts need a whole number.
    _sd_n=$(awk -v c="${CPU_LIMIT}" 'BEGIN { n = int(c); if (n < c) n++; if (n < 1) n = 1; print n }' 2>/dev/null || true)
    if [ -n "${_sd_n}" ]; then
        for _sd_v in OMP_NUM_THREADS MKL_NUM_THREADS OPENBLAS_NUM_THREADS NUMEXPR_NUM_THREADS; do
            [ -n "${!_sd_v:-}" ] || export "${_sd_v}=${_sd_n}"
        done
    fi
fi
if [ -n "${CPU_LIMIT:-}" ] || [ -n "${MEM_LIMIT:-}" ]; then
    echo "[resources] CPU_LIMIT=${CPU_LIMIT:-unset} MEM_LIMIT=${MEM_LIMIT:-unset} threads=${_sd_n:-unset}"
fi
if [ -z "${MPLCONFIGDIR:-}" ]; then
    _sd_home="${HOME:-}"
    if [ "$(/usr/bin/id -u)" -eq 0 ]; then
        _sd_pw="$(getent passwd "${NB_USER:-jovyan}" 2>/dev/null || true)"
        IFS=: read -r _ _ _ _ _ _sd_pw_home _ <<<"${_sd_pw}"
        [ -n "${_sd_pw_home}" ] && _sd_home="${_sd_pw_home}"
        unset _sd_pw _sd_pw_home
    fi
    if [ -n "${_sd_home}" ]; then
        export MPLCONFIGDIR="${_sd_home}/.config/matplotlib-mpldir"
    fi
    unset _sd_home
fi
unset _sd_k _sd_v _sd_n
