# Qt keeps the first copy of each path, but KConfig reads the last one first.
# Move any inherited copy to the end without resolving symlinks or changing
# the spelling and order of the desktop's other directories.
onpc_policy=/run/oh-no-parent-control-plasma
onpc_dirs=${XDG_CONFIG_DIRS:-/etc/xdg}:
XDG_CONFIG_DIRS=
while [ -n "$onpc_dirs" ]; do
    onpc_dir=${onpc_dirs%%:*}
    onpc_dirs=${onpc_dirs#*:}
    case "$onpc_dir" in
        /*oh-no-parent-control-plasma*)
            if [ "$(/usr/bin/realpath -ms -- "$onpc_dir")" = "$onpc_policy" ]; then
                continue
            fi ;;
    esac
    XDG_CONFIG_DIRS=$XDG_CONFIG_DIRS$onpc_dir:
done
export XDG_CONFIG_DIRS=$XDG_CONFIG_DIRS$onpc_policy
unset onpc_dirs onpc_dir onpc_policy
