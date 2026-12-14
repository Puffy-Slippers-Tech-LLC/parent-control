#!/bin/sh
# Run an installed command from the checkout with the preview's sample data.
export PYTHONDONTWRITEBYTECODE=1 ONPC_PREVIEW_AUTH=1
export OH_NO_PARENT_CONTROL_PREVIEW_LANGUAGE_FILE=/run/onpc-preview/state/language
case ${0##*/} in
    oh-no-parent-control-parent)
        export PYTHONPATH=/src:/src/parent
        exec python3 -m oh_no_parent_control_parent.main --preview "$@" ;;
    *)
        export PYTHONPATH=/src:/src/kiosk
        exec python3 -m oh_no_parent_control_kiosk.main --preview --child-overlay "$@" ;;
esac
