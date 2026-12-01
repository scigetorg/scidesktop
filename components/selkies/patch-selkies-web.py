#!/usr/bin/env python3
"""Keep Selkies full-bleed on displays wider than 4080 physical pixels.

In selkies 2.2.1's web client (selkies-core.js), HiDPI mode multiplies CSS
viewport dimensions by window.devicePixelRatio and then independently clamps
each axis to 4080 px (H.264/WebCodecs ceiling). On a 5K Retina or ultrawide
HiDPI display (e.g. 2560x1327 CSS @ 2x = 5120x2654), clamping width to 4080
while leaving height at 2654 shrinks the canvas CSS width to 2040px and
centers it with black pillarbox bars on both sides.

Cap the stream density proportionally to min(dpr, 4080/vw, 4080/vh) in the
shared density (Rt) and auto-DPI (Vt) helpers instead of shrinking CSS width,
so the stream stays within 4080px on both axes while preserving the exact
browser aspect ratio and filling 100% of the viewport.
"""
import pathlib
import selkies

CORE_JS = pathlib.Path(selkies.__file__).parent / "selkies_web" / "selkies-core.js"
MARKER = "__scidesktopCapDensity"

HELPER = (
    "function __scidesktopCapDensity(d){"
    "let el=document.querySelector(`.video-container`),"
    "rect=el?el.getBoundingClientRect():null,"
    "w=rect&&rect.width>0?rect.width:(document.body?document.body.offsetWidth:window.innerWidth),"
    "h=rect&&rect.height>0?rect.height:(document.body?document.body.offsetHeight:window.innerHeight);"
    "if(w>0&&h>0){"
    "let cap=Math.floor(Math.min(4080/Math.ceil(w),4080/Math.ceil(h))*1e6)/1e6;"
    "if(cap>0&&cap<d)return cap;"
    "}"
    "return d;"
    "}"
)

PATCHES = [
    (
        "Rt",
        "function Rt({useCssScaling:e,localScale:t,manual:n,displayId:r,layouts:i,shared:a,wayland:o}){"
        "let s=window.devicePixelRatio||1,c=e&&!n?s/(Number.isFinite(t)&&t>0?t:1):s;"
        "if(o||a||n||!r||r===`primary`)return c;"
        "let l=Number(i&&i.primary&&i.primary.scale);"
        "return!(l>0)||l>=c?c:Math.round(l*100)/100}",
        HELPER
        + "function Rt({useCssScaling:e,localScale:t,manual:n,displayId:r,layouts:i,shared:a,wayland:o}){"
        "let s=window.devicePixelRatio||1,c=e&&!n?s/(Number.isFinite(t)&&t>0?t:1):s;"
        "if(!n&&!a)c=__scidesktopCapDensity(c);"
        "if(o||a||n||!r||r===`primary`)return c;"
        "let l=Number(i&&i.primary&&i.primary.scale);"
        "return!(l>0)||l>=c?c:Math.round(l*100)/100}",
    ),
    (
        "Vt",
        "function Vt(){let e=window.devicePixelRatio||1;return H(Math.round(e*4)*24)}",
        "function Vt(){let e=__scidesktopCapDensity(window.devicePixelRatio||1);return H(Math.round(e*4)*24)}",
    ),
    (
        "ws_handleResize",
        "let a=4080;n*i>a&&(n=Math.floor(a/i),n=Q(n)),r*i>a&&(r=Math.floor(a/i),r=Q(r)),"
        "n<=0||r<=0?console.warn(`handleResizeUI: Calculated invalid dimensions (${n}x${r}). Skipping resize send.`):"
        "(fs(),window.streamResolutionDiverged=!1,rs(n,r),os(n,r))",
        "let a=4080;(n*i>a||r*i>a)&&(i=Math.min(i,Math.floor(Math.min(a/Math.max(n,1),a/Math.max(r,1))*1e6)/1e6),"
        "Xt=i,e&&e.setStreamDensity&&e.setStreamDensity(i)),"
        "un(`window resize`)&&Qo(`window resize`),"
        "n<=0||r<=0?console.warn(`handleResizeUI: Calculated invalid dimensions (${n}x${r}). Skipping resize send.`):"
        "(fs(),window.streamResolutionDiverged=!1,rs(n,r),os(n,r))",
    ),
    (
        "webrtc_Or",
        "re[0]*e>4080&&(re[0]=Math.floor(4080/e)),re[1]*e>4080&&(re[1]=Math.floor(4080/e)),Cr(re[0],re[1]),G(re[0],re[1])",
        "(re[0]*e>4080||re[1]*e>4080)&&(e=Math.min(e,Math.floor(Math.min(4080/Math.max(re[0],1),4080/Math.max(re[1],1))*1e6)/1e6),"
        "z=e,A&&A.setStreamDensity&&A.setStreamDensity(e)),"
        "_r(`window resize`)&&gr(),Cr(re[0],re[1]),G(re[0],re[1])",
    ),
]


def main() -> None:
    text = CORE_JS.read_text(encoding="utf-8")
    if MARKER in text:
        return
    for name, old, new in PATCHES:
        count = text.count(old)
        if count != 1:
            raise SystemExit(
                f"patch-selkies-web: anchor {name!r} matched {count} times in {CORE_JS} (expected 1)"
            )
        text = text.replace(old, new, 1)
    CORE_JS.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
