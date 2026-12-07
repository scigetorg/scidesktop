# Sourced by start.sh before 18-neurodesk-cvmfs.sh, 19-eessi-cvmfs.sh and
# 20-cvmfs: backwards-compatible fallback for launchers (such as the Neurodesk
# desktop app) that pass legacy CVMFS_DISABLE=false instead of
# SCIDESKTOP_CVMFS_MODE=internal.
#
# An explicit SCIDESKTOP_CVMFS_MODE always wins. CVMFS_DISABLE=true is left at
# the default external mode (not disabled) so legacy Kubernetes deployments
# that disable internal mounting alongside a host/CSI /cvmfs mount still
# consume /cvmfs.
if [ -z "${SCIDESKTOP_CVMFS_MODE:-}" ] && [ -n "${CVMFS_DISABLE:-}" ]; then
    case "${CVMFS_DISABLE}" in
        [Ff][Aa][Ll][Ss][Ee] | 0 | [Nn][Oo] | [Oo][Ff][Ff])
            export SCIDESKTOP_CVMFS_MODE=internal
            ;;
    esac
fi
