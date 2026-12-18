# The desktop's display, where that is not the image's default: another user
# holds :20 when they share /tmp (start_desktop.sh). Other values are kept.
if [ "${DISPLAY:-:20}" = :20 ] && [ -O "${XDG_RUNTIME_DIR:-/tmp/runtime-$(id -u)}" ]; then
    { read -r DISPLAY _ <"${XDG_RUNTIME_DIR:-/tmp/runtime-$(id -u)}/display"; } 2>/dev/null || DISPLAY=:20
    export DISPLAY
fi
