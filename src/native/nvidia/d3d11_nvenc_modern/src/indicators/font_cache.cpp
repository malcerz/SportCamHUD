#include "hud_profile_counters.h"
#include "font_cache.h"
#include <cmath>
#include <algorithm>
#include <vector>
#include <cstdint>
#include <filesystem>

FontCache::FontCache()
    : m_pDWriteFactory(nullptr)
    , m_pDWriteFactory3(nullptr)
    , m_pCustomCollection(nullptr)
{
}

FontCache::~FontCache() {
    Clear();
}

void FontCache::Init(IDWriteFactory* pDWriteFactory) {
    Clear();
    m_pDWriteFactory = pDWriteFactory;
    if (m_pDWriteFactory) {
        m_pDWriteFactory->AddRef();
        m_pDWriteFactory->QueryInterface(__uuidof(IDWriteFactory3), (void**)&m_pDWriteFactory3);
    }

    // Resolve bundled fonts from this DLL, independent of CWD and developer machine.
    static int moduleAnchor;
    HMODULE module = nullptr;
    wchar_t modulePath[32768] = {};
    GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                      reinterpret_cast<LPCWSTR>(&moduleAnchor), &module);
    GetModuleFileNameW(module, modulePath, 32768);
    std::filesystem::path root(modulePath);
    for (int i = 0; i < 4; ++i) root = root.parent_path();
    std::vector<std::wstring> bundledFonts;
    for (const auto& dir : {root / L"third_party", root / L"runtime/common/fonts"}) {
        std::error_code ec;
        for (const auto& entry : std::filesystem::directory_iterator(dir, ec)) {
            auto ext = entry.path().extension().wstring();
            std::transform(ext.begin(), ext.end(), ext.begin(), ::towlower);
            if (ext == L".ttf" || ext == L".otf" || ext == L".ttc")
                bundledFonts.push_back(entry.path().wstring());
        }
    }

    IDWriteFontSetBuilder* pBuilder = nullptr;
    if (m_pDWriteFactory3) {
        ProfileHudResource([&]() { return m_pDWriteFactory3->CreateFontSetBuilder(&pBuilder); });
    }

    for (const auto& fontFile : bundledFonts) {
        const wchar_t* fontPath = fontFile.c_str();
        if (GetFileAttributesW(fontPath) != INVALID_FILE_ATTRIBUTES) {
            AddFontResourceExW(fontPath, FR_PRIVATE, NULL);
            m_loadedFontFiles.push_back(fontPath);

            if (pBuilder && m_pDWriteFactory3) {
                IDWriteFontFaceReference* pFaceRef = nullptr;
                HRESULT hr = ProfileHudResource([&]() { return m_pDWriteFactory3->CreateFontFaceReference(fontPath, nullptr, 0, DWRITE_FONT_SIMULATIONS_NONE, &pFaceRef); });
                if (SUCCEEDED(hr) && pFaceRef) {
                    pBuilder->AddFontFaceReference(pFaceRef);
                    pFaceRef->Release();
                }
            }
        }
    }

    if (pBuilder && m_pDWriteFactory3) {
        IDWriteFontSet* pFontSet = nullptr;
        HRESULT hr = ProfileHudResource([&]() { return pBuilder->CreateFontSet(&pFontSet); });
        if (SUCCEEDED(hr) && pFontSet) {
            IDWriteFontCollection1* pCollection1 = nullptr;
            hr = ProfileHudResource([&]() { return m_pDWriteFactory3->CreateFontCollectionFromFontSet(pFontSet, &pCollection1); });
            if (SUCCEEDED(hr) && pCollection1) {
                if (m_pCustomCollection) m_pCustomCollection->Release();
                m_pCustomCollection = pCollection1;
            }
            pFontSet->Release();
        }
        pBuilder->Release();
    }
}

void FontCache::Clear() {
    // Cached geometries are keyed by format pointer and owned by the D2D factory.
    ClearGeometryCache();
    if (s_pRoundStroke) { s_pRoundStroke->Release(); s_pRoundStroke = nullptr; }

    for (auto& pair : m_formats) {
        if (pair.second) {
            pair.second->Release();
        }
    }
    m_formats.clear();

    for (const auto& path : m_loadedFontFiles) {
        RemoveFontResourceExW(path.c_str(), FR_PRIVATE, NULL);
    }
    m_loadedFontFiles.clear();

    if (m_pCustomCollection) {
        m_pCustomCollection->Release();
        m_pCustomCollection = nullptr;
    }

    if (m_pDWriteFactory3) {
        m_pDWriteFactory3->Release();
        m_pDWriteFactory3 = nullptr;
    }

    if (m_pDWriteFactory) {
        m_pDWriteFactory->Release();
        m_pDWriteFactory = nullptr;
    }
}

bool FontCache::AddCustomFontFile(const std::wstring& fontFilePath) {
    if (fontFilePath.empty()) return false;

    if (std::find(m_loadedFontFiles.begin(), m_loadedFontFiles.end(), fontFilePath) != m_loadedFontFiles.end()) return true;
    if (!m_pDWriteFactory3 || GetFileAttributesW(fontFilePath.c_str()) == INVALID_FILE_ATTRIBUTES) return false;
    IDWriteFontSetBuilder* builder = nullptr;
    if (FAILED(ProfileHudResource([&]() { return m_pDWriteFactory3->CreateFontSetBuilder(&builder); }))) return false;
    auto files = m_loadedFontFiles;
    files.push_back(fontFilePath);
    for (const auto& path : files) {
        IDWriteFontFaceReference* face = nullptr;
        if (SUCCEEDED(ProfileHudResource([&]() { return m_pDWriteFactory3->CreateFontFaceReference(path.c_str(), nullptr, 0,
                DWRITE_FONT_SIMULATIONS_NONE, &face); }))) {
            builder->AddFontFaceReference(face);
            face->Release();
        }
    }
    IDWriteFontSet* set = nullptr;
    IDWriteFontCollection1* collection = nullptr;
    HRESULT hr = ProfileHudResource([&]() { return builder->CreateFontSet(&set); });
    if (SUCCEEDED(hr)) hr = ProfileHudResource([&]() { return m_pDWriteFactory3->CreateFontCollectionFromFontSet(set, &collection); });
    if (set) set->Release();
    builder->Release();
    if (FAILED(hr) || !collection) return false;
    if (m_pCustomCollection) m_pCustomCollection->Release();
    m_pCustomCollection = collection;
    AddFontResourceExW(fontFilePath.c_str(), FR_PRIVATE, NULL);
    m_loadedFontFiles.push_back(fontFilePath);
    return true;
}

IDWriteTextFormat* FontCache::GetFormat(const std::wstring& family, float size, DWRITE_FONT_WEIGHT weight, DWRITE_FONT_STYLE style) {
    if (!m_pDWriteFactory) return nullptr;

    // Parity with the CPU/Intel reference (PIL ImageFont.truetype): the reference
    // never requests bold, it rasterizes the regular face of the font file. Asking
    // DirectWrite for SEMI_BOLD/BOLD on a regular-only font (Digital-7) triggers
    // synthetic emboldening, which made NVIDIA text visibly heavier.
    weight = DWRITE_FONT_WEIGHT_NORMAL;

    int size_key = (int)std::round(size * 10.0f);
    auto key = std::make_tuple(family, size_key, (int)weight, (int)style);
    auto it = m_formats.find(key);
    if (it != m_formats.end()) {
        return it->second;
    }

    std::vector<std::wstring> candidates;
    if (!family.empty()) {
        candidates.push_back(family);
        std::wstring lowerFam = family;
        std::transform(lowerFam.begin(), lowerFam.end(), lowerFam.begin(), ::towlower);
        if (lowerFam.find(L"digital") != std::wstring::npos) {
            candidates.push_back(L"Digital-7 Mono");
            candidates.push_back(L"Digital-7 Mono PL");
            candidates.push_back(L"Digital-7");
            candidates.push_back(L"Digital-7 (mono)");
        }
    }
    candidates.push_back(L"Arial");
    candidates.push_back(L"Segoe UI");

    IDWriteFontCollection* pSysCol = nullptr;
    m_pDWriteFactory->GetSystemFontCollection(&pSysCol);

    IDWriteTextFormat* pFormat = nullptr;

    for (const auto& cand : candidates) {
        UINT32 idx = 0;
        BOOL exists = FALSE;

        // Try custom collection first if available
        if (m_pCustomCollection) {
            if (SUCCEEDED(m_pCustomCollection->FindFamilyName(cand.c_str(), &idx, &exists)) && exists) {
                HRESULT hr = ProfileHudResource([&]() { return m_pDWriteFactory->CreateTextFormat(
                    cand.c_str(),
                    m_pCustomCollection,
                    weight,
                    style,
                    DWRITE_FONT_STRETCH_NORMAL,
                    size,
                    L"en-us",
                    &pFormat
                ); });
                if (SUCCEEDED(hr) && pFormat) break;
            }
        }

        // Try system font collection
        if (pSysCol) {
            if (SUCCEEDED(pSysCol->FindFamilyName(cand.c_str(), &idx, &exists)) && exists) {
                HRESULT hr = ProfileHudResource([&]() { return m_pDWriteFactory->CreateTextFormat(
                    cand.c_str(),
                    NULL,
                    weight,
                    style,
                    DWRITE_FONT_STRETCH_NORMAL,
                    size,
                    L"en-us",
                    &pFormat
                ); });
                if (SUCCEEDED(hr) && pFormat) break;
            }
        }
    }

    // If still not found and Digital was requested, fallback to first family in custom collection
    if (!pFormat && m_pCustomCollection) {
        std::wstring lowerFam = family;
        std::transform(lowerFam.begin(), lowerFam.end(), lowerFam.begin(), ::towlower);
        if (lowerFam.find(L"digital") != std::wstring::npos && m_pCustomCollection->GetFontFamilyCount() > 0) {
            IDWriteFontFamily* pFam1 = nullptr;
            if (SUCCEEDED(m_pCustomCollection->GetFontFamily(0, &pFam1)) && pFam1) {
                IDWriteLocalizedStrings* pNames = nullptr;
                if (SUCCEEDED(pFam1->GetFamilyNames(&pNames)) && pNames) {
                    wchar_t name[128] = { 0 };
                    pNames->GetString(0, name, 128);
                    ProfileHudResource([&]() { return m_pDWriteFactory->CreateTextFormat(
                        name,
                        m_pCustomCollection,
                        weight,
                        style,
                        DWRITE_FONT_STRETCH_NORMAL,
                        size,
                        L"en-us",
                        &pFormat
                    ); });
                    pNames->Release();
                }
                pFam1->Release();
            }
        }
    }

    if (pSysCol) {
        pSysCol->Release();
        pSysCol = nullptr;
    }

    // Final fallback to Arial
    if (!pFormat) {
        ProfileHudResource([&]() { return m_pDWriteFactory->CreateTextFormat(
            L"Arial",
            NULL,
            weight,
            style,
            DWRITE_FONT_STRETCH_NORMAL,
            size,
            L"en-us",
            &pFormat
        ); });
    }

    if (pFormat) {
        m_formats[key] = pFormat;
        return pFormat;
    }
    return nullptr;
}

void FontCache::DrawTextOutlined(
    ID2D1DeviceContext* pD2D,
    const std::wstring& text,
    IDWriteTextFormat* pFormat,
    const D2D1_RECT_F& layoutRect,
    ID2D1Brush* pFillBrush,
    ID2D1Brush* pOutlineBrush,
    float outlineWidth,
    DWRITE_TEXT_ALIGNMENT align
) {
    if (!pD2D || text.empty() || !pFormat || !pFillBrush) return;

    UINT32 len = (UINT32)text.length();
    if (len == 0) return;

    pFormat->SetTextAlignment(align);

    if (outlineWidth > 0.5f && pOutlineBrush) {
        ID2D1Geometry* pGeom = GetTextGeometry(pD2D, text, pFormat, layoutRect, align);
        if (pGeom) {
            // PIL stroke_width=N grows the glyph outline by N px with round joins and
            // stroke_fill alpha 230; a centred geometric stroke of 2N reproduces that
            // without the alpha build-up of the old 12-offset text copies.
            if (!s_pRoundStroke) {
                ID2D1Factory* pFactory = nullptr;
                pD2D->GetFactory(&pFactory);
                if (pFactory) {
                    D2D1_STROKE_STYLE_PROPERTIES sp = D2D1::StrokeStyleProperties(
                        D2D1_CAP_STYLE_ROUND, D2D1_CAP_STYLE_ROUND, D2D1_CAP_STYLE_ROUND,
                        D2D1_LINE_JOIN_ROUND);
                    ProfileHudResource([&]() { return pFactory->CreateStrokeStyle(sp, nullptr, 0, &s_pRoundStroke); });
                    pFactory->Release();
                }
            }
            D2D1_MATRIX_3X2_F oldXf;
            pD2D->GetTransform(&oldXf);
            pD2D->SetTransform(D2D1::Matrix3x2F::Translation(layoutRect.left, layoutRect.top) * oldXf);
            float oldOpacity = pOutlineBrush->GetOpacity();
            pOutlineBrush->SetOpacity(oldOpacity * (230.0f / 255.0f));
            pD2D->DrawGeometry(pGeom, pOutlineBrush, outlineWidth * 2.0f, s_pRoundStroke);
            pOutlineBrush->SetOpacity(oldOpacity);
            pD2D->FillGeometry(pGeom, pFillBrush);
            pD2D->SetTransform(oldXf);
            return;
        }
    }

    pD2D->DrawText(text.c_str(), len, pFormat, &layoutRect, pFillBrush);
}

namespace {

// Collects the glyph-run outlines of a text layout into one path geometry
// (coordinates relative to the layout origin).
class GeometryTextRenderer : public IDWriteTextRenderer {
public:
    GeometryTextRenderer(ID2D1Factory* f, ID2D1GeometrySink* sink) : m_f(f), m_sink(sink) {}

    HRESULT STDMETHODCALLTYPE DrawGlyphRun(void*, FLOAT bx, FLOAT by, DWRITE_MEASURING_MODE,
        const DWRITE_GLYPH_RUN* run, const DWRITE_GLYPH_RUN_DESCRIPTION*, IUnknown*) override {
        ID2D1PathGeometry* pRun = nullptr;
        if (FAILED(ProfileHudResource([&]() { return m_f->CreatePathGeometry(&pRun); }))) return S_OK;
        ID2D1GeometrySink* pRunSink = nullptr;
        if (SUCCEEDED(pRun->Open(&pRunSink))) {
            run->fontFace->GetGlyphRunOutline(run->fontEmSize, run->glyphIndices, run->glyphAdvances,
                run->glyphOffsets, run->glyphCount, run->isSideways, run->bidiLevel % 2, pRunSink);
            pRunSink->Close();
            pRunSink->Release();
            D2D1_MATRIX_3X2_F xf = D2D1::Matrix3x2F::Translation(bx, by);
            pRun->Outline(&xf, m_sink);
        }
        pRun->Release();
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE DrawUnderline(void*, FLOAT, FLOAT, const DWRITE_UNDERLINE*, IUnknown*) override { return S_OK; }
    HRESULT STDMETHODCALLTYPE DrawStrikethrough(void*, FLOAT, FLOAT, const DWRITE_STRIKETHROUGH*, IUnknown*) override { return S_OK; }
    HRESULT STDMETHODCALLTYPE DrawInlineObject(void*, FLOAT, FLOAT, IDWriteInlineObject*, BOOL, BOOL, IUnknown*) override { return S_OK; }
    HRESULT STDMETHODCALLTYPE IsPixelSnappingDisabled(void*, BOOL* d) override { *d = FALSE; return S_OK; }
    HRESULT STDMETHODCALLTYPE GetCurrentTransform(void*, DWRITE_MATRIX* m) override {
        *m = DWRITE_MATRIX{ 1, 0, 0, 1, 0, 0 };
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE GetPixelsPerDip(void*, FLOAT* p) override { *p = 1.0f; return S_OK; }
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID, void**) override { return E_NOINTERFACE; }
    ULONG STDMETHODCALLTYPE AddRef() override { return 1; }
    ULONG STDMETHODCALLTYPE Release() override { return 1; }

private:
    ID2D1Factory* m_f;
    ID2D1GeometrySink* m_sink;
};

} // namespace

ID2D1StrokeStyle* FontCache::s_pRoundStroke = nullptr;
std::unordered_map<std::wstring, ID2D1PathGeometry*> FontCache::s_geomCache;

ID2D1Geometry* FontCache::GetTextGeometry(
    ID2D1DeviceContext* pD2D,
    const std::wstring& text,
    IDWriteTextFormat* pFormat,
    const D2D1_RECT_F& layoutRect,
    DWRITE_TEXT_ALIGNMENT align
) {
    float w = std::max(1.0f, layoutRect.right - layoutRect.left);
    float h = std::max(1.0f, layoutRect.bottom - layoutRect.top);
    wchar_t keyHead[96];
    swprintf_s(keyHead, L"%p|%d|%d|%d|%d|", (void*)pFormat, (int)align,
        (int)pFormat->GetParagraphAlignment(), (int)std::lround(w * 4.0f), (int)std::lround(h * 4.0f));
    std::wstring key = std::wstring(keyHead) + text;
    auto it = s_geomCache.find(key);
    if (it != s_geomCache.end()) return it->second;

    // Values change every frame (speed, distance, ...): keep the cache bounded.
    if (s_geomCache.size() > 4096) ClearGeometryCache();

    ID2D1Factory* pFactory = nullptr;
    pD2D->GetFactory(&pFactory);
    if (!pFactory) return nullptr;

    IDWriteFactory* pDW = nullptr;
    DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED, __uuidof(IDWriteFactory), (IUnknown**)&pDW);
    ID2D1PathGeometry* pGeom = nullptr;
    IDWriteTextLayout* pLayout = nullptr;
    if (pDW && SUCCEEDED(ProfileHudResource([&]() { return pDW->CreateTextLayout(text.c_str(), (UINT32)text.length(), pFormat, w, h, &pLayout); }))) {
        pLayout->SetTextAlignment(align);
        if (SUCCEEDED(ProfileHudResource([&]() { return pFactory->CreatePathGeometry(&pGeom); }))) {
            ID2D1GeometrySink* pSink = nullptr;
            if (SUCCEEDED(pGeom->Open(&pSink))) {
                pSink->SetFillMode(D2D1_FILL_MODE_WINDING);
                GeometryTextRenderer renderer(pFactory, pSink);
                pLayout->Draw(nullptr, &renderer, 0.0f, 0.0f);
                pSink->Close();
                pSink->Release();
            } else {
                pGeom->Release();
                pGeom = nullptr;
            }
        }
        pLayout->Release();
    }
    if (pDW) pDW->Release();
    pFactory->Release();
    if (pGeom) s_geomCache[key] = pGeom;
    return pGeom;
}

void FontCache::ClearGeometryCache() {
    for (auto& kv : s_geomCache) {
        if (kv.second) kv.second->Release();
    }
    s_geomCache.clear();
    for (auto& kv : s_baselineCache) {
        if (kv.second.geom) kv.second.geom->Release();
    }
    s_baselineCache.clear();
    s_pilMetrics.clear();
}

// ---------------------------------------------------------------------------
// PIL-anchored text (parity with src/indicators ImageDraw.text anchors)
// ---------------------------------------------------------------------------

std::unordered_map<std::wstring, FontCache::BaselineText> FontCache::s_baselineCache;
std::map<IDWriteTextFormat*, std::pair<float, float>> FontCache::s_pilMetrics;

bool FontCache::GetPilMetrics(IDWriteTextFormat* pFormat, float* pAscent, float* pDescent) {
    auto it = s_pilMetrics.find(pFormat);
    if (it != s_pilMetrics.end()) {
        *pAscent = it->second.first;
        *pDescent = it->second.second;
        return true;
    }
    float emSize = pFormat->GetFontSize();
    float asc = emSize * 0.8f, desc = emSize * 0.2f;
    IDWriteFontCollection* pCol = nullptr;
    pFormat->GetFontCollection(&pCol);
    WCHAR fam[128] = { 0 };
    pFormat->GetFontFamilyName(fam, 128);
    if (pCol) {
        UINT32 idx = 0; BOOL exists = FALSE;
        if (SUCCEEDED(pCol->FindFamilyName(fam, &idx, &exists)) && exists) {
            IDWriteFontFamily* pFam = nullptr;
            IDWriteFont* pFont = nullptr;
            IDWriteFontFace* pFace = nullptr;
            if (SUCCEEDED(pCol->GetFontFamily(idx, &pFam)) &&
                SUCCEEDED(pFam->GetFirstMatchingFont(pFormat->GetFontWeight(), pFormat->GetFontStretch(), pFormat->GetFontStyle(), &pFont)) &&
                SUCCEEDED(ProfileHudResource([&]() { return pFont->CreateFontFace(&pFace); }))) {
                DWRITE_FONT_METRICS fm;
                pFace->GetMetrics(&fm);
                const void* data = nullptr; UINT32 size = 0; void* ctx = nullptr; BOOL has = FALSE;
                // FreeType (PIL) ascender/descender come from the 'hhea' table.
                if (SUCCEEDED(pFace->TryGetFontTable(DWRITE_MAKE_OPENTYPE_TAG('h', 'h', 'e', 'a'), &data, &size, &ctx, &has)) && has && size >= 8) {
                    const uint8_t* b = (const uint8_t*)data;
                    int16_t a = (int16_t)((b[4] << 8) | b[5]);
                    int16_t d = (int16_t)((b[6] << 8) | b[7]);
                    pFace->ReleaseFontTable(ctx);
                    float k = emSize / (float)fm.designUnitsPerEm;
                    // FreeType 26.6 size metrics: ascender rounded up, descender rounded down.
                    asc = std::ceil(a * k);
                    desc = std::ceil(-d * k);
                } else {
                    float k = emSize / (float)fm.designUnitsPerEm;
                    asc = std::ceil(fm.ascent * k);
                    desc = std::ceil(fm.descent * k);
                }
            }
            if (pFace) pFace->Release();
            if (pFont) pFont->Release();
            if (pFam) pFam->Release();
        }
        pCol->Release();
    }
    s_pilMetrics[pFormat] = std::make_pair(asc, desc);
    *pAscent = asc;
    *pDescent = desc;
    return true;
}

const FontCache::BaselineText* FontCache::GetBaselineText(ID2D1DeviceContext* pD2D, const std::wstring& text, IDWriteTextFormat* pFormat) {
    wchar_t keyHead[48];
    swprintf_s(keyHead, L"B|%p|", (void*)pFormat);
    std::wstring key = std::wstring(keyHead) + text;
    auto it = s_baselineCache.find(key);
    if (it != s_baselineCache.end()) return &it->second;
    if (s_baselineCache.size() > 4096) ClearGeometryCache();

    ID2D1Factory* pFactory = nullptr;
    pD2D->GetFactory(&pFactory);
    if (!pFactory) return nullptr;
    IDWriteFactory* pDW = nullptr;
    DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED, __uuidof(IDWriteFactory), (IUnknown**)&pDW);
    BaselineText out = {};
    IDWriteTextLayout* pLayout = nullptr;
    if (pDW && SUCCEEDED(ProfileHudResource([&]() { return pDW->CreateTextLayout(text.c_str(), (UINT32)text.length(), pFormat, 8192.0f, 2048.0f, &pLayout); }))) {
        pLayout->SetTextAlignment(DWRITE_TEXT_ALIGNMENT_LEADING);
        pLayout->SetParagraphAlignment(DWRITE_PARAGRAPH_ALIGNMENT_NEAR);
        DWRITE_LINE_METRICS lm[4]; UINT32 nLines = 0;
        float baseline = 0.0f;
        if (SUCCEEDED(pLayout->GetLineMetrics(lm, 4, &nLines)) && nLines > 0) baseline = lm[0].baseline;
        DWRITE_TEXT_METRICS tm;
        if (SUCCEEDED(pLayout->GetMetrics(&tm))) out.advance = tm.widthIncludingTrailingWhitespace;
        ID2D1PathGeometry* pGeom = nullptr;
        if (SUCCEEDED(ProfileHudResource([&]() { return pFactory->CreatePathGeometry(&pGeom); }))) {
            ID2D1GeometrySink* pSink = nullptr;
            if (SUCCEEDED(pGeom->Open(&pSink))) {
                pSink->SetFillMode(D2D1_FILL_MODE_WINDING);
                GeometryTextRenderer renderer(pFactory, pSink);
                // Pen origin (x=0) on the baseline (y=0).
                pLayout->Draw(nullptr, &renderer, 0.0f, -baseline);
                pSink->Close();
                pSink->Release();
                out.geom = pGeom;
                D2D1_RECT_F b;
                if (SUCCEEDED(pGeom->GetBounds(nullptr, &b)) && b.right >= b.left) out.ink = b;
                else out.ink = D2D1::RectF(0, 0, 0, 0);
            } else {
                pGeom->Release();
            }
        }
        pLayout->Release();
    }
    if (pDW) pDW->Release();
    pFactory->Release();
    if (!out.geom) return nullptr;
    auto ins = s_baselineCache.emplace(key, out);
    return &ins.first->second;
}

void FontCache::DrawTextPil(
    ID2D1DeviceContext* pD2D,
    const std::wstring& text,
    IDWriteTextFormat* pFormat,
    float x, float y,
    char hAnchor, char vAnchor,
    ID2D1Brush* pFillBrush,
    ID2D1Brush* pOutlineBrush,
    float outlineWidth,
    const D2D1_RECT_F* pClamp,
    float strokeAlpha
) {
    if (!pD2D || text.empty() || !pFormat || !pFillBrush) return;
    if (text.find(L'\x00B0') != std::wstring::npos) {
        DrawTextPilDegree(pD2D, text, pFormat, x, y, hAnchor, vAnchor, pFillBrush, pOutlineBrush, outlineWidth, strokeAlpha);
        return;
    }
    const BaselineText* bt = GetBaselineText(pD2D, text, pFormat);
    if (!bt) return;
    float asc = 0.0f, desc = 0.0f;
    GetPilMetrics(pFormat, &asc, &desc);
    float stroke = (outlineWidth > 0.5f && pOutlineBrush) ? outlineWidth : 0.0f;

    float ox = x;
    switch (hAnchor) {
        case 'm': ox = x - bt->advance * 0.5f; break;
        case 'r': ox = x - bt->advance; break;
        case 'I': ox = x - (bt->ink.left + bt->ink.right) * 0.5f; break;          // ink-box centre
        case 'L': ox = x - (bt->ink.left - stroke); break;                         // ink-box left
        case 'R': ox = x - std::ceil(bt->ink.right); break;                        // ink-box right (no stroke)
        default: break;
    }
    float base = y;
    switch (vAnchor) {
        case 'a': base = y + asc; break;
        case 'm': base = y + (asc - desc) * 0.5f; break;
        case 'd': base = y - desc; break;
        case 'T': base = y - (bt->ink.top - stroke); break;                        // ink-box top
        default: break;
    }
    // PIL pastes glyph bitmaps at integer pixel offsets.
    ox = std::round(ox);
    base = std::round(base);
    if (pClamp) {
        float l = ox + std::floor(bt->ink.left) - stroke, r = ox + std::ceil(bt->ink.right) + stroke;
        float t = base + std::floor(bt->ink.top) - stroke, b = base + std::ceil(bt->ink.bottom) + stroke;
        if (l < pClamp->left) ox += pClamp->left - l;
        else if (r > pClamp->right) ox -= r - pClamp->right;
        if (t < pClamp->top) base += pClamp->top - t;
        else if (b > pClamp->bottom) base -= b - pClamp->bottom;
    }

    if (!s_pRoundStroke && stroke > 0.0f) {
        ID2D1Factory* pFactory = nullptr;
        pD2D->GetFactory(&pFactory);
        if (pFactory) {
            D2D1_STROKE_STYLE_PROPERTIES sp = D2D1::StrokeStyleProperties(
                D2D1_CAP_STYLE_ROUND, D2D1_CAP_STYLE_ROUND, D2D1_CAP_STYLE_ROUND, D2D1_LINE_JOIN_ROUND);
            ProfileHudResource([&]() { return pFactory->CreateStrokeStyle(sp, nullptr, 0, &s_pRoundStroke); });
            pFactory->Release();
        }
    }
    D2D1_MATRIX_3X2_F oldXf;
    pD2D->GetTransform(&oldXf);
    pD2D->SetTransform(D2D1::Matrix3x2F::Translation(ox, base) * oldXf);
    if (stroke > 0.0f) {
        float oldOpacity = pOutlineBrush->GetOpacity();
        pOutlineBrush->SetOpacity(oldOpacity * strokeAlpha);
        pD2D->DrawGeometry(bt->geom, pOutlineBrush, stroke * 2.0f, s_pRoundStroke);
        pOutlineBrush->SetOpacity(oldOpacity);
    }
    pD2D->FillGeometry(bt->geom, pFillBrush);
    pD2D->SetTransform(oldXf);
}


// helpers.py draw_text_with_graphic_degree(): '°' is drawn as a vector ring sized
// from the digit cap height; every text chunk is drawn with anchor "la".
void FontCache::DrawTextPilDegree(
    ID2D1DeviceContext* pD2D,
    const std::wstring& text,
    IDWriteTextFormat* pFormat,
    float x, float y,
    char hAnchor, char vAnchor,
    ID2D1Brush* pFillBrush,
    ID2D1Brush* pOutlineBrush,
    float outlineWidth,
    float strokeAlpha
) {
    float asc = 0.0f, desc = 0.0f;
    GetPilMetrics(pFormat, &asc, &desc);
    const float sw = (outlineWidth > 0.5f && pOutlineBrush) ? std::round(outlineWidth) : 0.0f;

    // get_graphic_degree_metrics(): textbbox((0,0), "0", anchor="la")
    float cap_top = asc * 0.28f, cap_bottom = asc;
    if (const BaselineText* zero = GetBaselineText(pD2D, L"0", pFormat)) {
        cap_top = std::floor(asc + zero->ink.top);
        cap_bottom = std::ceil(asc + zero->ink.bottom);
    }
    const float cap_h = std::max(8.0f, cap_bottom - cap_top);
    const float diameter = std::max(3.0f, std::round(cap_h * 0.28f));
    const float thickness = std::max(1.0f, std::round(diameter * 0.22f));
    const float gap_before = std::max(1.0f, std::round(cap_h * 0.08f));
    const float gap_after = std::max(1.0f, std::round(cap_h * 0.06f));
    const float deg_adv = gap_before + diameter + gap_after;
    const float deg_top = cap_top + std::round(cap_h * 0.04f);

    struct Chunk { std::wstring txt; const BaselineText* bt; float off; };
    std::vector<Chunk> chunks;
    float cur = 0.0f, min_y = 1e9f, max_y = -1e9f;
    std::wstring buf;
    auto flush = [&]() {
        if (buf.empty()) return;
        const BaselineText* bt = GetBaselineText(pD2D, buf, pFormat);
        if (bt) {
            chunks.push_back({ buf, bt, cur });
            min_y = std::min(min_y, std::floor(asc + bt->ink.top) - sw);
            max_y = std::max(max_y, std::ceil(asc + bt->ink.bottom) + sw);
            cur += bt->advance;
        }
        buf.clear();
    };
    for (wchar_t ch : text) {
        if (ch == L'\x00B0') {
            flush();
            chunks.push_back({ L"\x00B0", nullptr, cur });
            min_y = std::min(min_y, deg_top - sw);
            max_y = std::max(max_y, deg_top + diameter + sw);
            cur += deg_adv;
        } else {
            buf.push_back(ch);
        }
    }
    flush();
    if (chunks.empty()) return;

    float shift_x = 0.0f, shift_y = 0.0f;
    if (hAnchor == 'm' || hAnchor == 'I') shift_x = -cur * 0.5f;
    else if (hAnchor == 'r') shift_x = -cur;
    if (vAnchor == 'm') shift_y = -(min_y + max_y) * 0.5f;
    else if (vAnchor == 'T') shift_y = -min_y;
    else if (vAnchor == 'd') shift_y = -max_y;
    else if (vAnchor == 's') shift_y = -asc;

    for (const Chunk& c : chunks) {
        if (!c.bt) {
            // draw_graphic_degree_symbol(): PIL ellipse outlines on an integer bbox.
            float x0 = x + shift_x + c.off + gap_before;
            float y0 = y + shift_y + deg_top;
            auto ring = [&](float a0, float b0, float a1, float b1, float w, ID2D1Brush* br) {
                a0 = std::round(a0); b0 = std::round(b0); a1 = std::round(a1); b1 = std::round(b1);
                float rx = (a1 + 1.0f - a0) * 0.5f, ry = (b1 + 1.0f - b0) * 0.5f;
                D2D1_ELLIPSE e = D2D1::Ellipse(D2D1::Point2F(a0 + rx, b0 + ry), rx - w * 0.5f, ry - w * 0.5f);
                pD2D->DrawEllipse(&e, br, w);
            };
            if (sw > 0.0f) {
                float s_th = std::max(1.0f, std::min(std::round(thickness + 2.0f * sw), std::round(diameter + 2.0f * sw)));
                float oldOp = pOutlineBrush->GetOpacity();
                pOutlineBrush->SetOpacity(oldOp * strokeAlpha);
                ring(x0 - sw, y0 - sw, x0 + diameter + sw, y0 + diameter + sw, s_th, pOutlineBrush);
                pOutlineBrush->SetOpacity(oldOp);
            }
            ring(x0, y0, x0 + diameter, y0 + diameter, std::max(1.0f, std::min(thickness, diameter)), pFillBrush);
            continue;
        }
        // anchor "la": ascender line at y -> baseline at y + asc
        DrawTextPil(pD2D, c.txt, pFormat, x + shift_x + c.off, y + shift_y + asc, 'l', 's',
                    pFillBrush, pOutlineBrush, outlineWidth, nullptr, strokeAlpha);
    }
}
