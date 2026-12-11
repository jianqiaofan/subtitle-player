"""Windows 进程回环内录。

采集各程序送进音频引擎的声音，不绑定某一只播放设备。
调用方指定格式；这里固定为 48000 Hz、立体声、32-bit float。
排除录音进程自己的整棵进程树，避免把本程序的播放再录进去。
"""

from __future__ import annotations

import ctypes
import sys
import uuid
from ctypes import wintypes


CAPTURE_RATE = 48000
CAPTURE_CHANNELS = 2

_PROCESS_LOOPBACK = 1
_EXCLUDE_TREE = 1
_INCLUDE_TREE = 0
_VT_BLOB = 65
_SHAREMODE_SHARED = 0
_LOOPBACK = 0x00020000
_EVENTCALLBACK = 0x00040000
_SRC_DEFAULT_QUALITY = 0x08000000
_AUTOCONVERTPCM = 0x80000000
_BUFFER_SILENT = 0x2
_COINIT_MULTITHREADED = 0
_WAIT_OBJECT_0 = 0
_MIN_BUILD = 20348

_IID_UNKNOWN = uuid.UUID("00000000-0000-0000-C000-000000000046")
_IID_AUDIO_CLIENT = uuid.UUID("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2")
_IID_AUDIO_CAPTURE = uuid.UUID("C8ADBD64-E71E-48a0-A4DE-185C395CD317")
_IID_COMPLETION = uuid.UUID("41D949AB-9862-444A-80F6-C261334DA5EB")
_IID_AGILE = uuid.UUID("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90")
_DEVICE = "VAD\\Process_Loopback"


class ProcessLoopbackError(RuntimeError):
    pass


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS(ctypes.Structure):
    _fields_ = [
        ("TargetProcessId", wintypes.DWORD),
        ("ProcessLoopbackMode", wintypes.DWORD),
    ]


class AUDIOCLIENT_ACTIVATION_PARAMS(ctypes.Structure):
    _fields_ = [
        ("ActivationType", wintypes.DWORD),
        ("ProcessLoopbackParams", AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS),
    ]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", wintypes.USHORT),
        ("reserved1", wintypes.USHORT),
        ("reserved2", wintypes.USHORT),
        ("reserved3", wintypes.USHORT),
        ("cbSize", wintypes.ULONG),
        ("pad", wintypes.ULONG),
        ("pBlobData", ctypes.c_void_p),
    ]


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


_HRESULT = ctypes.c_long
_PVOID = ctypes.c_void_p
_PPVOID = ctypes.POINTER(_PVOID)

_QI = ctypes.WINFUNCTYPE(_HRESULT, _PVOID, _PVOID, _PPVOID)
_ADDREF = ctypes.WINFUNCTYPE(ctypes.c_ulong, _PVOID)
_RELEASE = ctypes.WINFUNCTYPE(ctypes.c_ulong, _PVOID)
_COMPLETED = ctypes.WINFUNCTYPE(_HRESULT, _PVOID, _PVOID)
_INITIALIZE = ctypes.WINFUNCTYPE(
    _HRESULT,
    _PVOID,
    ctypes.c_uint,
    wintypes.DWORD,
    ctypes.c_int64,
    ctypes.c_int64,
    _PVOID,
    _PVOID,
)
_SIMPLE = ctypes.WINFUNCTYPE(_HRESULT, _PVOID)
_SETEVENT = ctypes.WINFUNCTYPE(_HRESULT, _PVOID, wintypes.HANDLE)
_GETSERVICE = ctypes.WINFUNCTYPE(_HRESULT, _PVOID, _PVOID, _PPVOID)
_GETBUFFER = ctypes.WINFUNCTYPE(
    _HRESULT,
    _PVOID,
    _PPVOID,
    ctypes.POINTER(wintypes.UINT),
    ctypes.POINTER(wintypes.DWORD),
    _PVOID,
    _PVOID,
)
_RELEASEBUFFER = ctypes.WINFUNCTYPE(_HRESULT, _PVOID, wintypes.UINT)
_GETPACKET = ctypes.WINFUNCTYPE(_HRESULT, _PVOID, ctypes.POINTER(wintypes.UINT))
_GETRESULT = ctypes.WINFUNCTYPE(_HRESULT, _PVOID, ctypes.POINTER(_HRESULT), _PPVOID)


class _HandlerVtbl(ctypes.Structure):
    _fields_ = [
        ("QueryInterface", _QI),
        ("AddRef", _ADDREF),
        ("Release", _RELEASE),
        ("ActivateCompleted", _COMPLETED),
    ]


class _HandlerObject(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.POINTER(_HandlerVtbl))]


def _guid(value: uuid.UUID) -> GUID:
    return GUID.from_buffer_copy(value.bytes_le)


def _failed(code: int) -> bool:
    return (int(code) & 0xFFFFFFFF) >= 0x80000000


def _hex(code: int) -> str:
    return f"0x{int(code) & 0xFFFFFFFF:08X}"


def _check(code: int, action: str) -> None:
    if _failed(code):
        raise ProcessLoopbackError(f"{action}失败（{_hex(code)}）。")


def _method(interface: _PVOID, index: int, prototype):
    table = ctypes.cast(interface, ctypes.POINTER(_PVOID))[0]
    slot = ctypes.cast(table, ctypes.POINTER(_PVOID))[index]
    return ctypes.cast(slot, prototype)


def _win32():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    kernel32.SetEvent.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def _release(interface: _PVOID | None) -> None:
    if interface is None or not interface.value:
        return
    _method(interface, 2, _RELEASE)(interface)


class _CompletionHandler:
    """激活完成回调。必须回答 IAgileObject，否则回调跨单元时会一直等不到。"""

    def __init__(self) -> None:
        kernel32 = _win32()
        self._kernel32 = kernel32
        self.event = kernel32.CreateEventW(None, True, False, None)
        if not self.event:
            raise ProcessLoopbackError("无法创建内录完成事件。")
        self.refs = 1
        self.supported = {_IID_UNKNOWN, _IID_COMPLETION, _IID_AGILE}

        def query_interface(this, riid, ppv):
            try:
                key = uuid.UUID(bytes_le=ctypes.string_at(riid, 16))
            except ValueError:
                key = None
            if key not in self.supported:
                ppv[0] = None
                return ctypes.c_long(0x80004002).value
            ppv[0] = this
            self.refs += 1
            return 0

        def add_ref(_this):
            self.refs += 1
            return self.refs

        def release(_this):
            self.refs = max(0, self.refs - 1)
            return self.refs

        def completed(_this, _operation):
            self._kernel32.SetEvent(self.event)
            return 0

        self._callbacks = (query_interface, add_ref, release, completed)
        self.vtable = _HandlerVtbl(_QI(query_interface), _ADDREF(add_ref), _RELEASE(release), _COMPLETED(completed))
        self.object = _HandlerObject(ctypes.pointer(self.vtable))

    def close(self) -> None:
        if self.event:
            self._kernel32.CloseHandle(self.event)
            self.event = None


class ProcessLoopbackSession:
    """已打开的进程回环。read 返回下一批 float32 交织样本，没有新数据时返回空字节。"""

    def __init__(self, target_pid: int, *, include_tree: bool = False) -> None:
        self.target_pid = int(target_pid)
        self.include_tree = include_tree
        self.sample_rate = CAPTURE_RATE
        self.channels = CAPTURE_CHANNELS
        self._com = False
        self._client: _PVOID | None = None
        self._capture: _PVOID | None = None
        self._async: _PVOID | None = None
        self._event: wintypes.HANDLE | None = None
        self._mmcss: wintypes.HANDLE | None = None
        self._handler: _CompletionHandler | None = None
        self._activation: AUDIOCLIENT_ACTIVATION_PARAMS | None = None
        self._format: WAVEFORMATEX | None = None

    def open(self) -> None:
        if sys.platform != "win32":
            raise ProcessLoopbackError("进程回环内录只在 Windows 上可用。")
        build = sys.getwindowsversion().build
        if build < _MIN_BUILD:
            raise ProcessLoopbackError(
                f"进程回环需要 Windows 10 内部版本 {_MIN_BUILD} 或更高，当前是 {build}。"
            )
        if ctypes.sizeof(ctypes.c_void_p) != 8 or ctypes.sizeof(PROPVARIANT) != 24:
            raise ProcessLoopbackError("进程回环内录只支持 64 位 Windows。")
        if ctypes.sizeof(AUDIOCLIENT_ACTIVATION_PARAMS) != 12:
            raise ProcessLoopbackError("内录参数结构尺寸异常。")

        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        ole32.CoInitializeEx.restype = _HRESULT
        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None
        self._ole32 = ole32
        status = ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
        if _failed(status):
            raise ProcessLoopbackError(f"无法初始化音频组件（{_hex(status)}）。")
        self._com = True
        self._boost_thread()
        self._activate()
        self._start_client()

    def read(self) -> bytes:
        if self._capture is None or self._event is None:
            return b""
        _win32().WaitForSingleObject(self._event, 100)
        return self._drain()

    def close(self) -> None:
        client = self._client
        self._client = None
        if client is not None and client.value:
            try:
                _method(client, 11, _SIMPLE)(client)
            except Exception:
                pass
        _release(self._capture)
        self._capture = None
        _release(client)
        _release(self._async)
        self._async = None
        if self._mmcss:
            try:
                avrt = ctypes.WinDLL("avrt")
                avrt.AvRevertMmThreadCharacteristics.argtypes = [wintypes.HANDLE]
                avrt.AvRevertMmThreadCharacteristics.restype = wintypes.BOOL
                avrt.AvRevertMmThreadCharacteristics(self._mmcss)
            except Exception:
                pass
            self._mmcss = None
        if self._event:
            _win32().CloseHandle(self._event)
            self._event = None
        if self._handler is not None:
            self._handler.close()
            self._handler = None
        if self._com:
            self._ole32.CoUninitialize()
            self._com = False

    def __enter__(self) -> ProcessLoopbackSession:
        self.open()
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def _boost_thread(self) -> None:
        try:
            avrt = ctypes.WinDLL("avrt")
            avrt.AvSetMmThreadCharacteristicsW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
            avrt.AvSetMmThreadCharacteristicsW.restype = wintypes.HANDLE
            index = wintypes.DWORD(0)
            handle = avrt.AvSetMmThreadCharacteristicsW("Pro Audio", ctypes.byref(index))
            if handle:
                self._mmcss = handle
        except Exception:
            self._mmcss = None

    def _activate(self) -> None:
        mode = _INCLUDE_TREE if self.include_tree else _EXCLUDE_TREE
        params = AUDIOCLIENT_ACTIVATION_PARAMS()
        params.ActivationType = _PROCESS_LOOPBACK
        params.ProcessLoopbackParams.TargetProcessId = self.target_pid
        params.ProcessLoopbackParams.ProcessLoopbackMode = mode
        self._activation = params

        variant = PROPVARIANT()
        variant.vt = _VT_BLOB
        variant.cbSize = ctypes.sizeof(params)
        variant.pBlobData = ctypes.addressof(params)

        handler = _CompletionHandler()
        self._handler = handler
        handler_ptr = ctypes.pointer(handler.object)
        self._handler_ptr = handler_ptr
        mmdev = ctypes.WinDLL("mmdevapi")
        activate = mmdev.ActivateAudioInterfaceAsync
        activate.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(GUID), ctypes.POINTER(PROPVARIANT), _PVOID, _PPVOID]
        activate.restype = _HRESULT

        iid = _guid(_IID_AUDIO_CLIENT)
        async_slot = _PVOID()
        status = activate(
            _DEVICE,
            ctypes.byref(iid),
            ctypes.byref(variant),
            ctypes.cast(handler_ptr, _PVOID),
            ctypes.byref(async_slot),
        )
        _check(status, "打开进程回环")
        self._async = async_slot

        waited = _win32().WaitForSingleObject(handler.event, 5000)
        if waited != _WAIT_OBJECT_0:
            raise ProcessLoopbackError("内录启动超时。")

        activate_hr = _HRESULT()
        client = _PVOID()
        status = _method(async_slot, 3, _GETRESULT)(async_slot, ctypes.byref(activate_hr), ctypes.byref(client))
        _check(status, "取得内录接口")
        _check(activate_hr.value, "激活内录接口")
        if not client.value:
            raise ProcessLoopbackError("系统没有返回内录接口。")
        self._client = client

    def _start_client(self) -> None:
        client = self._client
        assert client is not None
        audio_format = _float_format()
        self._format = audio_format
        flags = _LOOPBACK | _EVENTCALLBACK | _AUTOCONVERTPCM | _SRC_DEFAULT_QUALITY
        status = _method(client, 3, _INITIALIZE)(
            client,
            _SHAREMODE_SHARED,
            flags,
            0,
            0,
            ctypes.addressof(audio_format),
            None,
        )
        if _failed(status):
            flags = _LOOPBACK | _AUTOCONVERTPCM | _SRC_DEFAULT_QUALITY
            status = _method(client, 3, _INITIALIZE)(
                client,
                _SHAREMODE_SHARED,
                flags,
                0,
                0,
                ctypes.addressof(audio_format),
                None,
            )
        _check(status, "初始化内录格式")

        event = _win32().CreateEventW(None, False, False, None)
        if not event:
            raise ProcessLoopbackError("无法创建内录数据事件。")
        self._event = event
        if flags & _EVENTCALLBACK:
            status = _method(client, 13, _SETEVENT)(client, event)
            _check(status, "设置内录事件")

        capture = _PVOID()
        capture_iid = _guid(_IID_AUDIO_CAPTURE)
        status = _method(client, 14, _GETSERVICE)(client, ctypes.addressof(capture_iid), ctypes.byref(capture))
        _check(status, "取得内录数据口")
        if not capture.value:
            raise ProcessLoopbackError("系统没有返回内录数据口。")
        self._capture = capture
        _check(_method(client, 10, _SIMPLE)(client), "开始内录")

    def _drain(self) -> bytes:
        capture = self._capture
        if capture is None:
            return b""
        chunks: list[bytes] = []
        frame_bytes = self.channels * 4
        packet = wintypes.UINT()
        while True:
            status = _method(capture, 5, _GETPACKET)(capture, ctypes.byref(packet))
            if _failed(status) or packet.value == 0:
                break
            data = _PVOID()
            frames = wintypes.UINT()
            buffer_flags = wintypes.DWORD()
            status = _method(capture, 3, _GETBUFFER)(
                capture,
                ctypes.byref(data),
                ctypes.byref(frames),
                ctypes.byref(buffer_flags),
                None,
                None,
            )
            if _failed(status):
                break
            size = int(frames.value) * frame_bytes
            try:
                if size <= 0:
                    payload = b""
                elif buffer_flags.value & _BUFFER_SILENT or not data.value:
                    payload = bytes(size)
                else:
                    payload = ctypes.string_at(data.value, size)
            finally:
                _method(capture, 4, _RELEASEBUFFER)(capture, frames)
            if payload:
                chunks.append(payload)
        return b"".join(chunks)


def _float_format() -> WAVEFORMATEX:
    fmt = WAVEFORMATEX()
    fmt.wFormatTag = 3
    fmt.nChannels = CAPTURE_CHANNELS
    fmt.nSamplesPerSec = CAPTURE_RATE
    fmt.wBitsPerSample = 32
    fmt.nBlockAlign = CAPTURE_CHANNELS * 4
    fmt.nAvgBytesPerSec = CAPTURE_RATE * fmt.nBlockAlign
    fmt.cbSize = 0
    return fmt
