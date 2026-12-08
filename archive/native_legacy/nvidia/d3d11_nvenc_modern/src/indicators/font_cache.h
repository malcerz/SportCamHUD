#ifndef FONT_CACHE_H
#define FONT_CACHE_H

#include <d2d1_1.h>
#include <dwrite.h>
#include <dwrite_3.h>
#include <string>
#include <map>
#include <tuple>
#include <vector>
#include <unordered_map>

class FontCache {
public:
    FontCache();
    ~FontCache();

    void Init(IDWriteFactory* pDWriteFactory);
    void Clear();
    IDWriteFactory* GetFactory() const { return m_pDWriteFactory; }

    bool AddCustomFontFile(const std::wstring& fontFilePath);

    IDWriteTextFormat* GetFormat(
        const std::wstring& family,
        float size,
        DWRITE_FONT_WEIGHT weight = DWRITE_FONT_WEIGHT_NORMAL,
        DWRITE_FONT_STYLE style = DWRITE_FONT_STYLE_NORMAL
    );

    // Static helper to draw outlined text cleanly
    static void DrawTextOutlined(
        ID2D1DeviceContext* pD2D,
        const std::wstring& text,
        IDWriteTextFormat* pFormat,
        const D2D1_RECT_F& layoutRect,
        ID2D1Brush* pTextBrush,
        ID2D1Brush* pOutlineBrush,
        float outlineWidth,
        DWRITE_TEXT_ALIGNMENT align = DWRITE_TEXT_ALIGNMENT_LEADING
    );

    // Draw text positioned like PIL ImageDraw.text(anchor=...):
    //   hAnchor: 'l' pen origin, 'm' advance centre, 'r' advance end, 'I' ink centre, 'L' ink left
    //   vAnchor: 'a' ascender, 'm' (ascender+descender)/2, 's' baseline, 'd' descender, 'T' ink top
    // Ascender/descender come from the font 'hhea' table, as FreeType reports them to PIL.
    static void DrawTextPil(
        ID2D1DeviceContext* pD2D,
        const std::wstring& text,
        IDWriteTextFormat* pFormat,
        float x, float y,
        char hAnchor, char vAnchor,
        ID2D1Brush* pFillBrush,
        ID2D1Brush* pOutlineBrush,
        float outlineWidth,
        const D2D1_RECT_F* pClamp = nullptr,  // keep the stroked ink box inside (bar.py _draw_text_bounded)
        float strokeAlpha = 230.0f / 255.0f   // PIL stroke_fill alpha
    );
    static bool GetPilMetrics(IDWriteTextFormat* pFormat, float* pAscent, float* pDescent);
    static void DrawTextPilDegree(
        ID2D1DeviceContext* pD2D,
        const std::wstring& text,
        IDWriteTextFormat* pFormat,
        float x, float y,
        char hAnchor, char vAnchor,
        ID2D1Brush* pFillBrush,
        ID2D1Brush* pOutlineBrush,
        float outlineWidth,
        float strokeAlpha
    );

    static void ClearGeometryCache();

private:
    // Glyph outline geometry for (format, alignment, box, text), origin at box top-left.
    static ID2D1Geometry* GetTextGeometry(
        ID2D1DeviceContext* pD2D,
        const std::wstring& text,
        IDWriteTextFormat* pFormat,
        const D2D1_RECT_F& layoutRect,
        DWRITE_TEXT_ALIGNMENT align
    );
    struct BaselineText {
        ID2D1PathGeometry* geom;
        float advance;
        D2D1_RECT_F ink;   // relative to pen origin on the baseline
    };
    static const BaselineText* GetBaselineText(ID2D1DeviceContext* pD2D, const std::wstring& text, IDWriteTextFormat* pFormat);
    static std::unordered_map<std::wstring, BaselineText> s_baselineCache;
    static std::map<IDWriteTextFormat*, std::pair<float, float>> s_pilMetrics;
    static ID2D1StrokeStyle* s_pRoundStroke;
    static std::unordered_map<std::wstring, ID2D1PathGeometry*> s_geomCache;

    IDWriteFactory*        m_pDWriteFactory;
    IDWriteFactory3*       m_pDWriteFactory3;
    IDWriteFontCollection* m_pCustomCollection;
    std::vector<std::wstring> m_loadedFontFiles;
    std::map<std::tuple<std::wstring, int, int, int>, IDWriteTextFormat*> m_formats;
};

#endif // FONT_CACHE_H
