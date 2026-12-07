# APPTAINER_UNDERLAY: 1 on LinuxKit (Docker Desktop) kernels where stacking
# kernel overlayfs on top of a FUSE rootfs (CVMFS or squashfuse-mounted SIF)
# fails exec. Underlay constructs bind-mount paths without stacking overlayfs
# over FUSE. An explicit APPTAINER_UNDERLAY or SINGULARITY_UNDERLAY value
# (e.g. 0) is kept. SCIDESKTOP_KERNEL_RELEASE and SCIDESKTOP_PROC_ROOT override
# the detected kernel release in tests.
if [ -z "${APPTAINER_UNDERLAY+x}" ] && [ -z "${SINGULARITY_UNDERLAY+x}" ]; then
    _apptainer_kernel="${SCIDESKTOP_KERNEL_RELEASE:-}"
    if [ -z "${_apptainer_kernel}" ]; then
        if [ -r "${SCIDESKTOP_PROC_ROOT:-/proc}/sys/kernel/osrelease" ]; then
            read -r _apptainer_kernel < "${SCIDESKTOP_PROC_ROOT:-/proc}/sys/kernel/osrelease" || true
        else
            _apptainer_kernel="$(uname -r 2>/dev/null || true)"
        fi
    fi
    case "${_apptainer_kernel}" in
        *[Ll][Ii][Nn][Uu][Xx][Kk][Ii][Tt]*)
            export APPTAINER_UNDERLAY=1
            ;;
    esac
    unset _apptainer_kernel
fi
