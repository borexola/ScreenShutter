/* ScreenShutter's own custom actions for the MSI (packaging/windows/msi/ScreenShutter.wxs). Built with MinGW into actions.dll, which
   lives only inside the MSI: nothing of it is installed.

   Why they exist: Windows Installer looks for programs that use the files it is about to replace (InstallValidate) and
   then shows a list of programs to close. The only program that uses these files is ScreenShutter itself, so it is asked
   to leave first, the way it understands (screenshutter/windows/instance.py), before Windows Installer looks. When it
   may not leave (a picture is not saved, a recording runs) the installation stops with that reason, before anything is
   changed, and the old version keeps working.

   LeaveForInstall  immediate, before InstallValidate: asks the running program to leave and waits until every process
                    from the install folder has ended. Sets SS_WAS_RUNNING=1 when it was running.
   StartAgain       immediate, after InstallFinalize: starts it again in the background after an update or a repair.
   OpenWindow       from the last page of the installer ("Open ScreenShutter").
   RunHidden        deferred: runs "<install folder>bin\ScreenShutter.com <arguments>" without a window and waits.
                    CustomActionData: the install folder, a tab, the arguments. */
#ifndef UNICODE
#define UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <msi.h>
#include <msiquery.h>
#include <tlhelp32.h>
#include <wchar.h>

#define WINDOW_CLASS L"local.screenshutter.ScreenShutter"
#define FOR_INSTALL 0x53530004u
#define TAKEN 0x5353
#define REFUSED 0x5354
#define RECORDING 0x5355
#define EXPORT __declspec(dllexport)

static void say(MSIHANDLE install, const wchar_t *text)
{
    MSIHANDLE record = MsiCreateRecord(1);
    MsiRecordSetStringW(record, 0, L"ScreenShutter: [1]");
    MsiRecordSetStringW(record, 1, text);
    MsiProcessMessage(install, INSTALLMESSAGE_INFO, record);
    MsiCloseHandle(record);
}

static void property(MSIHANDLE install, const wchar_t *name, wchar_t *value, DWORD size)
{
    value[0] = 0;
    if (MsiGetPropertyW(install, name, value, &size) != ERROR_SUCCESS)
        value[0] = 0;
}

/* How many processes run a program from `folder` (which ends with a backslash). */
static int ours_running(const wchar_t *folder)
{
    int count = 0;
    size_t length = wcslen(folder);
    PROCESSENTRY32W entry = {.dwSize = sizeof entry};
    HANDLE all = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (all == INVALID_HANDLE_VALUE || !length)
        return 0;
    for (BOOL more = Process32FirstW(all, &entry); more; more = Process32NextW(all, &entry)) {
        HANDLE process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, entry.th32ProcessID);
        wchar_t path[MAX_PATH * 2];
        DWORD size = MAX_PATH * 2;
        if (!process)
            continue;
        if (QueryFullProcessImageNameW(process, 0, path, &size) && size > length && !_wcsnicmp(path, folder, length))
            count++;
        CloseHandle(process);
    }
    CloseHandle(all);
    return count;
}

/* NULL when the program has left (or was not running), else why it stays.
   A copy that is just starting has no window yet, or one that does not answer yet (after an update its first start
   also makes GStreamer's list of plug-ins again), so it is asked again until it answers, for up to a minute. One that
   said yes is only waited for: it may still be finishing a recording it was asked to stop. */
static const wchar_t *ask_to_leave(MSIHANDLE install, const wchar_t *folder)
{
    ULONGLONG end = GetTickCount64() + 60000;
    BOOL said_yes = FALSE, asked = FALSE;
    if (ours_running(folder) || FindWindowW(WINDOW_CLASS, NULL))
        MsiSetPropertyW(install, L"SS_WAS_RUNNING", L"1");
    while (GetTickCount64() < end) {
        HWND window = said_yes ? NULL : FindWindowW(WINDOW_CLASS, NULL);
        if (window) {
            DWORD_PTR answer = 0;
            COPYDATASTRUCT data = {FOR_INSTALL, sizeof(wchar_t), L""};
            if (!asked)
                say(install, L"asking the running program to leave");
            asked = TRUE;
            if (!SendMessageTimeoutW(window, WM_COPYDATA, 0, (LPARAM)&data, SMTO_ABORTIFHUNG, 5000, &answer))
                answer = 0;
            if (answer == REFUSED)
                return L"ScreenShutter has a picture that is not saved. Save it or close it, then choose Retry.";
            if (answer == RECORDING)
                return L"ScreenShutter is recording. Stop the recording first, then choose Retry.";
            said_yes = answer == TAKEN;
        } else if (!ours_running(folder)) {
            return NULL;
        }
        Sleep(250);
    }
    if (!ours_running(folder) && !FindWindowW(WINDOW_CLASS, NULL))
        return NULL;
    return L"ScreenShutter is still running and does not answer. Quit it from its icon beside the clock, "
           L"or end it in Task Manager, then choose Retry.";
}

EXPORT UINT __stdcall LeaveForInstall(MSIHANDLE install)
{
    wchar_t folder[MAX_PATH * 2], level[16];
    property(install, L"INSTALLFOLDER", folder, MAX_PATH * 2);
    property(install, L"UILevel", level, 16);
    for (;;) {
        const wchar_t *why = ask_to_leave(install, folder);
        MSIHANDLE record;
        int choice;
        if (!why)
            return ERROR_SUCCESS;
        MsiSetPropertyW(install, L"SS_STAYS", why);
        say(install, why);
        if (_wtoi(level) <= 2)  /* no windows at all (/qn): the reason is in the log, and the exit code is 1603 */
            return ERROR_INSTALL_FAILURE;
        record = MsiCreateRecord(1);
        MsiRecordSetStringW(record, 0, L"[1]");
        MsiRecordSetStringW(record, 1, why);
        choice = MsiProcessMessage(install, (INSTALLMESSAGE)(INSTALLMESSAGE_USER | MB_RETRYCANCEL | MB_ICONWARNING), record);
        MsiCloseHandle(record);
        if (choice != IDRETRY)
            return choice == IDCANCEL ? ERROR_INSTALL_USEREXIT : ERROR_INSTALL_FAILURE;
    }
}

/* Outside the installer's own job, so it is not ended with the installer. */
static BOOL start(const wchar_t *program, const wchar_t *arguments, BOOL hidden, DWORD wait, DWORD *code)
{
    wchar_t line[MAX_PATH * 4];
    STARTUPINFOW info = {.cb = sizeof info};
    PROCESS_INFORMATION started;
    DWORD flags = (hidden ? CREATE_NO_WINDOW : 0) | CREATE_UNICODE_ENVIRONMENT;
    swprintf(line, MAX_PATH * 4, L"\"%ls\" %ls", program, arguments);
    if (!CreateProcessW(program, line, NULL, NULL, FALSE, flags | CREATE_BREAKAWAY_FROM_JOB, NULL, NULL, &info, &started)
        && !CreateProcessW(program, line, NULL, NULL, FALSE, flags, NULL, NULL, &info, &started))
        return FALSE;
    if (wait && WaitForSingleObject(started.hProcess, wait) == WAIT_OBJECT_0 && code)
        GetExitCodeProcess(started.hProcess, code);
    CloseHandle(started.hThread);
    CloseHandle(started.hProcess);
    return TRUE;
}

static UINT run_from(MSIHANDLE install, const wchar_t *name, const wchar_t *arguments, BOOL hidden, DWORD wait)
{
    wchar_t folder[MAX_PATH * 2], program[MAX_PATH * 2 + 32];
    DWORD code = 0;
    property(install, L"INSTALLFOLDER", folder, MAX_PATH * 2);
    swprintf(program, MAX_PATH * 2 + 32, L"%lsbin\\%ls", folder, name);
    if (!start(program, arguments, hidden, wait, &code))
        say(install, L"could not start the program");
    return ERROR_SUCCESS;  /* never a reason to undo an installation */
}

EXPORT UINT __stdcall StartAgain(MSIHANDLE install)
{
    return run_from(install, L"ScreenShutter.exe", L"--service", FALSE, 0);
}

EXPORT UINT __stdcall OpenWindow(MSIHANDLE install)
{
    return run_from(install, L"ScreenShutter.exe", L"", FALSE, 0);
}

EXPORT UINT __stdcall RunHidden(MSIHANDLE install)
{
    wchar_t data[MAX_PATH * 3], program[MAX_PATH * 2 + 32], *tab;
    DWORD code = 0;
    property(install, L"CustomActionData", data, MAX_PATH * 3);
    tab = wcschr(data, L'\t');
    if (!tab)
        return ERROR_SUCCESS;
    *tab = 0;
    swprintf(program, MAX_PATH * 2 + 32, L"%lsbin\\ScreenShutter.com", data);
    if (!start(program, tab + 1, TRUE, 60000, &code) || code)
        say(install, L"the program could not tidy up after itself; see its own messages");
    return ERROR_SUCCESS;  /* an uninstall goes on: the files must go even then */
}

BOOL WINAPI DllMain(HINSTANCE self, DWORD why, LPVOID nothing)
{
    (void)self; (void)why; (void)nothing;
    return TRUE;
}
