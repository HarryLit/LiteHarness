"""Windows 文件夹选择器，在独立进程中调用系统文件对话框。"""
import ctypes
import json
import sys
import uuid
from ctypes import wintypes


class GUID(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    def __init__(self, value: str):
        super().__init__((ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le))


def _method(interface, index, result, *arguments):
    vtable = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *arguments)(vtable[index])


def _check(result):
    if result < 0:
        raise OSError(f"Windows 文件夹选择器调用失败: {result & 0xFFFFFFFF:#x}")


def choose_folder():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    ole32 = ctypes.OleDLL("ole32")
    # 必须在创建窗口前设置，失败时继续使用进程已有的 DPI 配置。
    try:
        set_dpi = user32.SetProcessDpiAwarenessContext
        set_dpi.argtypes = [ctypes.c_void_p]
        set_dpi.restype = wintypes.BOOL
        set_dpi(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except AttributeError:
        pass

    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx(None, 2)  # 对话框需要单线程单元。
    dialog = ctypes.c_void_p()
    item = ctypes.c_void_p()
    path = ctypes.c_void_p()
    try:
        clsid = GUID("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7")
        iid = GUID("D57C7288-D4AD-4768-BE02-9D969532D960")
        ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
        ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(dialog))
        options = wintypes.DWORD()
        _check(_method(dialog, 10, ctypes.HRESULT, ctypes.POINTER(wintypes.DWORD))(dialog, ctypes.byref(options)))
        _check(_method(dialog, 9, ctypes.HRESULT, wintypes.DWORD)(dialog, options.value | 0x20 | 0x40 | 0x800))
        _check(_method(dialog, 17, ctypes.HRESULT, wintypes.LPCWSTR)(dialog, "选择项目文件夹"))
        # 保留 HRESULT 以区分用户取消和实际错误。
        show = _method(dialog, 3, ctypes.c_long, wintypes.HWND)
        result = show(dialog, None)
        if result & 0xFFFFFFFF == 0x800704C7:
            return None
        if result < 0:
            raise OSError(f"文件夹选择器打开失败: {result:#x}")
        _check(_method(dialog, 20, ctypes.HRESULT, ctypes.POINTER(ctypes.c_void_p))(dialog, ctypes.byref(item)))
        _check(_method(item, 5, ctypes.HRESULT, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))(item, 0x80058000, ctypes.byref(path)))
        return ctypes.wstring_at(path)
    finally:
        if path.value:
            ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
            ole32.CoTaskMemFree(path)
        if item.value:
            _method(item, 2, wintypes.ULONG)(item)
        if dialog.value:
            _method(dialog, 2, wintypes.ULONG)(dialog)
        ole32.CoUninitialize()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps({"path": choose_folder()}, ensure_ascii=False))
