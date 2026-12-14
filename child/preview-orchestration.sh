#!/usr/bin/env bash
# Reusable lifecycle helpers for the isolated child-extension preview.  This
# file is intentionally sourceable so consumers can supply a Shell readiness
# probe without duplicating preview setup or teardown.

onpc_preview_configure() {
    onpc_preview_source_dir=$1
    onpc_preview_root=$2
    onpc_preview_runtime_dir="$onpc_preview_root/runtime"
    onpc_preview_uuid=${3:-oh-no-parent-control@tech.puffyslippers.com}
    onpc_preview_schema_source=${ONPC_PREVIEW_SYSTEM_SCHEMA_DIR:-/usr/share/glib-2.0/schemas}
    onpc_preview_system_shell_dir=${ONPC_PREVIEW_SYSTEM_SHELL_DIR:-/usr/share/gnome-shell}
    onpc_preview_session_mode=user
    onpc_preview_headless=0
    onpc_preview_ready_timeout=${ONPC_PREVIEW_READY_TIMEOUT_SECONDS:-30}
    onpc_preview_generation=0
    onpc_preview_shell_pid=''
    onpc_preview_shell_start_time=''
    onpc_preview_devkit_pid=''
    onpc_preview_devkit_start_time=''
    onpc_preview_devkit_path=/usr/libexec/mutter-devkit
    onpc_preview_bus_pid=''
    onpc_preview_bus_start_time=''
    onpc_preview_registry_pid=''
    onpc_preview_registry_start_time=''
    onpc_preview_pipewire_pid=''
    onpc_preview_pipewire_start_time=''
    onpc_preview_wireplumber_pid=''
    onpc_preview_wireplumber_start_time=''
    onpc_preview_bus_address=''
    onpc_preview_host_runtime_dir=${XDG_RUNTIME_DIR:-}
    onpc_preview_host_gdk_backend=${GDK_BACKEND:-}
    onpc_preview_private_runtime_dir=''
    onpc_preview_nested_wayland_display="onpc-preview-$$"
    onpc_preview_stop_attempts=50
    onpc_preview_stop_interval=0.1
    onpc_preview_log_dir="$onpc_preview_root/logs"
}

onpc_preview_require_dependencies() {
    local dependency
    for dependency in dbus-daemon gdbus gnome-shell gsettings glib-compile-schemas \
            inotifywait pipewire wireplumber setsid; do
        command -v "$dependency" >/dev/null || {
            printf '%s is required for the child preview.\n' "$dependency" >&2
            return 1
        }
    done
    [[ -x "$onpc_preview_devkit_path" ]] || {
        printf '%s\n' 'Mutter Devkit is required for the child preview (install mutter-dev-bin on Ubuntu).' >&2
        return 1
    }
    [[ -d "$onpc_preview_schema_source" ]] || {
        printf 'GNOME settings schemas are missing from %s.\n' "$onpc_preview_schema_source" >&2
        return 1
    }
    onpc_preview_require_supported_shell_version || return
    onpc_preview_require_accessibility_registry
}

onpc_preview_require_accessibility_registry() {
    local candidate
    onpc_preview_registry_path=''
    for candidate in /usr/lib/at-spi2-core/at-spi2-registryd \
            /usr/libexec/at-spi2-registryd /usr/lib/at-spi2-registryd; do
        if [[ -x "$candidate" ]]; then
            onpc_preview_registry_path=$candidate
            return 0
        fi
    done
    printf '%s\n' 'AT-SPI registryd is required (install at-spi2-core on Ubuntu).' >&2
    return 1
}

onpc_preview_require_lifecycle_dependencies() {
    local dependency
    for dependency in dbus-daemon gdbus gnome-extensions gnome-shell gsettings \
            glib-compile-schemas inotifywait setsid; do
        command -v "$dependency" >/dev/null || {
            printf '%s is required for the child Shell lifecycle smoke.\n' "$dependency" >&2
            return 1
        }
    done
    if [[ $onpc_preview_headless != 1 ]]; then
        for dependency in pipewire wireplumber; do
            command -v "$dependency" >/dev/null || {
                printf '%s is required for the child Shell lifecycle smoke.\n' "$dependency" >&2
                return 1
            }
        done
        [[ -x "$onpc_preview_devkit_path" ]] || {
            printf '%s\n' 'Mutter Devkit is required (install mutter-dev-bin on Ubuntu).' >&2
            return 1
        }
    fi
    onpc_preview_require_accessibility_registry
}

onpc_preview_enable_headless_shell() {
    # Semantic component checks need a real Shell and Wayland output, not an
    # outer desktop or Devkit viewer. The fixed monitor supplies an output;
    # its geometry is neither a selector nor an acceptance condition.
    onpc_preview_headless=1
}

onpc_preview_require_supported_shell_version() {
    case $(gnome-shell --version) in
        'GNOME Shell 50.'*) return 0 ;;
        *)
            printf '%s\n' 'The child Shell lifecycle smoke requires GNOME Shell 50.x.' >&2
            return 1
            ;;
    esac
}

onpc_preview_install_payload() {
    local repo_root=${ONPC_PREVIEW_REPOSITORY_ROOT:-"$(cd "$onpc_preview_source_dir/.." && pwd)"}
    local payload_source_dir=${ONPC_PREVIEW_EXTENSION_SOURCE_DIR:-$onpc_preview_source_dir}
    make --no-print-directory -C "$repo_root" install-extension \
        CHILD_DIR="$payload_source_dir" \
        EXTENSION_BASE="$onpc_preview_root/data" >/dev/null
    local extension_dir="$onpc_preview_root/data/gnome-shell/extensions/$onpc_preview_uuid"
    install -m 0644 "$payload_source_dir/extension.js" "$extension_dir/productionExtension.js"
    install -m 0644 "$payload_source_dir/previewMode.js" "$extension_dir/"
    install -m 0644 "$payload_source_dir/previewExtension.js" "$extension_dir/extension.js"
}

onpc_preview_prepare_environment() {
    local extension_dir source repo_root schema_dir payload_source_dir
    extension_dir="$onpc_preview_root/data/gnome-shell/extensions/$onpc_preview_uuid"
    schema_dir="$onpc_preview_root/schemas"
    repo_root=${ONPC_PREVIEW_REPOSITORY_ROOT:-"$(cd "$onpc_preview_source_dir/.." && pwd)"}
    payload_source_dir=${ONPC_PREVIEW_EXTENSION_SOURCE_DIR:-$onpc_preview_source_dir}

    mkdir -p "$extension_dir" "$onpc_preview_root/config" "$onpc_preview_root/cache" \
        "$onpc_preview_root/state" "$onpc_preview_runtime_dir" "$onpc_preview_root/home" \
        "$onpc_preview_root/tmp" "$schema_dir" "$onpc_preview_log_dir"
    chmod 0700 "$onpc_preview_runtime_dir" "$onpc_preview_root/tmp"
    if [[ ${ONPC_PREVIEW_PAYLOAD_MODE:-symlink} == copy ]]; then
        # Exercise the same immutable payload list as installation.  In
        # particular, automated runs must not follow edits in the checkout
        # after Shell has started.
        onpc_preview_install_payload
    else
        # Keep source edits live for the interactive preview while limiting
        # Shell discovery to the temporary extension tree.
        for source in "$onpc_preview_source_dir"/*.js "$onpc_preview_source_dir"/*.mjs \
                "$onpc_preview_source_dir"/*.css "$onpc_preview_source_dir"/*.json; do
            [[ -e "$source" ]] || continue
            ln -s "$source" "$extension_dir/${source##*/}"
        done
        ln -s "$onpc_preview_source_dir/extension.js" "$extension_dir/productionExtension.js"
        ln -sf "$onpc_preview_source_dir/previewExtension.js" "$extension_dir/extension.js"
        for source in "$repo_root"/data/{app_logo.png,app_logo_gnome_launcher.png,company_icon_32.png,brand.json,app.json,reminder-frame.svg,reminder-preferences.svg,reminder-dismiss.svg} \
                "$repo_root"/kiosk/oh_no_parent_control_kiosk/fonts/{Monocraft.ttf,OFL.txt} \
                "$repo_root"/{LICENSE,COPYRIGHT,NOTICE}; do
            ln -s "$source" "$extension_dir/${source##*/}"
        done
        for source in "$repo_root"/common/oh_no_parent_control_ui/{messages.json,languages.json,diagnostic_catalog.json,locale}; do
            ln -s "$source" "$extension_dir/${source##*/}"
        done
        mkdir -p "$extension_dir/schemas"
        for source in "$payload_source_dir"/schemas/*.xml; do
            [[ -e "$source" ]] || continue
            ln -s "$source" "$extension_dir/schemas/${source##*/}"
        done
        glib-compile-schemas "$extension_dir/schemas"
    fi

    cp -a "$onpc_preview_schema_source/." "$schema_dir/"
    glib-compile-schemas "$schema_dir"

    export XDG_DATA_HOME="$onpc_preview_root/data"
    export XDG_CONFIG_HOME="$onpc_preview_root/config"
    export XDG_CACHE_HOME="$onpc_preview_root/cache"
    export XDG_STATE_HOME="$onpc_preview_root/state"
    export XDG_RUNTIME_DIR="$onpc_preview_runtime_dir"
    export HOME="$onpc_preview_root/home"
    export TMPDIR="$onpc_preview_root/tmp"
    export GSETTINGS_BACKEND=keyfile
    export GSETTINGS_SCHEMA_DIR="$schema_dir"
    onpc_preview_prepare_presentation || return
    export OH_NO_PARENT_CONTROL_PREVIEW=1
    # Share personal presentation state between the disposable Shell and its
    # request processes without contacting the developer host's broker.
    export OH_NO_PARENT_CONTROL_PREVIEW_LANGUAGE_FILE="$onpc_preview_root/state/language"
    export PYTHONPATH="$repo_root:$repo_root/kiosk${PYTHONPATH:+:$PYTHONPATH}"
    # The child overlay targets the explicitly named nested Wayland socket.
    # Mutter Devkit reserves the host display variables for its own viewer.
    export OH_NO_PARENT_CONTROL_REQUEST_APP="env GDK_BACKEND=wayland WAYLAND_DISPLAY=$onpc_preview_nested_wayland_display $(command -v python3) -m oh_no_parent_control_kiosk.main --preview --child-overlay"
    # Select the host-facing Devkit backend only after the private services are
    # running. The child overlay is pinned to the nested Wayland display
    # independently, so a host backend preference cannot send it to the
    # developer's desktop.
    unset GDK_BACKEND GI_TYPELIB_PATH GTK_EXE_PREFIX GTK_IM_MODULE \
        GTK_IM_MODULE_FILE GTK_MODULES GTK_PATH LD_LIBRARY_PATH LD_PRELOAD \
        GIO_EXTRA_MODULES GIO_MODULE_DIR PIPEWIRE_REMOTE PIPEWIRE_CONFIG_DIR \
        PIPEWIRE_CONFIG_NAME PIPEWIRE_CONFIG_PREFIX WIREPLUMBER_CONFIG_DIR \
        WIREPLUMBER_DATA_DIR WIREPLUMBER_MODULE_DIR WIREPLUMBER_PROFILE
    if [[ $onpc_preview_headless == 1 ]]; then
        export GDK_BACKEND=wayland
        export WAYLAND_DISPLAY=$onpc_preview_nested_wayland_display
        unset DISPLAY XAUTHORITY
    fi
    gsettings set org.gnome.desktop.interface toolkit-accessibility true
    # The public Shell Screenshot D-Bus service honors this policy. Keep the
    # private component session explicitly permitted to save its evidence PNGs.
    gsettings set org.gnome.desktop.lockdown disable-save-to-disk false
    gsettings set org.gnome.shell disable-user-extensions false
    gsettings set org.gnome.shell enabled-extensions "['$onpc_preview_uuid']"
}

onpc_preview_prepare_presentation() {
    # Ubuntu's mode selects Yaru, while XDG_CURRENT_DESKTOP selects its compiled
    # GSettings defaults. Do not inherit either from the host session: Devkit
    # often starts from a terminal with no GNOME_SHELL_SESSION_MODE at all.
    # A private mode uses Ubuntu's presentation without loading its system
    # extension list into this isolated component session.
    local asset mode_data_dir="$onpc_preview_root/session-mode"
    onpc_preview_session_mode=user
    export XDG_CURRENT_DESKTOP=GNOME
    # Headless lifecycle checks use public state, not distro presentation. A
    # server can provide GNOME Shell without Ubuntu's optional Yaru assets.
    if [[ $onpc_preview_headless != 1 \
            && -f "$onpc_preview_system_shell_dir/modes/ubuntu.json" ]]; then
        for asset in gnome-shell.css gnome-shell-theme.gresource gnome-shell-icons.gresource; do
            [[ -f "$onpc_preview_system_shell_dir/theme/Yaru/$asset" ]] || {
                printf 'Ubuntu child preview requires Yaru asset: %s\n' "$asset" >&2
                return 1
            }
        done
        mkdir -p "$mode_data_dir/gnome-shell/modes"
        cp "$onpc_preview_source_dir/preview-session.json" \
            "$mode_data_dir/gnome-shell/modes/onpc-preview-ubuntu.json"
        # Shell reads session modes only from the system data directories and
        # silently falls back to the stock GNOME mode for an unknown name.
        export XDG_DATA_DIRS="$mode_data_dir:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
        onpc_preview_session_mode=onpc-preview-ubuntu
        export XDG_CURRENT_DESKTOP=ubuntu:GNOME
    fi
    export GNOME_SHELL_SESSION_MODE=$onpc_preview_session_mode
    printf 'Child preview presentation: %s (%s).\n' \
        "$onpc_preview_session_mode" "$XDG_CURRENT_DESKTOP" >&2
}

onpc_preview_build_shell_command() {
    # Interactive Devkit supplies its monitor through the video stream. Only
    # headless component runs need an explicit virtual output; adding one to
    # Devkit could send the overlay to a screen the viewer does not show.
    local -a backend=(--devkit) nested_x11_policy=()
    if [[ $onpc_preview_headless == 1 ]]; then
        backend=(--headless --virtual-monitor=1280x720)
        nested_x11_policy=(--no-x11)
    elif [[ $onpc_preview_host_gdk_backend == x11 ]]; then
        # Preserve the host DISPLAY/XAUTHORITY pair for an X11 Devkit viewer.
        # Wayland-hosted and hermetic runs retain nested Xwayland because the
        # supported virtual-input lifecycle currently exercises that path.
        nested_x11_policy=(--no-x11)
    fi
    if [[ -n ${onpc_preview_bus_address:-} ]]; then
        onpc_preview_shell_command=(gnome-shell "${backend[@]}" --wayland \
            --mode "$onpc_preview_session_mode" \
            "${nested_x11_policy[@]}" \
            --wayland-display "$onpc_preview_nested_wayland_display" \
            --force-animations)
    else
        onpc_preview_shell_command=(dbus-run-session -- gnome-shell "${backend[@]}" --wayland \
            --mode "$onpc_preview_session_mode" \
            "${nested_x11_policy[@]}" \
            --wayland-display "$onpc_preview_nested_wayland_display" \
            --force-animations)
    fi
}

onpc_preview_enable_host_devkit_viewer() {
    onpc_preview_private_runtime_dir=$XDG_RUNTIME_DIR
    if [[ -z $onpc_preview_host_runtime_dir \
            || ! -d $onpc_preview_host_runtime_dir \
            || ! -O $onpc_preview_host_runtime_dir ]]; then
        printf '%s\n' 'A user-owned XDG runtime directory is required to present the Mutter Devkit viewer.' >&2
        return 1
    fi
    # Mutter forwards WAYLAND_DISPLAY to its viewer but resolves that name
    # through the runtime directory it inherited. Give the viewer the host
    # runtime, while keeping PipeWire on the preview's private runtime.
    export XDG_RUNTIME_DIR=$onpc_preview_host_runtime_dir
    export PIPEWIRE_RUNTIME_DIR=$onpc_preview_private_runtime_dir
    if [[ $onpc_preview_host_gdk_backend == x11 && -n ${DISPLAY:-} ]]; then
        # The nested Shell runs with --no-x11, so it leaves the host's DISPLAY
        # and XAUTHORITY pair intact for the Devkit process. This lets an
        # explicitly X11-hosted developer environment retain its working
        # window activation behavior without exposing X11 inside the preview.
        export GDK_BACKEND=x11
        printf '%s\n' 'Mutter Devkit viewer using the host X11 display; child overlay remains on nested Wayland.' >&2
    elif [[ -n ${WAYLAND_DISPLAY:-} ]]; then
        export GDK_BACKEND=wayland
        printf '%s\n' 'Mutter Devkit viewer using the host Wayland display; child overlay remains on nested Wayland.' >&2
    elif [[ -n ${DISPLAY:-} ]]; then
        export GDK_BACKEND=x11
        printf '%s\n' 'Mutter Devkit viewer using the host X11 display; child overlay remains on nested Wayland.' >&2
    else
        printf '%s\n' 'A host Wayland or X11 display is required to present the Mutter Devkit viewer.' >&2
        return 1
    fi
}

onpc_preview_start_private_bus() {
    local deadline socket_path
    onpc_preview_bus_log_path="$onpc_preview_log_dir/session-bus.log"
    socket_path="$onpc_preview_runtime_dir/session-bus"
    onpc_preview_bus_address="unix:path=$socket_path"
    : >"$onpc_preview_bus_log_path"
    setsid dbus-daemon --session --nofork --address="$onpc_preview_bus_address" \
        --print-address=1 \
        >>"$onpc_preview_bus_log_path" 2>&1 &
    onpc_preview_bus_pid=$!
    onpc_preview_record_owned_process "$onpc_preview_bus_pid" \
        onpc_preview_bus_start_time 'private session bus' || return
    deadline=$((SECONDS + onpc_preview_ready_timeout))
    while onpc_preview_process_is_running "$onpc_preview_bus_pid"; do
        IFS= read -r onpc_preview_bus_address <"$onpc_preview_bus_log_path" || true
        if [[ $onpc_preview_bus_address == unix:* ]]; then
            export DBUS_SESSION_BUS_ADDRESS="$onpc_preview_bus_address"
            # A nested Shell is test infrastructure, not a client of the
            # developer host's services.  Keep GNOME's own system-bus probes
            # on the bounded private bus too, so parallel UI work cannot
            # exhaust (or depend on) the host daemon's per-user connection
            # allowance before the extension interaction starts.
            export DBUS_SYSTEM_BUS_ADDRESS="$onpc_preview_bus_address"
            export AT_SPI_BUS_ADDRESS="$onpc_preview_bus_address"
            return 0
        fi
        if (( SECONDS >= deadline )); then
            printf 'Private session bus did not publish an address within %ss; log: %s\n' \
                "$onpc_preview_ready_timeout" "$onpc_preview_bus_log_path" >&2
            return 1
        fi
        read -r -t 0.05 _ || true
    done
    printf 'Private session bus exited before readiness; log: %s\n' \
        "$onpc_preview_bus_log_path" >&2
    return 1
}

onpc_preview_start_pipewire() {
    local deadline
    onpc_preview_pipewire_log_path="$onpc_preview_log_dir/pipewire.log"
    setsid pipewire >"$onpc_preview_pipewire_log_path" 2>&1 &
    onpc_preview_pipewire_pid=$!
    onpc_preview_record_owned_process "$onpc_preview_pipewire_pid" \
        onpc_preview_pipewire_start_time 'private PipeWire' || return
    deadline=$((SECONDS + onpc_preview_ready_timeout))
    while onpc_preview_process_is_running "$onpc_preview_pipewire_pid"; do
        if [[ -S "$XDG_RUNTIME_DIR/pipewire-0" ]]; then
            onpc_preview_start_wireplumber
            return $?
        fi
        if (( SECONDS >= deadline )); then
            printf 'Private PipeWire did not become ready within %ss; log: %s\n' \
                "$onpc_preview_ready_timeout" "$onpc_preview_pipewire_log_path" >&2
            return 1
        fi
        read -r -t 0.05 _ || true
    done
    printf 'Private PipeWire exited before readiness; log: %s\n' \
        "$onpc_preview_pipewire_log_path" >&2
    return 1
}

onpc_preview_start_wireplumber() {
    # PipeWire exposes streams; WirePlumber connects the compositor's output
    # to the Devkit viewer. The policy profile loads no hardware monitors.
    onpc_preview_wireplumber_log_path="$onpc_preview_log_dir/wireplumber.log"
    setsid wireplumber --profile=policy >"$onpc_preview_wireplumber_log_path" 2>&1 &
    onpc_preview_wireplumber_pid=$!
    onpc_preview_record_owned_process "$onpc_preview_wireplumber_pid" \
        onpc_preview_wireplumber_start_time 'private WirePlumber' || return
    printf '%s\n' 'Private PipeWire linking policy started (no hardware monitors).' >&2
}

onpc_preview_wait_for_bus_name() {
    local name=$1 log_path=$2
    if timeout "${onpc_preview_ready_timeout}s" \
            gdbus wait --address "$onpc_preview_bus_address" "$name"; then
        return 0
    fi
    printf 'Timed out waiting for private D-Bus name %s; log: %s\n' \
        "$name" "$log_path" >&2
    return 1
}

onpc_preview_start_accessibility() {
    onpc_preview_registry_log_path="$onpc_preview_log_dir/at-spi-registry.log"
    setsid "$onpc_preview_registry_path" >"$onpc_preview_registry_log_path" 2>&1 &
    onpc_preview_registry_pid=$!
    onpc_preview_record_owned_process "$onpc_preview_registry_pid" \
        onpc_preview_registry_start_time 'AT-SPI registry' || return
    onpc_preview_wait_for_bus_name org.a11y.atspi.Registry \
        "$onpc_preview_registry_log_path"
}

onpc_preview_start() {
    local generation=$1
    onpc_preview_build_shell_command
    onpc_preview_log_path="$onpc_preview_log_dir/child-preview-generation-$generation.log"
    # A new session leader lets cleanup terminate dbus-run-session and every
    # helper it owns, including when the wrapper receives a signal.
    setsid "${onpc_preview_shell_command[@]}" >"$onpc_preview_log_path" 2>&1 &
    onpc_preview_shell_pid=$!
    onpc_preview_record_owned_process "$onpc_preview_shell_pid" \
        onpc_preview_shell_start_time 'GNOME Shell'
}

onpc_preview_process_is_running() {
    local process_group session start_time state
    IFS=' ' read -r state process_group session start_time \
        < <(onpc_preview_read_process_identity "$1") || return 1
    [[ $state != Z ]]
}

onpc_preview_wait_for_readiness() {
    local pid=$1 generation=$2 deadline now
    deadline=$((SECONDS + onpc_preview_ready_timeout))
    while onpc_preview_process_is_running "$pid"; do
        if [[ -n ${ONPC_PREVIEW_READY_PROBE:-} ]] && "$ONPC_PREVIEW_READY_PROBE" "$pid" "$generation"; then
            return 0
        fi
        now=$SECONDS
        if (( now >= deadline )); then
            printf 'Child preview generation %s did not become ready within %ss; log: %s\n' \
                "$generation" "$onpc_preview_ready_timeout" "$onpc_preview_log_path" >&2
            return 1
        fi
        sleep 0.1
    done
    printf 'Child preview generation %s exited before readiness; log: %s\n' \
        "$generation" "$onpc_preview_log_path" >&2
    return 1
}

onpc_preview_source_event_is_reloadable() {
    case $1 in
        *.js|*.mjs|*.css|*.json) return 0 ;;
        *) return 1 ;;
    esac
}

onpc_preview_wait_for_reload() {
    local pid=$1 event monitor_pid='' monitor_start_time='' setup_log event_pipe event_fd
    local deadline status=1
    setup_log="$onpc_preview_log_dir/reload-watcher.log"
    event_pipe="$onpc_preview_root/reload-events.pipe"
    rm -f -- "$event_pipe"
    mkfifo "$event_pipe"
    # Keep one read/write descriptor open before the watcher starts. Otherwise
    # its stdout redirection blocks at FIFO open and it can never write the
    # diagnostic that confirms kernel watches are established.
    exec {event_fd}<>"$event_pipe"
    inotifywait --monitor --recursive \
        --event close_write,moved_to,create,delete --format '%w%f' \
        "$onpc_preview_source_dir" >"$event_pipe" 2>"$setup_log" &
    monitor_pid=$!
    onpc_preview_record_owned_child_process "$monitor_pid" monitor_start_time \
        'child preview reload watcher' || return
    deadline=$((SECONDS + onpc_preview_ready_timeout))
    while ! { [[ -f $setup_log ]] && grep -q '^Watches established\.$' "$setup_log"; }; do
        if ! onpc_preview_owned_process_is_running "$monitor_pid" "$monitor_start_time"; then
            printf 'Child preview reload watcher exited before establishing watches; log: %s\n' \
                "$setup_log" >&2
            break
        fi
        if (( SECONDS >= deadline )); then
            printf 'Child preview reload watcher did not establish watches within %ss; log: %s\n' \
                "$onpc_preview_ready_timeout" "$setup_log" >&2
            break
        fi
        read -r -t 0.05 _ || true
    done
    if [[ -f $setup_log ]] && grep -q '^Watches established\.$' "$setup_log"; then
        if [[ -n ${ONPC_PREVIEW_RELOAD_READY_PATH:-} ]]; then
            : >"$ONPC_PREVIEW_RELOAD_READY_PATH"
        fi
        while onpc_preview_process_is_running "$pid"; do
            if IFS= read -r -t 1 -u "$event_fd" event; then
                if onpc_preview_source_event_is_reloadable "$event"; then
                    status=0
                    break
                fi
            fi
        done
    fi
    onpc_preview_stop_owned_process "$monitor_pid" "$monitor_start_time" \
        'child preview reload watcher' || status=1
    exec {event_fd}>&-
    rm -f -- "$event_pipe"
    return "$status"
}

onpc_preview_stop_shell() {
    local candidate='' discovery_status=0 status=0
    if [[ ${onpc_preview_headless:-0} != 1 \
            && -z ${onpc_preview_devkit_pid:-} \
            && -n ${onpc_preview_shell_pid:-} \
            && -n ${onpc_preview_shell_start_time:-} ]] \
            && candidate=$(onpc_preview_find_mutter_devkit_descendant); then
        onpc_preview_devkit_pid=$candidate
        onpc_preview_record_owned_process "$onpc_preview_devkit_pid" \
            onpc_preview_devkit_start_time 'Mutter Devkit' || status=1
    else
        discovery_status=$?
        if (( discovery_status > 1 )); then
            status=1
        fi
    fi
    if [[ -n ${onpc_preview_shell_pid:-} ]]; then
        onpc_preview_stop_owned_process "$onpc_preview_shell_pid" \
            "${onpc_preview_shell_start_time:-}" 'GNOME Shell' || status=1
        onpc_preview_shell_pid=''
        onpc_preview_shell_start_time=''
    fi
    if [[ -n ${onpc_preview_devkit_pid:-} ]]; then
        onpc_preview_stop_owned_process "$onpc_preview_devkit_pid" \
            "${onpc_preview_devkit_start_time:-}" 'Mutter Devkit' || status=1
        onpc_preview_devkit_pid=''
        onpc_preview_devkit_start_time=''
    fi
    return "$status"
}

onpc_preview_read_process_identity() {
    local pid=$1 process_stat
    local -a fields
    [[ $pid =~ ^[0-9]+$ && -r /proc/$pid/stat ]] || return 1
    IFS= read -r process_stat <"/proc/$pid/stat" || return 1
    # The command name is parenthesized and may itself contain spaces or a
    # closing parenthesis. Remove through the final ") " before indexing the
    # stable fields that follow it.
    process_stat=${process_stat##*) }
    [[ -n $process_stat ]] || return 1
    read -r -a fields <<<"$process_stat"
    (( ${#fields[@]} >= 20 )) || return 1
    # state, process group, session, and kernel start time respectively.
    printf '%s %s %s %s\n' \
        "${fields[0]}" "${fields[2]}" "${fields[3]}" "${fields[19]}"
}

onpc_preview_record_owned_process() {
    local pid=$1 start_time_variable=$2 label=$3
    local max_attempts=${4:-50} retry_interval=${5:-0.01}
    local attempt process_group session start_time state
    printf -v "$start_time_variable" '%s' ''
    for (( attempt = 0; attempt < max_attempts; attempt++ )); do
        if IFS=' ' read -r state process_group session start_time \
                < <(onpc_preview_read_process_identity "$pid"); then
            printf -v "$start_time_variable" '%s' "$start_time"
            if [[ $state != Z && $process_group == "$pid" && $session == "$pid" ]]; then
                return 0
            fi
        else
            printf '%s process %s exited before ownership could be recorded.\n' \
                "$label" "$pid" >&2
            return 1
        fi
        sleep "$retry_interval"
    done
    printf '%s process %s did not become its expected session and process-group leader.\n' \
        "$label" "$pid" >&2
    return 1
}

onpc_preview_record_owned_child_process() {
    local pid=$1 start_time_variable=$2 label=$3
    local max_attempts=${4:-50} retry_interval=${5:-0.01}
    local attempt process_group session start_time state
    printf -v "$start_time_variable" '%s' ''
    for (( attempt = 0; attempt < max_attempts; attempt++ )); do
        if IFS=' ' read -r state process_group session start_time \
                < <(onpc_preview_read_process_identity "$pid"); then
            if [[ ${ONPC_PREVIEW_DIAGNOSE_DEVKIT_REGISTRATION:-0} == 1 \
                    && $label == 'Mutter Devkit' ]]; then
                # Report the identity already consumed here. Extra /proc reads
                # before registration can obscure a short-lived transition.
                printf 'Mutter Devkit checked identity: at=%s pid=%s state=%s pgrp=%s session=%s start=%s\n' \
                    "$EPOCHREALTIME" "$pid" "$state" "$process_group" \
                    "$session" "$start_time" >&2
            fi
            if [[ $state != Z && -n $start_time ]]; then
                printf -v "$start_time_variable" '%s' "$start_time"
                return 0
            fi
        else
            printf '%s process %s exited before ownership could be recorded.\n' \
                "$label" "$pid" >&2
            return 1
        fi
        sleep "$retry_interval"
    done
    printf '%s process %s did not remain running while ownership was recorded.\n' \
        "$label" "$pid" >&2
    return 1
}

onpc_preview_process_parent() {
    local pid=$1 field value remainder
    [[ $pid =~ ^[0-9]+$ && -r /proc/$pid/status ]] || return 1
    while read -r field value remainder; do
        if [[ $field == PPid: ]]; then
            [[ $value =~ ^[0-9]+$ ]] || return 1
            printf '%s\n' "$value"
            return 0
        fi
    done <"/proc/$pid/status"
    return 1
}

onpc_preview_process_is_descendant_of() {
    local process_id=$1 ancestor_id=$2 depth parent_id
    local diagnostic_stage=${3:-}
    for (( depth = 0; depth < 64; depth++ )); do
        if ! parent_id=$(onpc_preview_process_parent "$process_id"); then
            if [[ ${ONPC_PREVIEW_DIAGNOSE_DEVKIT_REGISTRATION:-0} == 1 \
                    && -n $diagnostic_stage ]]; then
                printf 'Mutter Devkit checked ancestry: at=%s stage=%s depth=%s pid=%s parent_unavailable=true\n' \
                    "$EPOCHREALTIME" "$diagnostic_stage" "$depth" "$process_id" >&2
            fi
            return 1
        fi
        if [[ ${ONPC_PREVIEW_DIAGNOSE_DEVKIT_REGISTRATION:-0} == 1 \
                && -n $diagnostic_stage ]]; then
            # Record the value used by the guard, not a later reconstruction.
            printf 'Mutter Devkit checked ancestry: at=%s stage=%s depth=%s pid=%s parent=%s expected_ancestor=%s\n' \
                "$EPOCHREALTIME" "$diagnostic_stage" "$depth" "$process_id" "$parent_id" "$ancestor_id" >&2
        fi
        [[ $parent_id == "$ancestor_id" ]] && return 0
        (( parent_id > 1 )) || return 1
        process_id=$parent_id
    done
    return 1
}

onpc_preview_find_mutter_devkit_descendant() {
    local child children_path found='' index=0 parent
    local -a children queue
    onpc_preview_owned_process_identity_matches \
        "${onpc_preview_shell_pid:-}" "${onpc_preview_shell_start_time:-}" || return 1
    queue=("$onpc_preview_shell_pid")
    while (( index < ${#queue[@]} )); do
        parent=${queue[index++]}
        children_path="/proc/$parent/task/$parent/children"
        [[ -r $children_path ]] || continue
        children=()
        read -r -a children <"$children_path" || true
        for child in "${children[@]}"; do
            [[ $child =~ ^[0-9]+$ ]] || continue
            (( ${#queue[@]} < 4096 )) || {
                printf '%s\n' 'Refusing Mutter Devkit discovery because the owned Shell descendant tree exceeded 4096 processes.' >&2
                return 2
            }
            queue+=("$child")
            [[ /proc/$child/exe -ef "$onpc_preview_devkit_path" ]] || continue
            onpc_preview_process_is_descendant_of \
                "$child" "$onpc_preview_shell_pid" discovery || continue
            if [[ -n $found ]]; then
                printf '%s\n' 'Refusing Mutter Devkit discovery because multiple matching owned descendants were found.' >&2
                return 2
            fi
            found=$child
        done
    done
    [[ -n $found ]] || return 1
    printf '%s\n' "$found"
}

onpc_preview_diagnose_mutter_devkit_registration() {
    # Diagnostic observations, never ownership evidence or a cleanup fallback.
    # Keep command names, arguments, environments and executable paths private.
    # These reads are not atomic and do not replace the checked guard values.
    local stage=$1 pid depth parent state process_group session start_time
    local executable_matches=false
    [[ /proc/$onpc_preview_devkit_pid/exe -ef "$onpc_preview_devkit_path" ]] \
        && executable_matches=true
    printf 'Mutter Devkit registration diagnostic: at=%s stage=%s viewer_pid=%s recorded_start=%s executable_matches_now=%s shell_pid=%s shell_recorded_start=%s\n' \
        "$EPOCHREALTIME" "$stage" "$onpc_preview_devkit_pid" \
        "$onpc_preview_devkit_start_time" "$executable_matches" \
        "$onpc_preview_shell_pid" "$onpc_preview_shell_start_time" >&2
    # Observe the Shell independently even when it is no longer in the chain.
    for pid in "$onpc_preview_shell_pid" "$onpc_preview_devkit_pid"; do
        if IFS=' ' read -r state process_group session start_time \
                < <(onpc_preview_read_process_identity "$pid"); then
            printf 'Mutter Devkit registration identity: pid=%s state=%s pgrp=%s session=%s start=%s\n' \
                "$pid" "$state" "$process_group" "$session" "$start_time" >&2
        else
            printf 'Mutter Devkit registration identity: pid=%s unavailable=true\n' "$pid" >&2
        fi
    done
    pid=$onpc_preview_devkit_pid
    for (( depth = 0; depth < 64; depth++ )); do
        if ! parent=$(onpc_preview_process_parent "$pid"); then
            printf 'Mutter Devkit registration ancestry: depth=%s pid=%s parent_unavailable=true\n' \
                "$depth" "$pid" >&2
            return 0
        fi
        printf 'Mutter Devkit registration ancestry: depth=%s pid=%s parent=%s\n' \
            "$depth" "$pid" "$parent" >&2
        [[ $parent == "$onpc_preview_shell_pid" ]] && return 0
        (( parent > 1 )) || return 0
        pid=$parent
    done
    printf '%s\n' 'Mutter Devkit registration ancestry: depth_limit=true' >&2
    return 0
}

onpc_preview_record_mutter_devkit() {
    local candidate='' deadline discovery_status
    [[ -z ${onpc_preview_devkit_pid:-} ]] || return 0
    deadline=$((SECONDS + onpc_preview_ready_timeout))
    while onpc_preview_owned_process_identity_matches \
            "${onpc_preview_shell_pid:-}" "${onpc_preview_shell_start_time:-}"; do
        if candidate=$(onpc_preview_find_mutter_devkit_descendant); then
            onpc_preview_devkit_pid=$candidate
            # Keep multi-read diagnostic snapshots after the registration
            # guards, so they cannot give a racing child extra time to settle.
            # Devkit calls setsid() after its remote-desktop context is ready,
            # but GTK's host backend can map the viewer before that happens.
            # Record the already ancestry-verified child immediately by exact
            # PID and kernel start time. Cleanup will use its process group if
            # it later becomes the leader, or signal only this recorded PID.
            onpc_preview_record_owned_child_process \
                "$onpc_preview_devkit_pid" onpc_preview_devkit_start_time \
                'Mutter Devkit' || return
            if ! [[ /proc/$onpc_preview_devkit_pid/exe -ef "$onpc_preview_devkit_path" ]]; then
                printf '%s\n' 'Refusing Mutter Devkit ownership because its executable or Shell ancestry changed during registration.' >&2
                onpc_preview_diagnose_mutter_devkit_registration executable || true
                return 1
            fi
            if ! onpc_preview_process_is_descendant_of \
                    "$onpc_preview_devkit_pid" "$onpc_preview_shell_pid" registration; then
                printf '%s\n' 'Refusing Mutter Devkit ownership because its executable or Shell ancestry changed during registration.' >&2
                onpc_preview_diagnose_mutter_devkit_registration ancestry || true
                return 1
            fi
            if [[ ${ONPC_PREVIEW_DIAGNOSE_DEVKIT_REGISTRATION:-0} == 1 ]]; then
                onpc_preview_diagnose_mutter_devkit_registration registered || true
            fi
            if onpc_preview_owned_process_is_group_leader \
                    "$onpc_preview_devkit_pid" "$onpc_preview_devkit_start_time"; then
                printf 'Recorded owned Mutter Devkit process group %s from the GNOME Shell descendant tree.\n' \
                    "$onpc_preview_devkit_pid" >&2
            else
                printf 'Recorded owned Mutter Devkit process %s by exact identity from the GNOME Shell descendant tree.\n' \
                    "$onpc_preview_devkit_pid" >&2
            fi
            return 0
        else
            discovery_status=$?
            (( discovery_status == 1 )) || return "$discovery_status"
        fi
        if (( SECONDS >= deadline )); then
            printf 'Mutter Devkit did not appear as an owned GNOME Shell descendant within %ss.\n' \
                "$onpc_preview_ready_timeout" >&2
            return 1
        fi
        sleep 0.05
    done
    printf '%s\n' 'GNOME Shell exited before Mutter Devkit ownership could be recorded.' >&2
    return 1
}

onpc_preview_owned_process_identity_matches() {
    local pid=$1 expected_start_time=$2
    local process_group session start_time state
    [[ -n $expected_start_time ]] || return 1
    IFS=' ' read -r state process_group session start_time \
        < <(onpc_preview_read_process_identity "$pid") || return 1
    [[ -n $state && -n $process_group && -n $session \
        && $start_time == "$expected_start_time" ]]
}

onpc_preview_owned_process_is_group_leader() {
    local pid=$1 expected_start_time=$2
    local process_group session start_time state
    [[ -n $expected_start_time ]] || return 1
    IFS=' ' read -r state process_group session start_time \
        < <(onpc_preview_read_process_identity "$pid") || return 1
    [[ $start_time == "$expected_start_time" \
        && $process_group == "$pid" && $session == "$pid" ]]
}

onpc_preview_owned_process_is_running() {
    local pid=$1 expected_start_time=$2
    local process_group session start_time state
    IFS=' ' read -r state process_group session start_time \
        < <(onpc_preview_read_process_identity "$pid") || return 1
    [[ $state != Z && -n $process_group && -n $session \
        && $start_time == "$expected_start_time" ]]
}

onpc_preview_stop_owned_process() {
    local pid=$1 expected_start_time=$2 label=$3 attempt
    [[ $pid =~ ^[0-9]+$ && -n $expected_start_time ]] || {
        printf 'Refusing to signal %s because no complete owned-process identity was recorded.\n' \
            "$label" >&2
        return 1
    }
    if ! onpc_preview_owned_process_identity_matches "$pid" "$expected_start_time"; then
        if onpc_preview_process_group_is_running "$pid"; then
            printf 'Refusing to signal %s process group %s because its recorded leader identity no longer matches.\n' \
                "$label" "$pid" >&2
            return 1
        fi
        wait "$pid" 2>/dev/null || true
        return 0
    fi
    if ! onpc_preview_owned_process_is_group_leader "$pid" "$expected_start_time"; then
        if ! onpc_preview_owned_process_is_running "$pid" "$expected_start_time"; then
            wait "$pid" 2>/dev/null || true
            return 0
        fi
        printf 'Stopping explicitly owned %s process %s by PID because it is not the recorded session and process-group leader.\n' \
            "$label" "$pid" >&2
        kill -TERM -- "$pid" 2>/dev/null || true
        for (( attempt = 0; attempt < onpc_preview_stop_attempts; attempt++ )); do
            onpc_preview_owned_process_is_running \
                "$pid" "$expected_start_time" || break
            sleep "$onpc_preview_stop_interval"
        done
        if onpc_preview_owned_process_is_running "$pid" "$expected_start_time"; then
            printf 'Explicitly owned %s process %s ignored SIGTERM; escalating that PID to SIGKILL.\n' \
                "$label" "$pid" >&2
            kill -KILL -- "$pid" 2>/dev/null || true
            for (( attempt = 0; attempt < onpc_preview_stop_attempts; attempt++ )); do
                onpc_preview_owned_process_is_running \
                    "$pid" "$expected_start_time" || break
                sleep "$onpc_preview_stop_interval"
            done
        fi
        wait "$pid" 2>/dev/null || true
        if onpc_preview_owned_process_is_running "$pid" "$expected_start_time"; then
            printf '%s process %s survived direct SIGKILL.\n' "$label" "$pid" >&2
            return 1
        fi
        return 0
    fi
    if ! onpc_preview_process_group_is_running "$pid"; then
        wait "$pid" 2>/dev/null || true
        return 0
    fi

    printf 'Stopping owned %s process group %s with SIGTERM.\n' "$label" "$pid" >&2
    kill -TERM -- "-$pid" 2>/dev/null || true
    for (( attempt = 0; attempt < onpc_preview_stop_attempts; attempt++ )); do
        onpc_preview_process_group_is_running "$pid" || break
        sleep "$onpc_preview_stop_interval"
    done
    if onpc_preview_process_group_is_running "$pid"; then
        if ! onpc_preview_owned_process_is_group_leader "$pid" "$expected_start_time"; then
            printf 'Refusing SIGKILL for %s process group %s because its recorded leader identity no longer matches.\n' \
                "$label" "$pid" >&2
            return 1
        fi
        printf 'Owned %s process group %s ignored SIGTERM; escalating to SIGKILL.\n' \
            "$label" "$pid" >&2
        kill -KILL -- "-$pid" 2>/dev/null || true
        for (( attempt = 0; attempt < onpc_preview_stop_attempts; attempt++ )); do
            onpc_preview_process_group_is_running "$pid" || break
            sleep "$onpc_preview_stop_interval"
        done
    fi
    wait "$pid" 2>/dev/null || true
    if onpc_preview_process_group_is_running "$pid"; then
        printf '%s process group %s survived SIGKILL.\n' "$label" "$pid" >&2
        return 1
    fi
}

onpc_preview_process_group_is_running() {
    local pid=$1
    # procps does not expose a portable process-group selector. Enumerate only
    # status and process-group metadata, then match the already recorded group;
    # this never infers ownership from environment or other ambient state.
    LC_ALL=C ps -e -o stat= -o pgrp= 2>/dev/null \
        | awk -v expected="$pid" \
            '$2 == expected && $1 !~ /^Z/ { found = 1 } END { exit !found }'
}

onpc_preview_stop_private_services() {
    local status=0
    if [[ -n ${onpc_preview_wireplumber_pid:-} ]]; then
        onpc_preview_stop_owned_process "$onpc_preview_wireplumber_pid" \
            "${onpc_preview_wireplumber_start_time:-}" \
            'private WirePlumber' || status=1
        onpc_preview_wireplumber_pid=''
        onpc_preview_wireplumber_start_time=''
    fi
    if [[ -n ${onpc_preview_registry_pid:-} ]]; then
        onpc_preview_stop_owned_process "$onpc_preview_registry_pid" \
            "${onpc_preview_registry_start_time:-}" \
            'AT-SPI registry' || status=1
        onpc_preview_registry_pid=''
        onpc_preview_registry_start_time=''
    fi
    if [[ -n ${onpc_preview_pipewire_pid:-} ]]; then
        onpc_preview_stop_owned_process "$onpc_preview_pipewire_pid" \
            "${onpc_preview_pipewire_start_time:-}" \
            'private PipeWire' || status=1
        onpc_preview_pipewire_pid=''
        onpc_preview_pipewire_start_time=''
    fi
    if [[ -n ${onpc_preview_bus_pid:-} ]]; then
        onpc_preview_stop_owned_process "$onpc_preview_bus_pid" \
            "${onpc_preview_bus_start_time:-}" \
            'private session bus' || status=1
        onpc_preview_bus_pid=''
        onpc_preview_bus_start_time=''
    fi
    return "$status"
}

onpc_preview_cleanup() {
    # A signal can interrupt the reload loop's `IFS= read`, whose empty IFS
    # then applies here and stops process identities from being parsed.
    local status=0 IFS=$' \t\n'
    onpc_preview_stop_shell || status=1
    onpc_preview_stop_private_services || status=1
    # The wrapper creates this private root with mktemp. Refuse broad or
    # caller-supplied locations before removing its isolated runtime state.
    [[ ${onpc_preview_root:-} == /tmp/* && "$onpc_preview_root" != /tmp/ ]] || return "$status"
    rm -rf -- "$onpc_preview_root"
    return "$status"
}
