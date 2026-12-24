.pragma library

function clamp(v, lo, hi) {
    if (typeof v !== 'number' || Number.isNaN(v)) {
        return lo;
    }
    if (v < lo) {
        return lo;
    }
    if (v > hi) {
        return hi;
    }
    return v;
}

function effectiveEnd(line, nextStart) {
    if (!line) {
        return 0.5;
    }
    var start = (typeof line.start === 'number' && Number.isFinite(line.start))
        ? line.start
        : 0;
    var text = line.text !== undefined && line.text !== null ? String(line.text) : '';
    var textLen = Array.from(text).length;

    var end;
    if (line.end !== null && line.end !== undefined && Number.isFinite(Number(line.end))) {
        end = Number(line.end);
    } else if (nextStart !== null && nextStart !== undefined && Number.isFinite(Number(nextStart))) {
        end = Number(nextStart);
    } else {
        end = start + 5.0;
    }

    if (end - start > 10.0) {
        end = start + clamp(0.07 * textLen + 1.5, 2.0, 10.0);
    }
    if (end <= start) {
        end = start + 0.5;
    }
    return end;
}

function sungChars(line, pos, nextStart) {
    if (!line || line.text === undefined || line.text === null) {
        return 0;
    }
    var text = String(line.text);
    var totalLen = Array.from(text).length;
    if (totalLen === 0) {
        return 0;
    }

    var p = (typeof pos === 'number' && Number.isFinite(pos)) ? pos : 0;
    var words = Array.isArray(line.words) ? line.words : null;

    if (words && words.length > 0) {
        var sung = 0;
        for (var i = 0; i < words.length; i++) {
            var w = words[i];
            var ws, we, wt;
            if (Array.isArray(w)) {
                ws = Number(w[0]);
                we = Number(w[1]);
                wt = w[2] !== undefined && w[2] !== null ? String(w[2]) : '';
            } else if (w && typeof w === 'object') {
                ws = Number(w.start);
                we = Number(w.end);
                wt = w.text !== undefined && w.text !== null ? String(w.text) : '';
            } else {
                continue;
            }
            var wlen = Array.from(wt).length;
            if (wlen === 0) {
                continue;
            }
            if (p >= we) {
                sung += wlen;
            } else if (p > ws) {
                var wdur = we - ws;
                var wfrac = wdur > 0 ? clamp((p - ws) / wdur, 0, 1) : 1;
                sung += wlen * wfrac;
            }
        }
        return clamp(sung, 0, totalLen);
    }

    var start = (typeof line.start === 'number' && Number.isFinite(line.start))
        ? line.start
        : 0;
    var end = effectiveEnd(line, nextStart);
    var dur = end - start;
    var frac = dur > 0 ? clamp((p - start) / dur, 0, 1) : (p >= start ? 1 : 0);
    return totalLen * frac;
}

function lineProgress(line, pos, nextStart) {
    if (!line || line.text === undefined || line.text === null) {
        return 0;
    }
    var textLen = Math.max(1, Array.from(String(line.text)).length);
    return clamp(sungChars(line, pos, nextStart) / textLen, 0, 1);
}

function escapeHtml(s) {
    if (s === undefined || s === null) {
        return '';
    }
    return String(s)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&apos;');
}

function _toHexByte(n) {
    var v = Math.round(clamp(n, 0, 255));
    var h = v.toString(16);
    return h.length < 2 ? '0' + h : h;
}

function _pad2(n) {
    return n < 10 ? '0' + n : String(n);
}

function parseColor(str) {
    var fallback = { hex: '#ffffff', alpha: 1.0 };
    if (typeof str !== 'string') {
        if (str && typeof str === 'object' && typeof str.hex === 'string') {
            return {
                hex: str.hex,
                alpha: typeof str.alpha === 'number' ? clamp(str.alpha, 0, 1) : 1.0
            };
        }
        return fallback;
    }
    var s = str.trim();

    // #rgb, #rrggbb, or #rrggbbaa
    var hexMatch = s.match(/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/);
    if (hexMatch) {
        var h = hexMatch[1];
        if (h.length === 3) {
            return {
                hex: ('#' + h[0] + h[0] + h[1] + h[1] + h[2] + h[2]).toLowerCase(),
                alpha: 1.0
            };
        }
        if (h.length === 6) {
            return { hex: ('#' + h).toLowerCase(), alpha: 1.0 };
        }
        var a = parseInt(h.slice(6, 8), 16) / 255;
        return { hex: ('#' + h.slice(0, 6)).toLowerCase(), alpha: clamp(a, 0, 1) };
    }

    // rgb(r, g, b) or rgba(r, g, b, a)
    var rgbMatch = s.match(/^rgba?\(\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)(?:\s*,\s*([+-]?\d*(?:\.\d+)?))?\s*\)$/i);
    if (rgbMatch) {
        var r = Number(rgbMatch[1]);
        var g = Number(rgbMatch[2]);
        var b = Number(rgbMatch[3]);
        var alpha = rgbMatch[4] !== undefined ? Number(rgbMatch[4]) : 1.0;
        return {
            hex: '#' + _toHexByte(r) + _toHexByte(g) + _toHexByte(b),
            alpha: clamp(alpha, 0, 1)
        };
    }

    return fallback;
}

function _hexToRgb(hex) {
    var h = hex.charAt(0) === '#' ? hex.slice(1) : hex;
    return [
        parseInt(h.slice(0, 2), 16) || 0,
        parseInt(h.slice(2, 4), 16) || 0,
        parseInt(h.slice(4, 6), 16) || 0
    ];
}

function rgbaCss(hex, alpha) {
    var col = parseColor(hex);
    var rgb = _hexToRgb(col.hex);
    var a = typeof alpha === 'number' && Number.isFinite(alpha)
        ? clamp(alpha, 0, 1)
        : col.alpha;
    var aStr = String(Math.round(a * 1000) / 1000);
    return 'rgba(' + rgb[0] + ',' + rgb[1] + ',' + rgb[2] + ',' + aStr + ')';
}

function _qtColorCss(hex, alpha) {
    var a = clamp(alpha, 0, 1);
    if (a >= 0.999) {
        return hex;
    }
    var rgb = _hexToRgb(hex);
    var rounded = Math.round(a * 1000) / 1000;
    // Always include a decimal point for translucent values so Qt CSS
    // parsing treats alpha unambiguously as a 0..1 float rather than 0..255.
    var aStr = rounded <= 0 ? '0.0' : (rounded >= 1 ? '1.0' : String(rounded));
    return 'rgba(' + rgb[0] + ',' + rgb[1] + ',' + rgb[2] + ',' + aStr + ')';
}

function _span(hex, alpha, rawText) {
    return '<span style="color:' + _qtColorCss(hex, alpha) + '">' + escapeHtml(rawText) + '</span>';
}

function buildRichText(text, sungFloat, sung, unsung) {
    var chars = Array.from(text !== undefined && text !== null ? String(text) : '');
    if (chars.length === 0) {
        return '';
    }

    var sungCol = parseColor(sung);
    var unsungCol = parseColor(unsung);

    var s = clamp(typeof sungFloat === 'number' && Number.isFinite(sungFloat) ? sungFloat : 0, 0, chars.length);
    var fullCount = Math.floor(s);
    var frac = s - fullCount;

    var out = '';
    if (fullCount > 0) {
        out += _span(sungCol.hex, sungCol.alpha, chars.slice(0, fullCount).join(''));
    }

    var restStart = fullCount;
    if (frac > 0 && fullCount < chars.length) {
        var srgb = _hexToRgb(sungCol.hex);
        var urgb = _hexToRgb(unsungCol.hex);
        var mr = urgb[0] + (srgb[0] - urgb[0]) * frac;
        var mg = urgb[1] + (srgb[1] - urgb[1]) * frac;
        var mb = urgb[2] + (srgb[2] - urgb[2]) * frac;
        var ma = unsungCol.alpha + (sungCol.alpha - unsungCol.alpha) * frac;
        var mHex = '#' + _toHexByte(mr) + _toHexByte(mg) + _toHexByte(mb);
        out += _span(mHex, ma, chars[fullCount]);
        restStart = fullCount + 1;
    }

    if (restStart < chars.length) {
        out += _span(unsungCol.hex, unsungCol.alpha, chars.slice(restStart).join(''));
    }

    return out;
}

// Keep dark covers readable. Only replace the stock karaoke colors, so
// explicit panel color choices continue to apply to both surfaces.
function focusColors(accent, tint, sung, unsung) {
    var useTint = Boolean(tint);
    var rgb = useTint && typeof accent === 'string' && /^#[0-9a-f]{6}$/i.test(accent)
        ? _hexToRgb(accent)
        : null;
    var background = [20, 38, 49];
    var key = rgb
        ? [
            Math.round(115 + rgb[0] * 0.55),
            Math.round(115 + rgb[1] * 0.55),
            Math.round(115 + rgb[2] * 0.55)
        ]
        : [255, 180, 141];
    var base = rgb
        ? [
            Math.round(background[0] * 0.76 + rgb[0] * 0.10),
            Math.round(background[1] * 0.76 + rgb[1] * 0.10),
            Math.round(background[2] * 0.76 + rgb[2] * 0.10)
        ]
        : background;
    var accentHex = '#' + _toHexByte(key[0]) + _toHexByte(key[1]) + _toHexByte(key[2]);
    function stockWhite(color, alpha) {
        var parsed = parseColor(color);
        return parsed.hex === '#ffffff' && Math.abs(parsed.alpha - alpha) < 1e-6;
    }
    return {
        base: base.join(','),
        accent: useTint ? accentHex : '#f9f7f4',
        sung: useTint && stockWhite(sung, 1) ? accentHex : sung,
        unsung: useTint && stockWhite(unsung, 0.45) ? '#f9f7f4' : unsung
    };
}

function formatTime(seconds) {
    var safe = (typeof seconds === 'number' && Number.isFinite(seconds)) ? seconds : 0;
    var whole = Math.floor(Math.max(0, safe));
    return Math.floor(whole / 60) + ':' + _pad2(whole % 60);
}
