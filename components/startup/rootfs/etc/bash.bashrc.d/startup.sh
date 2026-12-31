#!/bin/bash
# Interactive shell defaults: common listing aliases and flavour/version prompt.
# Lives in /etc/bash.bashrc.d so sessions on mounted or legacy home volumes
# still get `ll` and the clean prompt even when /home/jovyan/.bashrc is absent.
case $- in
    *i*) ;;
    *) return ;;
esac

if [ -x /usr/bin/dircolors ]; then
    if [ -r ~/.dircolors ]; then
        eval "$(dircolors -b ~/.dircolors)"
    else
        eval "$(dircolors -b)"
    fi
    alias ls='ls --color=auto'
    alias grep='grep --color=auto'
    alias fgrep='fgrep --color=auto'
    alias egrep='egrep --color=auto'
fi
alias ll='ls -alF'
alias la='ls -A'
alias l='ls -CF'

# Show `<flavour>-<version>:\w$ ` (omitting username and Kubernetes pod hostname).
if [ -n "${SCIDESKTOP_FLAVOUR:-}" ]; then
    _sd_label="${SCIDESKTOP_FLAVOUR}${SCIDESKTOP_VERSION:+-${SCIDESKTOP_VERSION}}"
    _sd_color=""
    case "${TERM:-}" in
        xterm-color|*-256color|xterm-kitty|alacritty)
            _sd_color=yes
            ;;
        dumb|"")
            _sd_color=""
            ;;
        *)
            if [ -x /usr/bin/tput ] && tput setaf 1 >&/dev/null; then
                _sd_color=yes
            fi
            ;;
    esac
    if [ "${_sd_color}" = yes ]; then
        _sd_ps1='\[\033[01;32m\]'"${_sd_label}"'\[\033[00m\]:\[\033[01;34m\]\w\[\033[00m\]\$ '
    else
        _sd_ps1="${_sd_label}"':\w\$ '
    fi
    case "${TERM:-}" in
        xterm*|rxvt*)
            _sd_ps1='\[\e]0;'"${_sd_label}"': \w\a\]'"${_sd_ps1}"
            ;;
    esac
    PS1="${_sd_ps1}"
    _SCIDESKTOP_DEFAULT_PS1="${_sd_ps1}"
    unset _sd_label _sd_color _sd_ps1

    # On an existing PVC carrying an older unmodified Ubuntu ~/.bashrc, that
    # file runs after /etc/bash.bashrc.d and overwrites PS1 with \u@\h. Run a
    # PROMPT_COMMAND hook once after ~/.bashrc finishes: replace only the
    # exact stock Ubuntu PS1 patterns while preserving any custom user PS1.
    _scidesktop_prompt_init() {
        local _sd_cur="${PS1:-}"
        local _sd_title_expanded='\[\e]0;\u@\h: \w\a\]'
        local _sd_title_literal='\[\e]0;${debian_chroot:+($debian_chroot)}\u@\h: \w\a\]'
        _sd_cur="${_sd_cur#"${_sd_title_expanded}"}"
        _sd_cur="${_sd_cur#"${_sd_title_literal}"}"
        case "${_sd_cur}" in
            '${debian_chroot:+($debian_chroot)}\[\033[01;32m\]\u@\h\[\033[00m\]:\[\033[01;34m\]\w\[\033[00m\]\$ ' | \
            '${debian_chroot:+($debian_chroot)}\u@\h:\w\$ ')
                PS1="${_SCIDESKTOP_DEFAULT_PS1}"
                ;;
        esac
        unset _SCIDESKTOP_DEFAULT_PS1
        # Stays in PROMPT_COMMAND as a no-op: ~/.bashrc may have appended to
        # it, and VS Code's shell integration keeps a copy it runs.
        _scidesktop_prompt_init() { :; }
    }

    _scidesktop_pc_decl="$(declare -p PROMPT_COMMAND 2>/dev/null || true)"
    _scidesktop_pc_flags="${_scidesktop_pc_decl#declare }"
    _scidesktop_pc_flags="${_scidesktop_pc_flags%% *}"
    case "${_scidesktop_pc_flags}" in
        -*a*)
            PROMPT_COMMAND=(_scidesktop_prompt_init "${PROMPT_COMMAND[@]}")
            ;;
        *)
            if [ -n "${PROMPT_COMMAND:-}" ]; then
                # shellcheck disable=SC2178,SC2128
                PROMPT_COMMAND="_scidesktop_prompt_init; ${PROMPT_COMMAND}"
            else
                # shellcheck disable=SC2178
                PROMPT_COMMAND="_scidesktop_prompt_init"
            fi
            ;;
    esac
    unset _scidesktop_pc_decl _scidesktop_pc_flags
fi
