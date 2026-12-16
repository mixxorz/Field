// SPDX-License-Identifier: GPL-3.0-or-later
// Field 0.7 native launcher. Only system runtime APIs are linked.
#ifdef _WIN32
#include <windows.h>
#include <stdlib.h>
#include <process.h>
#include <stdio.h>
#include <wchar.h>
int wmain(int argc, wchar_t **argv) {
    wchar_t path[32768];
    DWORD size = GetModuleFileNameW(NULL, path, 32768);
    if (!size || size >= 32768 || !wcsrchr(path, L'\\')) return 1;
    *wcsrchr(path, L'\\') = 0;
    if (!SetCurrentDirectoryW(path)) return 1;
    const wchar_t **args = calloc(argc + 5, sizeof(*args));
    if (!args) return 1;
    args[0] = L"py.exe";
    args[1] = L"-3.12";
    args[2] = L"-I";
    args[3] = L"source\\packaging_src\\start.py";
    for (int i = 1; i < argc; i++) args[3+i] = argv[i];
    intptr_t result = _wspawnvp(_P_WAIT, args[0], args);
    if (result == -1) fwprintf(stderr, L"Install Python 3.12 and the py launcher.\n");
    if (result && argc == 1) {
        fwprintf(stderr, L"Field could not start. Press Enter to close.\n");
        getchar();
    }
    return result ? 1 : 0;
}
#else
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <libgen.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif
int main(int argc, char **argv) {
    char path[PATH_MAX];
#ifdef __APPLE__
    uint32_t size = sizeof(path);
    if (_NSGetExecutablePath(path, &size)) return 1;
#else
    if (!realpath(argv[0], path)) return 1;
#endif
    if (chdir(dirname(path))) return 1;
#ifdef __APPLE__
    if (chdir("../Resources")) return 1;
    const char *old = getenv("PATH");
    char search[8192];
    snprintf(search, sizeof(search), "%s:/Library/Frameworks/Python.framework/Versions/3.12/bin:/opt/homebrew/bin:/usr/local/bin", old ? old : "/usr/bin:/bin");
    setenv("PATH",search,1);
#endif
    char **args = calloc(argc+4, sizeof(*args));
    if (!args) return 1;
    args[0] = "python3.12";
    args[1] = "-I";
    args[2] = "source/packaging_src/start.py";
    for (int i=1; i<argc; i++) args[i+2]=argv[i];
    execvp(args[0],args);
    perror("Field requires Python 3.12");
    return 1;
}
#endif
