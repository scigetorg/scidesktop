#!/bin/bash -p
# Copyright (c) Jupyter Development Team.
# Distributed under the terms of the Modified BSD License.

set -e

# Preserve the container's runtime PATH and loader variables for the
# unprivileged payload, but use a strictly root-owned PATH and scrub dynamic
# linker / shell override variables while running privileged setup as UID 0 so
# writable user directories (e.g. /opt/conda/bin) can never hijack root commands.
_scidesktop_uid="$(/usr/bin/id -u)"
if [ "${_scidesktop_uid}" -eq 0 ]; then
    # Remove any exported shell functions (BASH_FUNC_*) from the root
    # environment before invoking child bash hooks or utilities.
    _sd_func_unsets=()
    while IFS= read -r -d '' _sd_entry; do
        _sd_name="${_sd_entry%%=*}"
        case "${_sd_name}" in
            BASH_FUNC_*) _sd_func_unsets+=(-u "${_sd_name}") ;;
        esac
    done < <(/usr/bin/env -0)
    if [ "${#_sd_func_unsets[@]}" -gt 0 ]; then
        exec /usr/bin/env "${_sd_func_unsets[@]}" /usr/local/bin/start.sh "$@"
    fi
    unset _sd_func_unsets _sd_entry _sd_name
fi
_SCIDESKTOP_USER_PATH="${PATH}"
_SCIDESKTOP_RESTORE_ENV=()
if [ "${_scidesktop_uid}" -eq 0 ]; then
    for _var in BASH_ENV ENV CDPATH LD_PRELOAD LD_LIBRARY_PATH LD_AUDIT \
        LD_DEBUG LD_DEBUG_OUTPUT LD_PROFILE LD_PROFILE_OUTPUT \
        GCONV_PATH HOSTALIASES LOCPATH NLSPATH PS4 GLOBIGNORE; do
        if [ "${!_var+set}" = set ]; then
            _SCIDESKTOP_RESTORE_ENV+=("${_var}=${!_var}")
            unset -v -- "${_var}"
        fi
    done
    unset _var
    PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    export PATH
fi

# shellcheck source=images/docker-stacks-foundation/_docker_stacks_log.sh
source /usr/local/bin/_docker_stacks_log.sh
_log_info "Entered start.sh with args:" "$@"

# A helper function to unset env vars listed in the value of the env var
# JUPYTER_ENV_VARS_TO_UNSET.
unset_explicit_env_vars() {
    if [ -n "${JUPYTER_ENV_VARS_TO_UNSET:-}" ]; then
        local _unset_vars=() _kept_restore=() env_var_to_unset _entry
        IFS=$', \t\r\n' read -r -d '' -a _unset_vars < <(printf '%s\0' "${JUPYTER_ENV_VARS_TO_UNSET}") || true
        for env_var_to_unset in "${_unset_vars[@]}"; do
            [ -n "${env_var_to_unset}" ] || continue
            if [[ ! "${env_var_to_unset}" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
                _log_warn "Ignoring invalid variable name '${env_var_to_unset}' in JUPYTER_ENV_VARS_TO_UNSET"
                continue
            fi
            case "${env_var_to_unset}" in
                PATH|NB_USER|NB_UID|NB_GID|NB_GROUP|cmd|setpriv_args|nb_home|\
                BASHOPTS|SHELLOPTS|BASH_VERSINFO|EUID|UID|PPID|BASHPID|SHLVL|\
                _START_SH_EXECUTED|_SCIDESKTOP_*)
                    _log_warn "Refusing to unset protected variable '${env_var_to_unset}'"
                    continue
                    ;;
            esac
            _log_info "Unset ${env_var_to_unset} due to JUPYTER_ENV_VARS_TO_UNSET"
            if ! unset -v -- "${env_var_to_unset}" 2>/dev/null; then
                _log_warn "Could not unset readonly variable '${env_var_to_unset}'"
                continue
            fi
            # Also drop from deferred post-setpriv restoration so explicitly
            # unset loader/shell vars are never put back.
            _kept_restore=()
            for _entry in "${_SCIDESKTOP_RESTORE_ENV[@]}"; do
                if [ "${_entry%%=*}" != "${env_var_to_unset}" ]; then
                    _kept_restore+=("${_entry}")
                fi
            done
            _SCIDESKTOP_RESTORE_ENV=("${_kept_restore[@]}")
        done
        unset -v -- JUPYTER_ENV_VARS_TO_UNSET
    fi
}

# Default to starting bash if no command was specified
if [ $# -eq 0 ]; then
    cmd=("bash")
else
    cmd=("$@")
fi

# Read kernel /proc/self/status directly in pure Bash (fail-closed if unreadable).
_scidesktop_status_locked() {
    local _nnp=0 _inh=0 _amb=0 _line
    while IFS= read -r _line; do
        case "${_line}" in
            NoNewPrivs:*1)
                [[ "${_line}" =~ ^NoNewPrivs:[[:space:]]*1$ ]] && _nnp=1 ;;
            CapInh:*0000000000000000)
                [[ "${_line}" =~ ^CapInh:[[:space:]]*0000000000000000$ ]] && _inh=1 ;;
            CapAmb:*0000000000000000)
                [[ "${_line}" =~ ^CapAmb:[[:space:]]*0000000000000000$ ]] && _amb=1 ;;
        esac
    done < /proc/self/status 2>/dev/null || return 1
    [ "${_nnp}" -eq 1 ] && [ "${_inh}" -eq 1 ] && [ "${_amb}" -eq 1 ]
}

_scidesktop_capbnd_empty() {
    local _line
    while IFS= read -r _line; do
        case "${_line}" in
            CapBnd:*0000000000000000)
                [[ "${_line}" =~ ^CapBnd:[[:space:]]*0000000000000000$ ]] && return 0 ;;
        esac
    done < /proc/self/status 2>/dev/null || return 1
    return 1
}

# When already non-root, check kernel /proc/self/status directly (no
# caller-spoofable env flag) and lock NoNewPrivs + drop inheritable/ambient
# caps BEFORE hooks or command execution so every child process inherits them.
if [ "${_scidesktop_uid}" -ne 0 ] && ! _scidesktop_status_locked; then
    exec /usr/bin/setpriv --no-new-privs --inh-caps -all --ambient-caps -all -- /usr/local/bin/start.sh "${cmd[@]}"
fi

# Backwards compatibility: `start.sh` is executed by default in ENTRYPOINT
# so it should no longer be specified in CMD. Never bypass privilege dropping
# when started as UID 0; instead strip a redundant leading start.sh from cmd.
if [ "${_scidesktop_uid}" -ne 0 ]; then
    if [ "${_START_SH_EXECUTED}" = "1" ]; then
        _log_warn "start.sh is the default ENTRYPOINT, do not include it in CMD"
        _log_info "Executing the command:" "${cmd[@]}"
        exec "${cmd[@]}"
    else
        export _START_SH_EXECUTED=1
    fi
else
    while [ "${#cmd[@]}" -gt 0 ] && { [ "${cmd[0]}" = "start.sh" ] || [ "${cmd[0]}" = "/usr/local/bin/start.sh" ]; }; do
        _log_warn "start.sh is the default ENTRYPOINT, do not include it in CMD"
        cmd=("${cmd[@]:1}")
    done
    if [ "${#cmd[@]}" -eq 0 ]; then
        cmd=("bash")
    fi
    export _START_SH_EXECUTED=1
fi

# NOTE: This hook will run as the user the container was started with!
# shellcheck source=images/docker-stacks-foundation/run-hooks.sh
source /usr/local/bin/run-hooks.sh /usr/local/bin/start-notebook.d

# If the container started as the root user, then we have permission to refit
# the jovyan user, and ensure file permissions, grant sudo rights, and such
# things before we run the command passed to start.sh as the desired user
# (NB_USER).
#
if [ "${_scidesktop_uid}" -eq 0 ]; then
    # Environment variables:
    # - NB_USER: the desired username and associated home folder
    # - NB_UID: the desired user id
    # - NB_GID: a group id we want our user to belong to
    # - NB_GROUP: a group name we want for the group
    # - GRANT_SUDO: a boolean ("1" or "yes") to grant the user sudo rights
    # - CHOWN_HOME: a boolean ("1" or "yes") to chown the user's home folder
    # - CHOWN_EXTRA: a comma-separated list of paths to chown
    # - CHOWN_HOME_OPTS / CHOWN_EXTRA_OPTS: arguments to the chown commands

    # Validate privileged account configuration before modifying /etc/passwd or ownership.
    if [[ ! "${NB_USER}" =~ ^[a-z_][a-z0-9_.-]{0,31}$ ]]; then
        _log_fatal "Invalid NB_USER='${NB_USER}'"
    fi
    if [[ ! "${NB_UID}" =~ ^[0-9]+$ ]]; then
        _log_fatal "Invalid NB_UID='${NB_UID}'"
    fi
    if [[ ! "${NB_GID}" =~ ^[0-9]+$ ]]; then
        _log_fatal "Invalid NB_GID='${NB_GID}'"
    fi
    if [ -n "${NB_GROUP:-}" ] && [[ ! "${NB_GROUP}" =~ ^[a-z_][a-z0-9_.-]{0,31}$ ]]; then
        _log_fatal "Invalid NB_GROUP='${NB_GROUP}'"
    fi

    _parse_chown_opts() {
        local raw="$1"
        _CHOWN_OPTS=()
        [ -n "${raw}" ] || return 0
        local opt
        read -r -a _CHOWN_OPTS <<<"${raw}"
        for opt in "${_CHOWN_OPTS[@]}"; do
            case "${opt}" in
                --recursive|--no-dereference|--preserve-root|--changes|--silent|--quiet|--verbose)
                    ;;
                *)
                    if [[ ! "${opt}" =~ ^-[RhPvcf]+$ ]]; then
                        _log_fatal "Unsupported chown option '${opt}' in CHOWN_*_OPTS"
                    fi
                    ;;
            esac
        done
    }

    # Refit the jovyan user to the desired user (NB_USER)
    if id jovyan &>/dev/null; then
        _usermod_rc=0
        _usermod_out="$(usermod --home "/home/${NB_USER}" --login "${NB_USER}" jovyan 2>&1)" || _usermod_rc=$?
        if [ "${_usermod_rc}" -ne 0 ]; then
            _log_fatal "Failed to update jovyan user to '${NB_USER}': ${_usermod_out}"
        elif [[ "${_usermod_out}" != *"no changes"* ]]; then
            _log_info "Updated the jovyan user:"
            _log_info "- username: jovyan       -> ${NB_USER}"
            _log_info "- home dir: /home/jovyan -> /home/${NB_USER}"
        fi
        unset _usermod_rc _usermod_out
    elif ! id -u "${NB_USER}" &>/dev/null; then
        _log_fatal "Neither the jovyan user nor '${NB_USER}' exists. This could be the result of stopping and starting, the container with a different NB_USER environment variable."
    fi
    # Ensure the desired user (NB_USER) gets its desired user id (NB_UID) and is
    # a member of the desired group (NB_GROUP, NB_GID)
    if [ "${NB_UID}" != "$(id -u "${NB_USER}")" ] || [ "${NB_GID}" != "$(id -g "${NB_USER}")" ]; then
        _log_info "Update ${NB_USER}'s UID:GID to ${NB_UID}:${NB_GID}"
        # Ensure the desired group's existence
        if [ "${NB_GID}" != "$(id -g "${NB_USER}")" ]; then
            groupadd --force --gid "${NB_GID}" --non-unique "${NB_GROUP:-${NB_USER}}"
            # `groupadd --force` silently does nothing if a group with this name already exists,
            # so make sure a group with the desired id exists before using it
            if ! getent group "${NB_GID}" >/dev/null; then
                _log_fatal "Can't create the group '${NB_GROUP:-${NB_USER}}' with GID ${NB_GID}: a group with this name already exists with GID $(getent group "${NB_GROUP:-${NB_USER}}" | cut -d: -f3). Set NB_GROUP to an unused group name."
            fi
        fi
        # Recreate the desired user as we want it
        userdel "${NB_USER}"
        useradd --no-log-init --home "/home/${NB_USER}" --shell /bin/bash --uid "${NB_UID}" --gid "${NB_GID}" --groups 100 "${NB_USER}"
    fi
    # Update the home directory if the desired user (NB_USER) is root and the
    # desired user id (NB_UID) is 0 and the desired group id (NB_GID) is 0.
    if [ "${NB_USER}" = "root" ] && [ "${NB_UID}" = "$(id -u "${NB_USER}")" ] && [ "${NB_GID}" = "$(id -g "${NB_USER}")" ]; then
        sed -i "s|:/root:|:/home/root:|" /etc/passwd
        # Do not preserve ownership in rootless mode
        CP_OPTS="-a --no-preserve=ownership"
    fi

    # Move or symlink the jovyan home directory to the desired user's home
    # directory if it doesn't already exist, and update the current working
    # directory to the new location if needed.
    if [[ "${NB_USER}" != "jovyan" ]]; then
        if [[ ! -e "/home/${NB_USER}" ]]; then
            _log_info "Attempting to copy /home/jovyan to /home/${NB_USER}..."
            mkdir "/home/${NB_USER}"
            # shellcheck disable=SC2086
            if cp ${CP_OPTS:--a} /home/jovyan/. "/home/${NB_USER}/"; then
                _log_info "Success!"
            else
                _log_info "Failed to copy data from /home/jovyan to /home/${NB_USER}!"
                _log_info "Attempting to symlink /home/jovyan to /home/${NB_USER}..."
                if ln -s /home/jovyan "/home/${NB_USER}"; then
                    _log_info "Success creating symlink!"
                else
                    _log_fatal "Failed copy data from /home/jovyan to /home/${NB_USER} or to create symlink!"
                fi
            fi
        fi
        # Ensure the current working directory is updated to the new path
        if [[ "${PWD}/" == "/home/jovyan/"* ]]; then
            new_wd="/home/${NB_USER}/${PWD:13}"
            _log_info "Changing working directory to ${new_wd}"
            cd "${new_wd}"
        fi
    fi

    _append_safe_chown_defaults() {
        local allow_symlink_root="$1"
        shift
        local has_r=0 has_h=0 has_p=0 opt
        _SAFE_CHOWN_OPTS=("$@")
        for opt in "$@"; do
            case "${opt}" in
                --recursive) has_r=1 ;;
                --no-dereference) has_h=1 ;;
                -*)
                    [[ "${opt}" == *R* ]] && has_r=1
                    [[ "${opt}" == *h* ]] && has_h=1
                    [[ "${opt}" == *P* ]] && has_p=1
                    ;;
            esac
        done
        if [ "${has_r}" -eq 1 ] && [ "${has_p}" -eq 0 ]; then
            _SAFE_CHOWN_OPTS=(-P "${_SAFE_CHOWN_OPTS[@]}")
        fi
        if [ "${has_h}" -eq 0 ] && { [ "${has_r}" -eq 1 ] || [ "${allow_symlink_root}" -eq 0 ]; }; then
            _SAFE_CHOWN_OPTS=(-h "${_SAFE_CHOWN_OPTS[@]}")
        fi
    }

    # Optionally ensure the desired user gets filesystem ownership of its home
    # folder and/or additional folders
    if [[ "${CHOWN_HOME}" == "1" || "${CHOWN_HOME}" == "yes" ]]; then
        _parse_chown_opts "${CHOWN_HOME_OPTS:-}"
        _is_home_link=0
        [ -L "/home/${NB_USER}" ] && _is_home_link=1
        _append_safe_chown_defaults "${_is_home_link}" "${_CHOWN_OPTS[@]}"
        _log_info "Ensuring /home/${NB_USER} is owned by ${NB_UID}:${NB_GID} ${CHOWN_HOME_OPTS:+(chown options: ${CHOWN_HOME_OPTS})}"
        chown "${_SAFE_CHOWN_OPTS[@]}" "${NB_UID}:${NB_GID}" -- "/home/${NB_USER}"
        unset _is_home_link _SAFE_CHOWN_OPTS
    fi
    if [ -n "${CHOWN_EXTRA}" ]; then
        _parse_chown_opts "${CHOWN_EXTRA_OPTS:-}"
        _append_safe_chown_defaults 0 "${_CHOWN_OPTS[@]}"
        IFS=',' read -r -a _chown_extra_dirs <<<"${CHOWN_EXTRA}"
        for extra_dir in "${_chown_extra_dirs[@]}"; do
            extra_dir="${extra_dir#"${extra_dir%%[![:space:]]*}"}"
            extra_dir="${extra_dir%"${extra_dir##*[![:space:]]}"}"
            [ -n "${extra_dir}" ] || continue
            _log_info "Ensuring ${extra_dir} is owned by ${NB_UID}:${NB_GID} ${CHOWN_EXTRA_OPTS:+(chown options: ${CHOWN_EXTRA_OPTS})}"
            chown "${_SAFE_CHOWN_OPTS[@]}" "${NB_UID}:${NB_GID}" -- "${extra_dir}"
        done
        unset _SAFE_CHOWN_OPTS
    fi

    # sudo is intentionally omitted in scidesktop for least-privilege hardening.
    if [[ "${GRANT_SUDO:-}" == "1" || "${GRANT_SUDO:-}" == "yes" ]]; then
        _log_warn "GRANT_SUDO is ignored: sudo is omitted from scidesktop for security hardening."
    fi

    # NOTE: This hook is run as the root user!
    # shellcheck source=images/docker-stacks-foundation/run-hooks.sh
    source /usr/local/bin/run-hooks.sh /usr/local/bin/before-notebook.d
    unset_explicit_env_vars

    _log_info "Running as ${NB_USER}:" "${cmd[@]}"
    if [ "${NB_USER}" = "root" ] && [ "${NB_UID}" = "$(/usr/bin/id -u "${NB_USER}")" ] && [ "${NB_GID}" = "$(/usr/bin/id -g "${NB_USER}")" ]; then
        exec /usr/bin/env "HOME=/home/root" "PATH=${_SCIDESKTOP_USER_PATH}" "${_SCIDESKTOP_RESTORE_ENV[@]}" "${cmd[@]}"
    else
        # Drop privileges via absolute root-owned setpriv (never resolving via
        # notebook-writable PATH entries like /opt/conda/bin), locking
        # NoNewPrivs and clearing inheritable, ambient, and bounding caps.
        _nb_pw="$(/usr/bin/getent passwd "${NB_USER}")"
        IFS=: read -r _ _ _nb_uid _nb_gid _ nb_home _ <<<"${_nb_pw}"
        [ -n "${_nb_uid}" ] && [ -n "${_nb_gid}" ] && [ -n "${nb_home}" ] \
            || _log_fatal "Could not resolve passwd entry for '${NB_USER}'"
        setpriv_args=(
            --reuid "${_nb_uid}"
            --regid "${_nb_gid}"
            --init-groups
            --no-new-privs
            --inh-caps -all
            --ambient-caps -all
        )
        if ! _scidesktop_capbnd_empty; then
            if /usr/bin/setpriv --bounding-set -all -- /bin/true 2>/dev/null; then
                setpriv_args+=(--bounding-set -all)
            else
                _log_warn "Could not clear capability bounding set (missing CAP_SETPCAP); continuing with NoNewPrivs=1"
            fi
        fi
        # Restore user PATH and scrubbed loader/shell overrides ONLY after
        # setpriv drops UID/GID/capabilities and locks NoNewPrivs=1.
        exec /usr/bin/setpriv "${setpriv_args[@]}" -- \
            /usr/bin/env -- "HOME=${nb_home}" "USER=${NB_USER}" "LOGNAME=${NB_USER}" \
            "PATH=${_SCIDESKTOP_USER_PATH}" "${_SCIDESKTOP_RESTORE_ENV[@]}" "${cmd[@]}"
    fi

# The container didn't start as the root user, so we will have to act as the
# user we started as.
else
    # Warn about misconfiguration of: granting sudo rights
    if [[ "${GRANT_SUDO:-}" == "1" || "${GRANT_SUDO:-}" == "yes" ]]; then
        _log_warn "GRANT_SUDO is ignored: sudo is omitted from scidesktop for security hardening."
    fi

    JOVYAN_UID="$(id -u jovyan 2>/dev/null)" # The default UID for the jovyan user
    JOVYAN_GID="$(id -g jovyan 2>/dev/null)" # The default GID for the jovyan user

    # Attempt to ensure the user uid we currently run as has a named entry in
    # the /etc/passwd file, as it avoids software crashing on hard assumptions
    # on such entry. Writing to the /etc/passwd was allowed for the root group
    # from the Dockerfile during the build.
    #
    # ref: https://github.com/jupyter/docker-stacks/issues/552
    if ! whoami &>/dev/null; then
        _log_info "There is no entry in /etc/passwd for our UID=$(id -u). Attempting to fix..."
        if [[ -w /etc/passwd ]]; then
            _passwd_user="${NB_USER:-jovyan}"
            if [[ ! "${_passwd_user}" =~ ^[a-z_][a-z0-9_.-]{0,31}$ ]]; then
                _log_warn "Invalid NB_USER='${_passwd_user}' for /etc/passwd entry; using 'jovyan'"
                _passwd_user="jovyan"
            fi
            _log_info "Renaming old jovyan user to nayvoj ($(id -u jovyan):$(id -g jovyan))"

            # We cannot use "sed --in-place" since sed tries to create a temp file in
            # /etc/ and we may not have write access. Apply sed on a private temp file:
            tmp_passwd="$(/usr/bin/mktemp)"
            if sed --expression="s/^jovyan:/nayvoj:/" /etc/passwd >"${tmp_passwd}" \
                && printf '%s:x:%s:%s:,,,:/home/jovyan:/bin/bash\n' \
                    "${_passwd_user}" "$(/usr/bin/id -u)" "$(/usr/bin/id -g)" >>"${tmp_passwd}" \
                && [ -s "${tmp_passwd}" ]; then
                cat "${tmp_passwd}" >/etc/passwd
                _log_info "Added new ${_passwd_user} user ($(id -u):$(id -g)). Fixed UID!"
            else
                _log_warn "Failed to prepare updated /etc/passwd entry; leaving /etc/passwd unchanged"
            fi
            rm -f "${tmp_passwd}"
            unset _passwd_user

            if [[ "${NB_USER}" != "jovyan" ]]; then
                _log_warn "user is ${NB_USER} but home is /home/jovyan. You must run as root to rename the home directory!"
            fi
        else
            _log_warn "unable to fix missing /etc/passwd entry because we don't have write permission. Try setting gid=0 with \"--user=$(id -u):0\"."
        fi
    fi

    # Warn about misconfiguration of: desired username, user id, or group id.
    # A misconfiguration occurs when the user modifies the default values of
    # NB_USER, NB_UID, or NB_GID, but we cannot update those values because we
    # are not root.
    if [[ "${NB_USER}" != "jovyan" && "${NB_USER}" != "$(id -un)" ]]; then
        _log_warn "container must be started as root to change the desired user's name with NB_USER=\"${NB_USER}\"!"
    fi
    if [[ "${NB_UID}" != "${JOVYAN_UID}" && "${NB_UID}" != "$(id -u)" ]]; then
        _log_warn "container must be started as root to change the desired user's id with NB_UID=\"${NB_UID}\"!"
    fi
    if [[ "${NB_GID}" != "${JOVYAN_GID}" && "${NB_GID}" != "$(id -g)" ]]; then
        _log_warn "container must be started as root to change the desired user's group id with NB_GID=\"${NB_GID}\"!"
    fi

    # Warn if the user isn't able to write files to ${HOME}
    if [[ ! -w /home/jovyan ]]; then
        _log_warn "no write access to /home/jovyan. Try starting the container with group 'users' (100), e.g. using \"--group-add=users\"."
    fi

    # NOTE: This hook is run as the user we started the container as!
    # shellcheck source=images/docker-stacks-foundation/run-hooks.sh
    source /usr/local/bin/run-hooks.sh /usr/local/bin/before-notebook.d
    unset_explicit_env_vars

    _log_info "Executing the command:" "${cmd[@]}"
    exec /usr/bin/setpriv --no-new-privs --inh-caps -all --ambient-caps -all -- "${cmd[@]}"
fi
