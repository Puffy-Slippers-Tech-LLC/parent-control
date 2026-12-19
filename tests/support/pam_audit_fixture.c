/* Host-safe libpam tests use private stacks, never the host audit service. */
#include <errno.h>
#include <security/pam_appl.h>
#include <stdarg.h>
#include <stdio.h>

int audit_open(void)
{
    /* Linux-PAM preserves the module result when kernel auditing is absent. */
    errno = EPROTONOSUPPORT;
    return -1;
}

/* Only private modules compiled with this substitution use the captured
 * stream. Do not interpose on other modules' PAM logging. */
void onpc_test_pam_syslog(const pam_handle_t *pamh, int priority, const char *format, ...)
{
    (void) pamh;
    (void) priority;
    va_list arguments;
    va_start(arguments, format);
    vfprintf(stderr, format, arguments);
    va_end(arguments);
    fputc('\n', stderr);
}
