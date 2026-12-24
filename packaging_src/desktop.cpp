// SPDX-License-Identifier: GPL-3.0-or-later
// Only Finish can opt in. Upgrades refresh an existing Field-owned copy
// of the MSI-created Start shortcut. Never launch Field or invoke a shell.
#include <windows.h>
#include <msiquery.h>
#include <shlobj.h>
#include <string>
#include <fstream>
#include <vector>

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

bool owned(HANDLE file) {
    FILE_ID_INFO id{}, saved{};
    DWORD size = sizeof(saved);
    BY_HANDLE_FILE_INFORMATION info{};
    return GetFileInformationByHandle(file, &info) && info.nNumberOfLinks == 1 &&
        !(info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) &&
        GetFileInformationByHandleEx(file, FileIdInfo, &id, sizeof(id)) &&
        RegGetValueW(HKEY_CURRENT_USER, key, value, RRF_RT_REG_BINARY, nullptr,
            &saved, &size) == ERROR_SUCCESS && size == sizeof(id) && !memcmp(&id, &saved, size);
}

bool update(bool create) {
    const auto menu = link(FOLDERID_Programs);
    const auto desktop = link(FOLDERID_Desktop);
    if (menu.empty() || desktop.empty()) return false;
    std::ifstream source(menu.c_str(), std::ios::binary | std::ios::ate);
    const std::streamoff length = source.tellg();
    if (length <= 0 || length > 1024 * 1024) return false;
    std::vector<char> data(static_cast<size_t>(length));
    if (!source.seekg(0).read(data.data(), length)) return false;

    // Never truncate by name. Check and write through the very same handle.
    HANDLE file = CreateFileW(desktop.c_str(), GENERIC_WRITE | FILE_READ_ATTRIBUTES | DELETE,
        FILE_SHARE_READ, nullptr, create ? OPEN_ALWAYS : OPEN_EXISTING,
        FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (file == INVALID_HANDLE_VALUE) return false;
    const bool fresh = create && GetLastError() != ERROR_ALREADY_EXISTS;
    DWORD written = 0;
    bool ok = (fresh || owned(file)) &&
        WriteFile(file, data.data(), static_cast<DWORD>(length), &written, nullptr) &&
        written == length && SetEndOfFile(file);
    if (fresh) {
        FILE_ID_INFO id{};
        ok = ok && GetFileInformationByHandleEx(file, FileIdInfo, &id, sizeof(id)) &&
            RegSetKeyValueW(HKEY_CURRENT_USER, key, value, REG_BINARY, &id, sizeof(id)) == ERROR_SUCCESS;
        if (!ok) {
            FILE_DISPOSITION_INFO disposition{TRUE};
            SetFileInformationByHandle(file, FileDispositionInfo, &disposition, sizeof(disposition));
        }
    }
    CloseHandle(file);
    return ok;
}
}

extern "C" __declspec(dllexport) UINT __stdcall AddDesktopLink(MSIHANDLE) {
    if (!update(true)) {
        MessageBoxW(nullptr, L"Field is installed, but the desktop shortcut could not be added. "
            L"Open Field from Start.", L"Field Setup", MB_OK | MB_ICONWARNING);
    }
    return ERROR_SUCCESS;
}

extern "C" __declspec(dllexport) UINT __stdcall RefreshDesktopLink(MSIHANDLE) {
    update(false);
    return ERROR_SUCCESS;
}

extern "C" __declspec(dllexport) UINT __stdcall RemoveDesktopLink(MSIHANDLE) {
    HANDLE file = CreateFileW(link(FOLDERID_Desktop).c_str(), FILE_READ_ATTRIBUTES | DELETE,
        FILE_SHARE_READ, nullptr, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (file != INVALID_HANDLE_VALUE) {
        if (owned(file)) {
            FILE_DISPOSITION_INFO disposition{TRUE};
            SetFileInformationByHandle(file, FileDispositionInfo, &disposition, sizeof(disposition));
        }
        CloseHandle(file);
    }
    RegDeleteKeyValueW(HKEY_CURRENT_USER, key, value);
    return ERROR_SUCCESS;
}
