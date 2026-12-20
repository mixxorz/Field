// SPDX-License-Identifier: GPL-3.0-or-later
// The Finish dialog runs after InstallFinalize. Copy the MSI-created Start
// shortcut only on explicit request. Never launch Field or invoke a shell.
#include <windows.h>
#include <msiquery.h>
#include <shlobj.h>
#include <string>

namespace {
constexpr auto key = L"Software\\Field\\Installer";
constexpr auto value = L"DesktopLinkId";

std::wstring link(REFKNOWNFOLDERID folder) {
    PWSTR path = nullptr;
    if (FAILED(SHGetKnownFolderPath(folder, 0, nullptr, &path))) return {};
    std::wstring result(path);
    CoTaskMemFree(path);
    return result + L"\\Field.lnk";
}

// Bind cleanup to the specific file, not merely the name Field.lnk.
bool identify(const std::wstring& path, bool remove) {
    HANDLE file = CreateFileW(path.c_str(), FILE_READ_ATTRIBUTES | (remove ? DELETE : 0),
        FILE_SHARE_READ, nullptr, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (file == INVALID_HANDLE_VALUE) return false;
    FILE_ID_INFO id{}, saved{};
    bool ok = GetFileInformationByHandleEx(file, FileIdInfo, &id, sizeof(id));
    if (ok && !remove) {
        ok = RegSetKeyValueW(HKEY_CURRENT_USER, key, value, REG_BINARY, &id, sizeof(id)) == ERROR_SUCCESS;
    } else if (ok) {
        DWORD size = sizeof(saved);
        if (RegGetValueW(HKEY_CURRENT_USER, key, value, RRF_RT_REG_BINARY, nullptr,
                &saved, &size) == ERROR_SUCCESS && size == sizeof(id) && !memcmp(&id, &saved, size)) {
            FILE_DISPOSITION_INFO disposition{TRUE};
            SetFileInformationByHandle(file, FileDispositionInfo, &disposition, sizeof(disposition));
        }
    }
    CloseHandle(file);
    return ok;
}
}

extern "C" __declspec(dllexport) UINT __stdcall AddDesktopLink(MSIHANDLE) {
    const auto menu = link(FOLDERID_Programs);
    const auto desktop = link(FOLDERID_Desktop);
    if (menu.empty() || desktop.empty() || !CopyFileW(menu.c_str(), desktop.c_str(), TRUE)) {
        MessageBoxW(nullptr, L"Field is installed, but the desktop shortcut could not be added. "
            L"Existing shortcuts are never replaced. Open Field from Start.", L"Field Setup", MB_OK | MB_ICONWARNING);
    } else if (!identify(desktop, false)) {
        MessageBoxW(nullptr, L"The shortcut was created, but you may need to remove it manually "
            L"after uninstalling Field.", L"Field Setup", MB_OK | MB_ICONINFORMATION);
    }
    return ERROR_SUCCESS;
}

extern "C" __declspec(dllexport) UINT __stdcall RemoveDesktopLink(MSIHANDLE) {
    identify(link(FOLDERID_Desktop), true);
    RegDeleteKeyValueW(HKEY_CURRENT_USER, key, value);
    return ERROR_SUCCESS;
}
