# Let Kubuntu's env.sh supply its defaults when gnome-session-common set the path.
if [ "${XDG_CONFIG_DIRS-}" = "/etc/xdg/xdg-${DESKTOP_SESSION-}:/etc/xdg" ]; then
    unset XDG_CONFIG_DIRS
fi
