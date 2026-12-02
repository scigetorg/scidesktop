# Adds the module folders components name (/opt/scidesktop/module-dirs) after
# Lmod's own, so a new shell sees modules installed or mounted since the last.
# Also sourced for interactive shells that are not login shells
# (/etc/bash.bashrc.d/lmod.sh).
# Keep `module avail` focused on loadable modules; users can opt back in with
# LMOD_AVAIL_EXTENSIONS=yes.
export LMOD_AVAIL_EXTENSIONS="${LMOD_AVAIL_EXTENSIONS:-no}"
if [ -x /opt/scidesktop/module-dirs ]; then
    _scidesktop_dirs=$(/opt/scidesktop/module-dirs)
    _scidesktop_ifs=$IFS
    IFS='
'
    # Keep component-provided directories in provider order (e.g. local modules
    # ahead of CVMFS) even if a parent shell inherited CVMFS first, while
    # preserving any user `module use` directories ahead of them without globbing.
    _scidesktop_noglob=0
    case $- in *f*) _scidesktop_noglob=1 ;; esac
    set -f
    _scidesktop_base=""
    _scidesktop_existing="${MODULEPATH:-}"
    IFS=':'
    for _scidesktop_cur in ${_scidesktop_existing}; do
        [ -n "${_scidesktop_cur}" ] || continue
        case "
${_scidesktop_dirs}
" in
            *"
${_scidesktop_cur}
"*) continue ;;
        esac
        _scidesktop_base="${_scidesktop_base:+${_scidesktop_base}:}${_scidesktop_cur}"
    done
    IFS='
'
    for _scidesktop_dir in ${_scidesktop_dirs}; do
        [ -n "${_scidesktop_dir}" ] || continue
        case ":${_scidesktop_base}:" in
        *":${_scidesktop_dir}:"*) ;;
        *) _scidesktop_base="${_scidesktop_base:+${_scidesktop_base}:}${_scidesktop_dir}" ;;
        esac
    done
    [ "${_scidesktop_noglob}" -eq 1 ] || set +f
    IFS=$_scidesktop_ifs
    MODULEPATH="${_scidesktop_base}"
    export MODULEPATH
    unset _scidesktop_dirs _scidesktop_ifs _scidesktop_dir _scidesktop_base _scidesktop_existing _scidesktop_cur _scidesktop_noglob
fi
# When managed CVMFS Lmod cache warm-up is active for this session, prevent
# interactive `module avail` from overwriting the CVMFS-only spider cache with
# local sciget or EESSI directories (which would hide newly installed tools for
# 24 h). Sessions without a CVMFS module view or with warm-up disabled keep
# Lmod's default threshold.
if [ -z "${LMOD_SHORT_TIME:-}" ] \
    && [ "${SCIDESKTOP_CVMFS_MODE:-external}" != disabled ]; then
    case "${SCIDESKTOP_LMOD_CACHE_WARMUP:-yes}" in
        no | NO | No | 0 | false | FALSE | off | OFF) ;;
        *)
            case ":${MODULEPATH:-}:" in
                *"/cvmfs-modules/"*) export LMOD_SHORT_TIME=86400 ;;
            esac
            ;;
    esac
fi
