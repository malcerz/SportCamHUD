#pragma once
#include <cstdint>
#include <windows.h>

// Win32 TLS works for DLLs loaded after Python has already created threads.
inline DWORD HudResourceSlot() { static const DWORD slot = TlsAlloc(); return slot; }
inline DWORD HudStaticSlot() { static const DWORD slot = TlsAlloc(); return slot; }
inline void SetHudProfileCounters(uint64_t* resources, uint64_t* statics) {
    TlsSetValue(HudResourceSlot(), resources);
    TlsSetValue(HudStaticSlot(), statics);
}
inline void NoteHudResource() {
    auto* counter = static_cast<uint64_t*>(TlsGetValue(HudResourceSlot()));
    if (counter) ++*counter;
}
inline void NoteHudStaticRebuild() {
    auto* counter = static_cast<uint64_t*>(TlsGetValue(HudStaticSlot()));
    if (counter) ++*counter;
}
template<class F> inline auto ProfileHudResource(F&& create) -> decltype(create()) {
    NoteHudResource();
    return create();
}
