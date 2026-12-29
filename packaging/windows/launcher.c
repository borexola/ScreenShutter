/* ScreenShutter.exe and screenshutter.com: the same small program, built once for windows and once for the console.

   A command is handed to the program that is already running, which takes a few milliseconds and does not start Python.
   Only when none is running does this process become it. Rules for the two sides: screenshutter/windows/instance.py. */
#ifndef UNICODE
#define UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <wchar.h>

#define WINDOW_CLASS L"local.screenshutter.ScreenShutter"
#define COMMAND 0x53530001u /* COPYDATASTRUCT.dwData: the words, UTF-16, with a zero after each */
#define TAKEN 0x5353

static void complain(const wchar_t *text)
{
#ifdef CONSOLE
    fwprintf(stderr, L"%ls\n", text);
#else
    MessageBoxW(NULL, text, L"ScreenShutter", MB_ICONERROR | MB_OK);
#endif
}

/* 1 when the running program took it. */
static int hand_over(int count, wchar_t **words)
{
    static const wchar_t *const simple[] = {L"shot", L"ruler", L"area", L"all", L"monitor", L"record"};
    HWND other;
    DWORD process = 0;
    DWORD_PTR answer = 0;
    COPYDATASTRUCT data;
    wchar_t text[256];
    size_t used = 0;
    int i, known = count == 1;
    for (i = 0; count > 1 && i < (int)(sizeof simple / sizeof *simple); i++)
        known |= !lstrcmpW(words[1], simple[i]);
    if (!known || count > 4 || GetEnvironmentVariableW(L"SCREENSHUTTER_RUN", NULL, 0))
        return 0; /* the rest needs an answer on the console, or a look at what was typed; a test script runs here */
    other = FindWindowW(WINDOW_CLASS, NULL);
    if (!other)
        return 0;
    for (i = 1; i < count; i++) {
        size_t length = wcslen(words[i]) + 1;
        if (used + length > 255)
            return 0;
        memcpy(text + used, words[i], length * sizeof(wchar_t));
        used += length;
    }
    text[used++] = 0;
    data.dwData = COMMAND;
    data.cbData = (DWORD)(used * sizeof(wchar_t));
    data.lpData = text;
    GetWindowThreadProcessId(other, &process);
    AllowSetForegroundWindow(process); /* Windows lets only the program in use bring a window to the front */
    return SendMessageTimeoutW(other, WM_COPYDATA, 0, (LPARAM)&data, SMTO_ABORTIFHUNG, 5000, &answer) && answer == TAKEN;
}

static int run(int count, wchar_t **words)
{
    typedef int (*python_main)(int, wchar_t **);
    wchar_t folder[MAX_PATH * 4], start[MAX_PATH * 4 + 32], *end;
    wchar_t **arguments;
    HMODULE python;
    python_main begin;
    int i;
    if (hand_over(count, words))
        return 0;
    GetModuleFileNameW(NULL, folder, MAX_PATH * 4);
    end = wcsrchr(folder, L'\\');
    *end = 0;
    /* What another program set for its own Python, GTK or GStreamer must not reach this one. */
    {
        static const wchar_t *const gone[] = {L"PYTHONHOME", L"PYTHONPATH", L"PYTHONSTARTUP", L"GI_TYPELIB_PATH", L"GTK_PATH",
            L"GTK_EXE_PREFIX", L"GTK_DATA_PREFIX", L"GTK_THEME", L"GSETTINGS_SCHEMA_DIR", L"GDK_PIXBUF_MODULE_FILE", L"GST_PLUGIN_PATH",
            L"GST_PLUGIN_PATH_1_0", L"GST_PLUGIN_SYSTEM_PATH", L"GST_PLUGIN_SYSTEM_PATH_1_0", L"GST_REGISTRY", L"XDG_DATA_DIRS"};
        for (i = 0; i < (int)(sizeof gone / sizeof *gone); i++)
            SetEnvironmentVariableW(gone[i], NULL);
    }
    SetDllDirectoryW(L""); /* never from the folder somebody happens to be in */
    python = LoadLibraryW(L"libpython3.14.dll");
    begin = python ? (python_main)(void *)GetProcAddress(python, "Py_Main") : NULL;
    if (!begin) {
        complain(L"ScreenShutter is damaged: a part of it could not be loaded. Please install it again.");
        return 1;
    }
    swprintf(start, MAX_PATH * 4 + 32, L"%ls\\..\\app\\start.py", folder);
    arguments = calloc(count + 5, sizeof *arguments);
    arguments[0] = words[0];
    arguments[1] = L"-I"; /* nothing from the user's own Python */
    arguments[2] = L"-B";
    arguments[3] = start;
    for (i = 1; i < count; i++)
        arguments[i + 3] = words[i];
    return begin(count + 3, arguments);
}

#ifdef CONSOLE
int wmain(int count, wchar_t **words) { return run(count, words); }
#else
int WINAPI wWinMain(HINSTANCE self, HINSTANCE before, wchar_t *line, int show)
{
    int count;
    wchar_t **words = CommandLineToArgvW(GetCommandLineW(), &count);
    (void)self; (void)before; (void)line; (void)show;
    return run(count, words);
}
#endif
