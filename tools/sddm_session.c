#include <errno.h>
#include <pwd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int
main(int argc, char **argv)
{
    if (argc != 2)
        return EXIT_FAILURE;

    errno = 0;
    const struct passwd *station = getpwnam("oh-no-parent-control");
    if (station == NULL) {
        if (errno != 0)
            goto unknown;
        /* An absent station must not stop an identified ordinary account. */
        const struct passwd *current = getpwuid(getuid());
        if (current == NULL || strcmp(current->pw_name, "oh-no-parent-control") == 0)
            goto unknown;
    }
    if (station != NULL && station->pw_uid != 0 && station->pw_uid == getuid()) {
        char *const kiosk[] = {"/usr/libexec/oh-no-parent-control-kiosk-entry", NULL};
        execv(kiosk[0], kiosk);
    } else {
        /* SDDM gives its Wayland script the entire selected command as one argument. */
        char *const ordinary[] = {"/etc/sddm/wayland-session", argv[1], NULL};
        execv(ordinary[0], ordinary);
    }
    fputs("onpc.kiosk sddm session outcome=failed reason=session-exec\n", stderr);
    return EXIT_FAILURE;

unknown:
    fputs("onpc.kiosk sddm session outcome=failed reason=identity-lookup\n", stderr);
    return EXIT_FAILURE;
}
