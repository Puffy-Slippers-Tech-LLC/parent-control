# KConfig reads the last directory first, giving our immutable locker keys priority.
export XDG_CONFIG_DIRS="${XDG_CONFIG_DIRS:-/etc/xdg}:/run/oh-no-parent-control-plasma"
