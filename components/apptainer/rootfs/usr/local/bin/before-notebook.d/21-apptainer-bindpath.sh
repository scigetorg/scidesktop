# Sourced by start.sh AFTER 20-cvmfs: auto-populate APPTAINER_BINDPATH with
# actually-mounted, session-traversable generic host directories so containers
# see /data, mounted /mnt, and mounted/populated /cvmfs without failing on
# absent dirs or binding stock empty /mnt. Respects explicit APPTAINER_BIND,
# APPTAINER_BINDPATH (including empty "" opt-out), SINGULARITY_BIND, and
# SINGULARITY_BINDPATH.
_SCIDESKTOP_BINDPATH_AUTO=0
if [ -z "${APPTAINER_BIND+x}" ] && [ -z "${APPTAINER_BINDPATH+x}" ] \
    && [ -z "${SINGULARITY_BIND+x}" ] && [ -z "${SINGULARITY_BINDPATH+x}" ]; then
    _SCIDESKTOP_BINDPATH_AUTO=1
    _apptainer_binds=""
    _apptainer_uid="$(/usr/bin/id -u)"
    _apptainer_can_access() {
        local d="$1"
        [ -d "${d}" ] || return 1
        if [ "${_apptainer_uid}" -eq 0 ] && [ -x /opt/scidesktop/run-as-user ]; then
            /opt/scidesktop/run-as-user test -r "${d}" -a -x "${d}" 2>/dev/null
        else
            test -r "${d}" -a -x "${d}" 2>/dev/null
        fi
    }
    _apptainer_dir_nonempty() (
        unset GLOBIGNORE
        set +f
        shopt -u failglob
        shopt -s nullglob dotglob
        _entries=("$1"/*)
        [ "${#_entries[@]}" -gt 0 ]
    )
    if _apptainer_can_access /data; then
        _apptainer_binds="${_apptainer_binds:+${_apptainer_binds},}/data"
    fi
    if _apptainer_can_access /mnt && { mountpoint -q /mnt 2>/dev/null || _apptainer_dir_nonempty /mnt; }; then
        _apptainer_binds="${_apptainer_binds:+${_apptainer_binds},}/mnt"
    fi
    if _apptainer_can_access /cvmfs && { mountpoint -q /cvmfs 2>/dev/null || [ -n "$(timeout -k 1 3 ls -A /cvmfs 2>/dev/null)" ]; }; then
        _apptainer_binds="${_apptainer_binds:+${_apptainer_binds},}/cvmfs:/cvmfs:ro"
    fi
    [ -n "${_apptainer_binds}" ] && export APPTAINER_BINDPATH="${_apptainer_binds}"
    unset -f _apptainer_can_access _apptainer_dir_nonempty
    unset _apptainer_binds _apptainer_uid
fi
