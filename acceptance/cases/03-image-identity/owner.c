/* Case 03: which image does a piece of code believe it lives in?
 *
 * dladdr() on the address of an internal static variable reports the image
 * that contains it. The same object file gives a different answer when it is
 * linked statically into the program and when it is placed in a shared library.
 * Programs that find resources relative to their own module depend on this.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <string.h>

static int marker;

const char *skiff_owner_image(void) {
    Dl_info info;
    if (dladdr(&marker, &info) == 0 || info.dli_fname == NULL) {
        return "unknown";
    }
    const char *slash = strrchr(info.dli_fname, '/');
    return slash ? slash + 1 : info.dli_fname;
}
