export function clamp(v, lo, hi) {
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

export function effectivePosition(state, nowMonotonic) {
    if (!state) {
        return 0;
    }
    const basePos = typeof state.position === 'number' && Number.isFinite(state.position)
        ? state.position
        : 0;
    if (state.status !== 'Playing') {
        return basePos;
    }
    const anchor = state.anchor_monotonic;
    if (typeof anchor !== 'number' || !Number.isFinite(anchor) ||
        typeof nowMonotonic !== 'number' || !Number.isFinite(nowMonotonic)) {
        return basePos;
    }
    const rate = (typeof state.rate === 'number' && Number.isFinite(state.rate))
        ? state.rate
        : 1.0;
    return basePos + (nowMonotonic - anchor) * rate;
}

export function effectiveEnd(line, nextStart) {
    if (!line) {
        return 0.5;
    }
    const start = (typeof line.start === 'number' && Number.isFinite(line.start))
        ? line.start
        : 0;
    const text = line.text !== undefined && line.text !== null ? String(line.text) : '';
    const textLen = Array.from(text).length;

    let end;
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

export function sungChars(line, pos, nextStart) {
    if (!line || line.text === undefined || line.text === null) {
        return 0;
    }
    const text = String(line.text);
    const totalLen = Array.from(text).length;
    if (totalLen === 0) {
        return 0;
    }

    const p = (typeof pos === 'number' && Number.isFinite(pos)) ? pos : 0;
    const words = Array.isArray(line.words) ? line.words : null;

    if (words && words.length > 0) {
        let sung = 0;
        for (let i = 0; i < words.length; i++) {
            const w = words[i];
            let ws, we, wt;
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
            const wlen = Array.from(wt).length;
            if (wlen === 0) {
                continue;
            }
            if (p >= we) {
                sung += wlen;
            } else if (p > ws) {
                const dur = we - ws;
                const frac = dur > 0 ? clamp((p - ws) / dur, 0, 1) : 1;
                sung += wlen * frac;
            }
        }
        return clamp(sung, 0, totalLen);
    }

    const start = (typeof line.start === 'number' && Number.isFinite(line.start))
        ? line.start
        : 0;
    const end = effectiveEnd(line, nextStart);
    const dur = end - start;
    const frac = dur > 0 ? clamp((p - start) / dur, 0, 1) : (p >= start ? 1 : 0);
    return totalLen * frac;
}

export function lineProgress(line, pos, nextStart) {
    if (!line || line.text === undefined || line.text === null) {
        return 0;
    }
    const textLen = Math.max(1, Array.from(String(line.text)).length);
    return clamp(sungChars(line, pos, nextStart) / textLen, 0, 1);
}

export function escapeMarkup(s) {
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
    const v = Math.round(clamp(n, 0, 255));
    return v.toString(16).padStart(2, '0');
}

export function parseColor(str) {
    const fallback = { hex: '#ffffff', alpha: 1.0 };
    if (typeof str !== 'string') {
        if (str && typeof str === 'object' && typeof str.hex === 'string') {
            return {
                hex: str.hex,
                alpha: typeof str.alpha === 'number' ? clamp(str.alpha, 0, 1) : 1.0,
            };
        }
        return fallback;
    }
    const s = str.trim();

    // #rrggbb or #rrggbbaa or #rgb
    const hexMatch = s.match(/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/);
    if (hexMatch) {
        const h = hexMatch[1];
        if (h.length === 3) {
            const r = h[0] + h[0];
            const g = h[1] + h[1];
            const b = h[2] + h[2];
            return { hex: ('#' + r + g + b).toLowerCase(), alpha: 1.0 };
        }
        if (h.length === 6) {
            return { hex: ('#' + h).toLowerCase(), alpha: 1.0 };
        }
        const a = parseInt(h.slice(6, 8), 16) / 255;
        return { hex: ('#' + h.slice(0, 6)).toLowerCase(), alpha: clamp(a, 0, 1) };
    }

    // rgb(r, g, b) or rgba(r, g, b, a)
    const rgbMatch = s.match(/^rgba?\(\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)(?:\s*,\s*([+-]?\d*(?:\.\d+)?))?\s*\)$/i);
    if (rgbMatch) {
        const r = Number(rgbMatch[1]);
        const g = Number(rgbMatch[2]);
        const b = Number(rgbMatch[3]);
        const a = rgbMatch[4] !== undefined ? Number(rgbMatch[4]) : 1.0;
        return {
            hex: '#' + _toHexByte(r) + _toHexByte(g) + _toHexByte(b),
            alpha: clamp(a, 0, 1),
        };
    }

    return fallback;
}

function _hexToRgb(hex) {
    const h = hex.startsWith('#') ? hex.slice(1) : hex;
    return [
        parseInt(h.slice(0, 2), 16) || 0,
        parseInt(h.slice(2, 4), 16) || 0,
        parseInt(h.slice(4, 6), 16) || 0,
    ];
}

function _toFgAlpha(alpha) {
    return clamp(Math.round(clamp(alpha, 0, 1) * 65535), 1, 65535);
}

function _span(hex, alpha, rawText) {
    return '<span foreground="' + hex + '" fgalpha="' + _toFgAlpha(alpha) + '">' + escapeMarkup(rawText) + '</span>';
}

export function buildMarkup(text, sungFloat, sung, unsung) {
    const chars = Array.from(text !== undefined && text !== null ? String(text) : '');
    if (chars.length === 0) {
        return '';
    }

    const sungCol = parseColor(sung);
    const unsungCol = parseColor(unsung);

    const s = clamp(typeof sungFloat === 'number' && Number.isFinite(sungFloat) ? sungFloat : 0, 0, chars.length);
    const fullCount = Math.floor(s);
    const frac = s - fullCount;

    let out = '';
    if (fullCount > 0) {
        out += _span(sungCol.hex, sungCol.alpha, chars.slice(0, fullCount).join(''));
    }

    let restStart = fullCount;
    if (frac > 0 && fullCount < chars.length) {
        const [sr, sg, sb] = _hexToRgb(sungCol.hex);
        const [ur, ug, ub] = _hexToRgb(unsungCol.hex);
        const mr = ur + (sr - ur) * frac;
        const mg = ug + (sg - ug) * frac;
        const mb = ub + (sb - ub) * frac;
        const ma = unsungCol.alpha + (sungCol.alpha - unsungCol.alpha) * frac;
        const mHex = '#' + _toHexByte(mr) + _toHexByte(mg) + _toHexByte(mb);
        out += _span(mHex, ma, chars[fullCount]);
        restStart = fullCount + 1;
    }

    if (restStart < chars.length) {
        out += _span(unsungCol.hex, unsungCol.alpha, chars.slice(restStart).join(''));
    }

    return out;
}

// St.Label applies the theme foreground at byte zero, overriding Pango's
// first span. Start markup after a zero-width space, outside the timed text.
export function labelMarkup(text, sung, colors) {
    return '\u200b' + buildMarkup(text, sung, colors.sung, colors.unsung);
}

// Keep dark covers readable. Only replace the stock karaoke colors, so
// explicit panel color choices continue to apply to both surfaces.
export function focusColors(accent, tint, sung, unsung) {
    const rgb = tint && /^#[0-9a-f]{6}$/i.test(accent) ? _hexToRgb(accent) : null;
    const background = [20, 38, 49];
    const key = rgb ? rgb.map(c => Math.round(115 + c * 0.55)) : [255, 180, 141];
    const base = rgb ? rgb.map((c, i) => Math.round(background[i] * 0.76 + c * 0.10)) : background;
    const accentHex = '#' + key.map(_toHexByte).join('');
    const stockWhite = (color, alpha) => {
        const parsed = parseColor(color);
        return parsed.hex === '#ffffff' && parsed.alpha === alpha;
    };
    return {
        base: base.join(','),
        accent: tint ? accentHex : '#f9f7f4',
        sung: tint && stockWhite(sung, 1) ? accentHex : sung,
        unsung: tint && stockWhite(unsung, 0.45) ? '#f9f7f4' : unsung,
    };
}

export function formatTime(seconds) {
    const safe = Number.isFinite(seconds) ? seconds : 0;
    const whole = Math.floor(Math.max(0, safe));
    return Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
}

export function computeOverlayPosition(ax, ay, aw, ah, monX, monY, monW, monH, cardW, cardH, isTopPanel) {
    const minX = monX + 10;
    const maxX = Math.max(minX, monX + monW - cardW - 10);
    const x = clamp(Math.round(ax + aw / 2 - cardW / 2), minX, maxX);

    let rawY;
    let pivotY;
    let slideY;
    if (isTopPanel) {
        rawY = Math.round(ay + ah + 8);
        pivotY = 0.0;
        slideY = -12;
    } else {
        rawY = Math.round(ay - cardH - 8);
        pivotY = 1.0;
        slideY = 12;
    }

    const minY = monY + 10;
    const maxY = Math.max(minY, monY + monH - cardH - 10);
    const y = clamp(rawY, minY, maxY);

    return {
        x,
        y,
        pivotX: 0.5,
        pivotY,
        slideY,
    };
}
