# Adds the module folders components name (/opt/scidesktop/module-dirs) after
# Lmod's own, so a new shell sees modules installed or mounted since the last.
# Also sourced for interactive shells that are not login shells
# (/etc/bash.bashrc.d/lmod.sh).
# Keep `module avail` focused on loadable modules; users can opt back in with
# LMOD_AVAIL_EXTENSIONS=yes.
export LMOD_AVAIL_EXTENSIONS="${LMOD_AVAIL_EXTENSIONS:-no}"
# Prevent interactive `module avail` from writing a user spider cache over
# local sciget or EESSI directories (which would hide newly installed tools for
# 24 h). `/opt/scidesktop/warm-lmod-cache` builds a CVMFS-only spider cache
# with LMOD_SHORT_TIME=0 so CVMFS stays cached while local/EESSI stay live.
export LMOD_SHORT_TIME="${LMOD_SHORT_TIME:-86400}"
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
