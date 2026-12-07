// The companion UI. Panel is 1620 x 2160 portrait; `view` is rotated to how the tablet sits.
// Black and white only: greys ghost in the fast pen waveform.
extern const char *COMPANION_QML;
const char *COMPANION_QML = R"QML(
import QtQuick

Window {
    id: win
    // Sized from the screen as in reMarkable's epaper example: FullScreen alone left the window
    // 0x0 on the device, so nothing was ever drawn.
    width: Screen.width
    height: Screen.height
    visible: true
    color: "white"
    property int rot: 0
    property string mode: "blank"
    property int nextTarget: 0
    property var area: [0, 0, 1, 1]
    property string status: "Connected to PC"
    property var last: null
    property var stroke: null      // segments of the stroke being drawn
    property int fadeMs: 1500      // how long a finished stroke stays; 0 keeps it ("fade MS")
    property var lastStroke: null  // the stroke that just ended, in case the PC snaps it
    property var held: null        // snapped shape while the pen is still down
    property bool penDown: false

    // side panels: one on either side, both, or none. Buttons 0-15 are the left panel's, 16-31 the right's.
    property string panelSide: "left"   // left | right | both | off
    property real panelFrac: 0.14       // of the view width
    // buttons across a panel: 2, or 1 on a small tablet (the Move), where the panels are half as
    // wide and their buttons and tiles scroll with a finger drag ("cols 1" from the PC)
    property int cols: 2
    readonly property bool narrow: cols === 1
    property var scrolls: ({left: 0, right: 0, mask: 0, trace: 0})   // px scrolled, narrow only
    property bool panelOpen: true       // the left panel; folded away with the tab in its top corner
    property bool panelOpenR: true      // the right panel
    property bool gesturesOn: true
    property bool penOut: true          // states the PC reports ("state pen 1 snap 0")
    property bool snapOn: true
    property var latched: ({})          // hold buttons locked down, by index
    property int pressing: -1           // button under a finger or the pen right now
    property real holdStart: 0
    property bool keepLatch: false
    property string toast: ""
    property real penSeen: 0            // last time the pen was in range (palm rejection)
    property int penBtn: -1             // what the pen tip is on in a panel (-2 / -6 = left / right tab, 99 = nothing)
    readonly property real tabS: 84
    readonly property bool panelOnL: mode === "ink" && (panelSide === "left" || panelSide === "both")
    readonly property bool panelOnR: mode === "ink" && (panelSide === "right" || panelSide === "both")
    readonly property bool panelOn: panelOnL || panelOnR
    readonly property real panelPx: panelFrac * view.width
    // "panelshow K M T" (the PC's Button setting for each kind of panel: shortcuts, mask, tracing image):
    //   hover: with every panel on a side folded, that kind's corner tab is hidden until the pen
    //          hovers along the edge a moment; a pen tap on it opens the panel. Hidden, the corner
    //          is drawing area.
    //   tap:   only fingers work the tab and the panel; the pen draws through them
    property string panelShow: "always"
    property string maskShow: "always"
    property string traceShow: "always"
    property bool peekL: false           // hover: this side's hidden tabs are showing
    property bool peekR: false
    property string hoverSide: ""        // where the pen hovers, waiting for hoverTimer
    function peeked(s) { return s === "right" ? peekR : peekL }
    // ---- the three kinds of panel: "keys" (shortcuts, one a side), "mask", "trace" (tracing images).
    // A side's kinds each have a corner tab, in this order from the corner, and open in the same
    // place. Only one kind is open at a time: opening one folds the others.
    function kinds(s) {
        var k = []
        if (s === "right" ? panelOnR : panelOnL) k.push("keys")
        if (mode === "ink" && stripAvail && stripSide === s) k.push("mask")
        if (mode === "ink" && tstripAvail && tstripSide === s) k.push("trace")
        return k
    }
    function kindOpen(k, s) { return k === "keys" ? sideOpen(s) : k === "mask" ? stripOpen : tstripOpen }
    function kindShow(k) { return k === "keys" ? panelShow : k === "mask" ? maskShow : traceShow }
    // Finger tap only (per kind): the pen draws through the panel and its button, fingers press them.
    property bool panelFingers: false
    property bool maskFingers: false
    property bool traceFingers: false
    function kindFingers(k) { return k === "keys" ? panelFingers : k === "mask" ? maskFingers : traceFingers }
    function openKind(s) {  // the kind open on this side, or ""
        var k = kinds(s)
        for (var i = 0; i < k.length; i++) if (kindOpen(k[i], s)) return k[i]
        return ""
    }
    function tabShown(k, s) { return kindShow(k) !== "hover" || openKind(s) !== "" || peeked(s) }
    function tabX(s, i) { return s === "right" ? view.width - (i + 1) * tabS : i * tabS }
    function tabAt(p) {  // the corner tab under p: {k, s}, or null
        if (p.y < 0 || p.y >= tabS) return null
        var sides = ["left", "right"]
        for (var j = 0; j < 2; j++) {
            var s = sides[j], k = kinds(s)
            var i = Math.floor((s === "right" ? view.width - p.x : p.x) / tabS)
            if (i >= 0 && i < k.length && tabShown(k[i], s)) return {k: k[i], s: s}
        }
        return null
    }
    // what of the panels is under p: {t: "tab" | "body", k, s}, or null
    function uiAt(p) {
        var t = tabAt(p)
        if (t) return {t: "tab", k: t.k, s: t.s}
        var l = openKind("left"), r = openKind("right")
        if (l !== "" && p.x < panelPx) return {t: "body", k: l, s: "left"}
        if (r !== "" && p.x >= view.width - panelPx) return {t: "body", k: r, s: "right"}
        return null
    }
    // a tab: opens its panel and folds every other kind, or folds its own
    function toggle(k, s) {
        var on = !kindOpen(k, s)
        if (on) {
            if (k !== "keys") { panelOpen = false; panelOpenR = false }
            if (k !== "mask") stripOpen = false
            if (k !== "trace") tstripOpen = false
        }
        if (k === "keys") { if (s === "right") panelOpenR = on; else panelOpen = on }
        else if (k === "mask") stripOpen = on
        else tstripOpen = on
        if (!on && kindShow(k) === "hover") setPeek(s, true)   // just folded under the pen: the tabs stay a moment
        act(k === "keys" ? "panel " + s + " " + (on ? 1 : 0) : (k === "mask" ? "maskstrip " : "tracestrip ") + (on ? 1 : 0))
    }
    function setPeek(s, on) {
        if (peeked(s) === on) return
        if (s === "right") peekR = on; else peekL = on
        act("peek " + (peekL ? 1 : 0) + " " + (peekR ? 1 : 0))
        if (!on) refreshScreen()   // the ink and paper under it come back in one clean pass
    }
    function unpeek() { hoverSide = ""; hoverTimer.stop(); setPeek("left", false); setPeek("right", false) }
    // the side under p whose panels are all folded and have a hidden tab ("left", "right" or ""):
    // hovering along that edge shows it
    function foldedEdgeAt(p) {
        var sides = ["left", "right"]
        for (var j = 0; j < 2; j++) {
            var s = sides[j], k = kinds(s), hid = false
            if (openKind(s) !== "") continue
            for (var i = 0; i < k.length; i++) if (kindShow(k[i]) === "hover") hid = true
            if (hid && (s === "right" ? p.x >= view.width - panelPx : p.x < panelPx)) return s
        }
        return ""
    }
    // hovering still for a moment brings the tabs up; contact never does, so a stroke can run
    // into the corner. They go a moment after the pen leaves that edge.
    function peekPen(p, touching, inRange) {
        var z = foldedEdgeAt(p)
        if (inRange && !touching && !penDown && z !== "" && !peeked(z)) {
            if (hoverSide !== z) { hoverSide = z; hoverTimer.restart() }
        } else if (hoverSide !== "") { hoverSide = ""; hoverTimer.stop() }
        if (!(peekL || peekR)) return
        if (inRange && (z !== "" && peeked(z) || penBtn === -2 || penBtn === -6 || stripPen)) peekHide.stop()
        else if (!peekHide.running) peekHide.restart()
    }
    readonly property bool anyHover: panelShow === "hover" || maskShow === "hover" || traceShow === "hover"
    onAnyHoverChanged: unpeek()
    Timer { id: hoverTimer; interval: 350; onTriggered: if (win.hoverSide !== "") { win.setPeek(win.hoverSide, true); win.hoverSide = "" } }
    Timer { id: peekHide; interval: 1200; onTriggered: win.unpeek() }
    // the panel with the gestures button and the light bar: the left one, else the right
    readonly property string mainSide: panelOnL ? "left" : panelOnR ? "right" : ""
    function sideOpen(s) { return s === "right" ? panelOpenR : panelOpen }
    function sideX(s) { return s === "right" ? view.width - panelPx : 0 }
    // the side whose shortcut panel (or its tab) is under p: "left", "right" or ""
    function panelAt(p) {
        var u = uiAt(p)
        return u && u.k === "keys" ? u.s : ""
    }
    readonly property real headH: 190   // buttons 32 px under the profile row, as far as the gestures button is under them
    readonly property real profY: tabS + 10   // the profile row: arrows either side of its name
    readonly property real profH: 72
    property string profileName: ""
    // "Finger gestures" at the foot of the panel opens a sheet listing them, as the PC sends
    // them ("gesturelist [[gesture, action], ...]"); a tap anywhere closes it
    property var gestureList: []
    property bool gestureSheet: false
    property bool sheetPen: false        // the pen closed the sheet: no ink until it lifts
    readonly property real gBtnY: view.height - footH + 24
    readonly property real gBtnH: 72
    function gestureBtnHit(p) {
        var s = panelAt(p)
        return s !== "" && s === mainSide && sideOpen(s) && gesturesOn && p.y >= gBtnY && p.y < gBtnY + gBtnH
    }
    onGestureSheetChanged: refreshScreen()
    // paper under the ink: plain | lined | squared | dots | cross | blueprint | isometric
    property string paper: "plain"
    property real paperStep: 45          // px between lines (the PC converts from mm)
    // tracing image under the ink: file on the tablet, its scale and offset in view pixels
    property string traceSrc: ""
    property real traceScale: 1
    property real traceX: 0
    property real traceY: 0
    property real traceOpacity: 0.5
    property bool traceAdjust: false     // fingers move / zoom the image instead of gestures
    property int lightPct: -1            // front light in percent; -1: unknown or no front light (bar hidden)
    readonly property bool lightOn: lightPct >= 100
    readonly property bool lightBar: lightPct >= 0
    property bool nativeTouch: false     // fingers go to Windows as real touch, no gestures here
    // pen mask: the PC keeps it and sends it as an image (black, alpha = how masked); it is made
    // and placed in the desktop app, and only switched and inverted here
    property string maskSrc: ""
    // the mask panel: the PC's masks, two across; a tap picks one
    property bool stripAvail: false      // there are masks: its corner tab shows, the panel opens from it
    property bool stripOpen: false
    property string stripSide: "right"
    property var maskList: []            // [{id, name, thumb}]
    property string maskActive: ""
    // the tracing image panel: the same for the PC's tracing images
    property bool tstripAvail: false
    property bool tstripOpen: false
    property string tstripSide: "right"
    property var traceList: []           // [{id, name, thumb}]
    property string traceActive: ""
    property bool stripPen: false        // the pen went down in one of them: nothing else until it lifts
    // what the open panel on each side keeps from the drawing area: nothing with "tap", the pen draws there
    function resOf(s) { var k = openKind(s); return k !== "" && !kindFingers(k) ? panelPx : 0 }
    readonly property real resL: resOf("left")
    readonly property real resR: resOf("right")
    readonly property real tileW: narrow ? panelPx - 24 : (panelPx - 36) / 2
    readonly property real stripThumbH: tileW * view.height / view.width
    readonly property real stripTileH: stripThumbH + 46
    readonly property int stripTop: narrow ? 260 : 180   // the thumbnails start under the two buttons (stacked when narrow)
    // narrow: the height the tiles scroll in
    function listH(k) { return (k === "mask" ? paperTileY - 10 : view.height - 10) - stripTop }
    // a touch in the open mask / tracing image panel on side s: its two buttons, a thumbnail, the paper
    function listPick(k, s, p) {
        var lx = p.x - sideX(s), second = narrow ? p.y >= 176 && p.y < 246 : lx >= panelPx / 2
        if (narrow ? p.y >= 96 && p.y < 246 : p.y >= 96 && p.y < 166) {
            if (narrow && p.y >= 166 && p.y < 176) return   // the gap between the two
            if (second) pickId(k, "none")
            else if (k === "mask") act("maskinvert")   // the panel stays open to show it
            else if (traceActive !== "") { tstripOpen = false; act("tracestrip 0"); act("traceadjust") }   // Move: out of the way
            return
        }
        if (k === "mask" && p.y >= paperTileY && p.y < paperTileY + paperTileH) {  // the paper: left half back, right half on
            if (narrow) second = lx >= panelPx / 2
            var c = papers.indexOf(paper), n = papers.length
            act("paper " + papers[((c < 0 ? 0 : c) + (second ? 1 : n - 1)) % n])
            return
        }
        if (p.y < stripTop) return
        var list = k === "mask" ? maskList : traceList, pitch = stripTileH + 10
        if (narrow) {
            if (p.y >= stripTop + listH(k)) return
            var j = Math.floor((p.y - stripTop + scrollOf(k)) / pitch)
            if (j >= 0 && j < list.length && (p.y - stripTop + scrollOf(k)) - j * pitch < stripTileH) pickId(k, list[j].id)
            return
        }
        var row = Math.floor((p.y - stripTop) / pitch), i = row * 2 + (second ? 1 : 0)
        if (i < list.length && (p.y - stripTop) - row * pitch < stripTileH && tileFits(k, row)) pickId(k, list[i].id)
    }
    function tileFits(k, row) {
        return stripTop + row * (stripTileH + 10) + stripTileH <= (k === "mask" ? paperTileY - 10 : view.height - 10)
    }
    function pickId(k, id) {  // picked: the panel folds away
        if (k === "mask") { stripOpen = false; act("maskpick " + id) }
        else { tstripOpen = false; act("tracepick " + id) }
        if (kindShow(k) === "hover") setPeek(k === "mask" ? stripSide : tstripSide, true)
    }
    function stripTouch(u, p) { if (u.t === "tab") toggle(u.k, u.s); else listPick(u.k, u.s, p) }
    // the paper selector at the foot of the strip, in the PC's order (core.PAPERS)
    readonly property var papers: ["plain", "lined", "squared", "dots", "cross", "blueprint", "isometric"]
    readonly property var paperNames: ({ plain: "Plain", lined: "Lined", squared: "Squared", dots: "Dots",
                                         cross: "Crosses", blueprint: "Blueprint", isometric: "Isometric" })
    readonly property real paperTileH: 110
    readonly property real paperTileY: view.height - 24 - paperTileH
    property bool maskOn: false
    property bool maskInvert: false
    property int profileCount: 1
    // E-paper update mode of the ink area (main.cpp hands over its EPScreenModeItem and the mode
    // numbers). Pen mode only flushes on pen activity, so other changes to what is under the ink
    // (paper, tracing image, mask, area) get a short switch to Content mode to reach the panel.
    property var penModeItem: null
    property int modePen: -1
    property int modeUI: -1
    property int modeAnim: -1
    property int modeContent: -1
    property bool epRefreshing: false
    function epMode() {
        if (!penModeItem) return
        // fingers moving the image: the fast animation mode, one clean pass when they lift
        var m = (penDown && (!imodeOn || kbInk || hwStroke)) || hwHover ? modePen : adj ? (modeAnim >= 0 ? modeAnim : modeUI) : epRefreshing ? modeContent
              : imodeOn ? (stickerColour && modeContent >= 0 ? modeContent : modeMono >= 0 ? modeMono : modeUI) : modePen
        if (m >= 0 && penModeItem.mode !== m) penModeItem.mode = m
    }
    function refreshScreen() { epDebounce.restart() }
    onPaperChanged: refreshScreen()
    onPaperStepChanged: refreshScreen()
    onTraceSrcChanged: refreshScreen()
    onTraceOpacityChanged: refreshScreen()
    onTraceScaleChanged: refreshScreen()
    onTraceXChanged: refreshScreen()
    onTraceYChanged: refreshScreen()
    onTraceAdjustChanged: refreshScreen()
    property bool imgMoved: false
    onAdjChanged: { if (!adj && imgMoved) { imgMoved = false; fullRefresh() } else epMode() }
    onMaskOnChanged: refreshScreen()
    onMaskInvertChanged: refreshScreen()
    onMaskActiveChanged: refreshScreen()
    onStripAvailChanged: refreshScreen()
    onMaskSrcChanged: refreshScreen()
    onMaskListChanged: refreshScreen()
    onResLChanged: refreshScreen()
    onResRChanged: refreshScreen()
    onStripOpenChanged: refreshScreen()
    onTstripOpenChanged: refreshScreen()
    onTstripAvailChanged: refreshScreen()
    onTraceListChanged: refreshScreen()
    onTraceActiveChanged: refreshScreen()
    onAreaChanged: refreshScreen()
    onModeChanged: refreshScreen()
    onPenDownChanged: epMode()
    readonly property real footH: lightBar ? 240 : 120
    // the light bar at the foot of the panel: tap or drag along it, left end = off
    readonly property real lightY: view.height - 92
    readonly property real lightH: 66
    function lightHit(p) {
        var s = panelAt(p)
        return lightBar && s !== "" && s === mainSide && sideOpen(s) && p.y >= lightY - 40 && p.y < lightY + lightH + 20
    }
    function lightAt(p) {
        var f = (p.x - sideX(mainSide) - 16) / Math.max(1, panelPx - 32)
        var pct = Math.max(0, Math.min(10, Math.round(f * 10))) * 10
        if (pct === lightPct) return
        lightPct = pct
        console.warn("LIGHT:" + pct)   // main.cpp sets the light itself and tells the PC
    }
    readonly property int rows: 8
    readonly property real cellW: panelPx / cols
    readonly property real btnAreaH: view.height - headH - footH
    // narrow: the panel without the gestures button and light bar runs its buttons to the bottom
    function footOf(s) { return narrow && s !== mainSide ? 8 : footH }
    function areaOf(s) { return view.height - headH - footOf(s) }
    // narrow: whole rows of about 120 px show, the rest scroll
    readonly property int rowsShown: narrow ? Math.max(1, Math.floor(btnAreaH / 120)) : rows
    readonly property real cellH: btnAreaH / rowsShown
    // ---- narrow panels scroll: by panel ("left" / "right" shortcuts, "mask", "trace")
    function scrollOf(key) { return narrow ? (scrolls[key] || 0) : 0 }
    function scrollMax(key) {
        if (key === "mask" || key === "trace") {
            var n = (key === "mask" ? maskList : traceList).length
            return Math.max(0, n * (stripTileH + 10) - listH(key))
        }
        var first = key === "right" ? 16 : 0
        var nb = Math.max(0, Math.min(16, buttons.length - first))
        return Math.max(0, nb * cellH - areaOf(key))
    }
    function setScroll(key, v) {
        var o = {}
        for (var k in scrolls) o[k] = scrolls[k]
        o[key] = Math.max(0, Math.min(scrollMax(key), v))
        if (o[key] === scrolls[key]) return
        scrolls = o
    }
    onScrollsChanged: refreshScreen()
    onButtonsChanged: { setScroll("left", scrollOf("left")); setScroll("right", scrollOf("right")) }
    // the scrolling part of the panel under p: its key, or "" (narrow only)
    function scrollKeyAt(p) {
        if (!narrow) return ""
        var u = uiAt(p)
        if (!u || u.t !== "body") return ""
        if (u.k === "keys") return sideOpen(u.s) && p.y >= headH && p.y < view.height - footOf(u.s) ? u.s : ""
        return p.y >= stripTop && p.y < stripTop + listH(u.k) ? u.k : ""
    }

    // The PC sends its own layout ("buttons [json]"); this is the same as its default.
    // kind: tap (keys), hold (keys held / locked), pen, snap, local (clear ink), none
    property var buttons: [
        {t: "Undo", s: "Ctrl Z", kind: "tap"},         {t: "Redo", s: "Ctrl Shift Z", kind: "tap"},
        {t: "Size -", s: "[", kind: "tap"},            {t: "Size +", s: "]", kind: "tap"},
        {t: "Brush", s: "B", kind: "tap"},             {t: "Eraser", s: "E", kind: "tap"},
        {t: "Hand", s: "holds Space", kind: "hold"},   {t: "Pick", s: "holds Alt", kind: "hold"},
        {t: "Ctrl", s: "holds Ctrl", kind: "hold"},    {t: "Shift", s: "holds Shift", kind: "hold"},
        {t: "Zoom -", s: "Ctrl -", kind: "tap"},       {t: "Zoom +", s: "Ctrl =", kind: "tap"},
        {t: "Fit", s: "Ctrl 0", kind: "tap"},          {t: "Shapes", s: "", kind: "snap"},
        {t: "Pen", s: "", kind: "pen"},                {t: "Save", s: "Ctrl S", kind: "tap"}
    ]

    // To the PC: one line on stderr, picked out by the C++ message handler.
    function act(s) { console.warn("ACT:" + s) }
    function say(s, ms) { toast = s; toastTimer.interval = ms || 1600; toastTimer.restart() }
    // An open shortcut panel shows the message in its profile row; in every other state (panels
    // folded or off, Hybrid) it is a pill at the bottom edge. `resting` keeps one there while the
    // PC is silent on Wi-Fi (main.cpp, "asleep").
    property bool resting: false
    property bool linkLost: false   // Wi-Fi: no word from the PC for 45 s (main.cpp, "linklost")
    property string linkWait: ""    // Follow the cable: the PC went silent and is waited for (main.cpp, "linkwait TEXT")
    readonly property bool toastInPanel: mode === "ink" && !imodeOn && ((panelOnL && panelOpen) || (panelOnR && panelOpenR))
    readonly property string pillText: toast !== "" && !toastInPanel ? toast : resting ? "Waiting for the PC"
                                       : linkWait !== "" ? linkWait : linkLost ? "Wi-Fi connection lost" : ""
    // Tablet mode: the pen-fast e-paper mode shows a change only where the pen moves, so the pill
    // needs the short Content pass. Hybrid runs in Mono, which shows it by itself.
    onPillTextChanged: if (!imodeOn) refreshScreen()

    function command(line) {
        if (line.indexOf("kbtop ") === 0) {  // the hybrid top row's F-keys replaced by shortcuts: 12 titles, "" = the F-key
            try { kbTopCustom = JSON.parse(line.substring(6)) } catch (e) { console.warn("LOG:bad kbtop line: " + e) }
            return
        }
        if (line.indexOf("buttons ") === 0) {
            try { buttons = JSON.parse(line.substring(8)); latched = ({}) }
            catch (e) { console.warn("LOG:bad buttons line: " + e) }
            return
        }
        var a = line.split(" ")
        var c = a.shift()
        if (c === "rot") rot = parseInt(a[0]) % 4
        else if (c === "mode") { mode = a[0]; endStroke(); if (mode !== "ink") { clearInk(); gestureSheet = false } }
        else if (c === "next") nextTarget = parseInt(a[0])
        else if (c === "status") status = a.join(" ")
        else if (c === "area") area = a.map(parseFloat)
        else if (c === "fade") fadeMs = Math.max(0, parseInt(a[0]))
        else if (c === "clear") clearInk()
        else if (c === "snap") snap(a)
        else if (c === "panel") { panelSide = a[0]; if (a.length > 1) panelFrac = parseFloat(a[1]) }
        else if (c === "cols") { cols = parseInt(a[0]) === 1 ? 1 : 2 }
        else if (c === "panelshow") {   // "tap" was 0.15.0's finger-only value of this setting
            panelShow = a[0] === "hover" ? "hover" : "always"; maskShow = a[1] === "hover" ? "hover" : "always"
            traceShow = a[2] === "hover" ? "hover" : "always"; unpeek()
        }
        else if (c === "fingersonly") { panelFingers = a[0] === "1"; maskFingers = a[1] === "1"; traceFingers = a[2] === "1" }
        else if (c === "panelopen") { panelOpen = a[0] === "1"; if (a.length > 1) panelOpenR = a[1] === "1" }
        else if (c === "paper") { paper = a[0]; if (a.length > 1) paperStep = Math.max(12, parseFloat(a[1])) }
        else if (c === "trace") {  // trace <opacity> <scale> <x> <y> <file or empty>
            traceOpacity = parseFloat(a[0]); traceScale = parseFloat(a[1])
            traceX = parseFloat(a[2]); traceY = parseFloat(a[3])
            var src = a.slice(4).join(" ")
            traceSrc = src ? "file://" + src : ""
        }
        else if (c === "traceadjust") traceAdjust = a[0] === "1"
        else if (c === "stickers") stickers = JSON.parse(a.join(" "))
        else if (c === "stickerscale") { stickerScale = JSON.parse(a.join(" ")); refreshScreen() }
        else if (c === "mask") {  // mask <on> <inverted>
            maskOn = a[0] === "1"; maskInvert = a[1] === "1"
        }
        else if (c === "maskimg") { maskSrc = ""; if (a.length && a[0]) maskSrc = "file://" + a.join(" ") }
        else if (c === "maskstrip") {  // maskstrip <there> <side> <width frac> <open>
            stripAvail = a[0] === "1"; stripSide = a[1] || "right"; stripOpen = a[3] === "1"
        }
        else if (c === "tracestrip") {  // tracestrip <there> <side> <open>
            tstripAvail = a[0] === "1"; tstripSide = a[1] || "right"; tstripOpen = a[2] === "1"
        }
        else if (c === "traces") { var tl = JSON.parse(a.join(" ")); traceActive = tl.active; traceList = tl.list }
        else if (c === "masks") { var m = JSON.parse(a.join(" ")); maskActive = m.active; maskList = m.list }
        else if (c === "profile") { profileCount = parseInt(a[1]); profileName = a.slice(2).join(" ") }
        else if (c === "gestures") {
            gesturesOn = a[0] === "1"
            if (a.length > 1) swipeStep = parseFloat(a[1])
            if (a.length > 2) palmSize = parseFloat(a[2])
            if (a.length > 3) nativeTouch = a[3] === "1"
        }
        else if (c === "toast") say(a.join(" "))
        else if (c === "asleep") resting = a[0] === "1"
        else if (c === "linklost") linkLost = a[0] === "1"
        else if (c === "linkwait") linkWait = a.join(" ")
        else if (c === "say") say(a.join(" "), 3000)   // the link: cable or Wi-Fi, connected or gone (Ted)
        else if (c === "gesturelist") { try { gestureList = JSON.parse(a.join(" ")) } catch (e) { gestureList = [] } }
        else if (c === "state") {
            for (var i = 0; i + 1 < a.length; i += 2) {
                if (a[i] === "pen") penOut = a[i + 1] === "1"
                else if (a[i] === "snap") snapOn = a[i + 1] === "1"
            }
        } else if (c === "light") lightPct = parseInt(a[0])
        else if (c === "unlatch") latched = ({})
        else if (c === "swipecands") { swipeCands = a.filter(function (w) { return w !== "" }).slice(0, 4); if (swipeCands.length) swipeCandTimer.restart() }
        else if (c === "imode") {
            var im = a[0] === "hybrid" ? "hybrid" : "tablet", ki = a[4] === "1"
            if (im !== imode || (kbInk && !ki)) { endStroke(); clearInk() }   // strokes belong to the screen they were drawn on
            imode = im; kbTurn = a[1] === "1"; kbHi = a[2] === "1"; kbSwipe = a[3] !== "0"; kbInk = ki
            var hw = a[5] === "1", hp = a[6] === "1"
            if (im !== "hybrid" || (!hw && !hp)) hwReset()
            kbWrite = hw; hwPad = hp; hwFeature = a[7] === "1"
        }
        else if (c === "hwclear") hwClear(parseInt(a[0]))
    }

    // ------------------------------------------------ input modes: the mode tab (bottom right)
    // switches between tablet (the pen tablet) and hybrid: a row of the left panel's buttons, a
    // keyboard and a touchpad for the fingers, while the pen stays a pen all over the screen (the
    // tablet draws no ink there). Keys fire when the finger lifts, so resting fingers type nothing;
    // Shift / Ctrl / Alt / Win go down at once (hold one and tap a key), and a quick tap on its own
    // locks it for the next key. Keys never flash: the PC's screen is the feedback, and the e-paper
    // runs in Mono mode for this screen.
    property string imode: "tablet"
    property int modeMono: -1
    readonly property bool imodeOn: mode === "ink" && imode === "hybrid"
    // The rotate button (bottom row, left of the pen-strokes toggle) turns the keyboard / touchpad screens a quarter turn
    // against the tablet's own orientation, so they can be used upright while drawing is landscape
    // (or the other way round). imFrame is that turned frame; with no turn it is the view itself.
    property bool kbTurn: false
    readonly property bool kbTurned: imodeOn && kbTurn
    readonly property real fw: kbTurned ? view.height : view.width
    readonly property real fh: kbTurned ? view.width : view.height
    function toFrame(p) { return kbTurned ? imFrame.mapFromItem(view, p.x, p.y) : p }
    onKbTurnedChanged: refreshScreen()
    readonly property real kbRowY: 100
    readonly property real kbRowH: 120
    readonly property real kbM: 20
    readonly property real kbPadBtnH: 130   // the pad's button strip: 14 mm on the Paper Pro
    onImodeChanged: { kbReset(); refreshScreen() }
    // the mode tab sits under whatever is on the right side (Ted, 2026-12-07): an open right panel or
    // strip, or a panel tab in that corner, hides it and takes the touches there
    function modeTabShown() { return mode === "ink" && (imodeOn || uiAt(Qt.point(fw - tabS / 2, fh - tabS / 2)) === null) }
    function modeTabHit(p) {
        return modeTabShown() && p.x >= fw - tabS && p.x < fw && p.y >= fh - tabS && p.y < fh
    }
    function modeTouch(p) {  // the pen's tap at p on the mode tab switches mode: true if it took it
        if (!modeTabHit(p)) return false
        modeSwitch()
        return true
    }
    function modeSwitch() {
        imode = imode === "hybrid" ? "tablet" : "hybrid"
        act("imode " + imode)
        say(imode === "hybrid" ? "Hybrid" : "Tablet")
    }
    // A finger switches only with a deliberate tap (Ted, 2026-12-06: the arm rests on that corner and
    // kept switching modes): a fingertip, not a palm; nothing else touching; the pen away; lifted on
    // the tab within modeTapMs. Every touch-down goes through modeDown and every lift through modeUp.
    readonly property int modeTapMs: 600
    property var modeTap: null         // {id, t}: the finger that may be tapping the tab
    property var modeElse: ({})        // pointId -> time: contacts down anywhere else
    function modeElseCount() {
        var n = 0, now = Date.now(), m = modeElse
        for (var k in m) { if (now - m[k] < 60000) n++; else delete m[k] }   // (a lift that never came)
        return n
    }
    // The rotate button asks for the same lone, short fingertip tap: turning the screen under a resting
    // arm would be worse than a wrong mode. rotTap = {id, t} while such a tap is on it.
    property var rotTap: null
    function rotDown(id) {             // from kbPress, after modeDown noted this contact in modeElse
        var others = 0, now = Date.now(), m = modeElse
        for (var k in m) if (String(k) !== String(id) && now - m[k] < 60000) others++
        rotTap = others === 0 && now - penSeen > 700 ? {id: id, t: now} : null
    }
    function rotUp(id) {               // true: that was a clean tap, turn the screen
        var t = rotTap
        if (!t || t.id !== id) return false
        rotTap = null
        return Date.now() - t.t <= modeTapMs
    }
    function modeDown(id, p, size) {   // true if this touch is on the mode tab (whether or not it will count)
        if (rotTap && rotTap.id !== id) rotTap = null   // a second contact: no lone tap on rotate either
        if (!modeTabHit(p)) {
            var m = modeElse; m[id] = Date.now(); modeElse = m
            modeTap = null             // a second contact: that was no lone tap
            return false
        }
        var palm = palmSize > 0 && size > palmSize
        var clean = !palm && modeElseCount() === 0 && modeTap === null && Date.now() - penSeen > 700
        modeTap = clean ? {id: id, t: Date.now()} : null
        if (!clean) { var e = modeElse; e[id] = Date.now(); modeElse = e }   // an arm on the tab blocks it like any other contact
        return true
    }
    function modeUp(id, p) {
        var m = modeElse
        if (m[id] !== undefined) { delete m[id]; modeElse = m }
        var t = modeTap
        if (!t || t.id !== id) return
        modeTap = null
        if (Date.now() - t.t <= modeTapMs && modeTabHit(p)) modeSwitch()
    }
    function modeCancel() { modeTap = null; modeElse = ({}); rotTap = null }

    // the bottom corners in hybrid (Ted): media keys bottom left; the key-highlight toggle left of the mode tab
    readonly property var kbBar: ["volumeup", "volumedown", "volumemute", "playpause"]
    property bool kbHi: false              // pressed keys turn black while held
    property var stickers: ({})            // side -> the sticker's file on the tablet (PNG, colour + transparency)
    // Hybrid with a sticker on show runs in Content mode instead of Mono (Ted 2026-12-07: colours
    // still washed out with Content-mode areas per sticker inside the Mono screen; a nested
    // EPScreenModeItem evidently does not override the screen's own mode).
    readonly property bool stickerColour: imodeOn && ((!!stickers.left && kb.sl !== null) || (!!stickers.right && kb.sr !== null))
    onStickerColourChanged: epMode()
    // side -> size against its space (1 = fits it). Above 1 it grows about the space's centre over the
    // keys and pad (Ted): drawn on top, but touches still go to the keys and pad under it
    property var stickerScale: ({})
    // Content-mode areas from main.cpp, one per sticker (empty off the tablet or if the class is missing)
    property var stickerModeItems: []
    onStickersChanged: refreshScreen()     // one Content-mode pass, so colour reaches the panel
    property bool kbSwipe: true            // swipe typing on (the toggle left of the highlight one)
    property bool kbInk: false             // Hybrid shows the pen's strokes (the toggle left of that one; Ted)
    // Handwriting (Ted, 2026-12-06): the pen on the touchpad writes text (hwPad), or anywhere with the
    // Write toggle (kbWrite, left of the rotate button). The PC routes the same strokes to its
    // recognizer and sends "hwclear N" once the oldest N strokes are typed. A stroke that begins in
    // the writing area stays handwriting until the pen lifts, as on the PC.
    property bool kbWrite: false
    property bool hwFeature: false    // handwriting switched on in the app (experimental): only then the write button shows
    property bool hwPad: false
    property var hwStroke: null
    property var hwLast: null
    property var hwStrokes: []
    function hwWhere(pv) { return imodeOn && (kbWrite || (hwPad && inPad(toFrame(pv)))) }
    // A stroke that began outside the writing area (a PC pen stroke on the keys) stays the PC's
    // until the pen lifts, even when it crosses into the touchpad (hwPass; the PC does the same).
    property bool hwPass: false
    // The pen hovering over the writing area: switch to the pen waveform before it lands, so the
    // first segments don't wait for a Mono -> Pen mode change (that showed as lag on the pad).
    property bool hwHover: false
    onHwHoverChanged: epMode()
    function hwPen(pv, pressure, touching, eraser, inRange) {  // true: the pen is writing (the tablet draws it, the PC types it)
        if (!hwStroke) {
            if (hwPass) {
                if (!touching) hwPass = false
                else return false
            }
            if (!inRange || !hwWhere(pv)) {
                hwHover = false
                if (touching && inRange) hwPass = true
                return false
            }
            if (!touching || eraser) { hwHover = true; return true }   // hovering over the writing area
            hwStroke = fader.createObject(hwLayer, {}); hwLast = pv; penDown = true
            return true
        }
        if (!touching) {
            var s = hwStrokes; s.push(hwStroke); hwStrokes = s
            hwStroke = null; hwLast = null; penDown = false
            hwHover = inRange && hwWhere(pv)
            return true
        }
        var dx = pv.x - hwLast.x, dy = pv.y - hwLast.y, len = Math.sqrt(dx * dx + dy * dy)
        if (len < 2) return true
        seg.createObject(hwStroke, {x: hwLast.x, y: hwLast.y, len: len, w: 3 + 4 * pressure,
                                    rotation: Math.atan2(dy, dx) * 180 / Math.PI})
        hwLast = pv
        return true
    }
    function hwClear(n) {  // the PC typed the oldest n strokes: they go
        var s = hwStrokes
        for (var i = 0; i < n && s.length; i++) s.shift().destroy()
        hwStrokes = s
    }
    function hwReset() {
        for (var i = 0; i < hwStrokes.length; i++) hwStrokes[i].destroy()
        if (hwStroke) hwStroke.destroy()
        hwStrokes = []; hwStroke = null; hwLast = null; hwPass = false; hwHover = false
    }
    property var kbDown: ({})              // key index or "t" + top-row index -> fingers on it (for kbHi)
    function kbBarAt(p) {  // the bottom-corner button under p: a media key name, "hilite", or ""
        if (!imodeOn) return ""
        var my = kbMediaY()   // the media keys: a column on the left edge (Ted), top to bottom
        if (p.x >= 0 && p.x < tabS && p.y >= my && p.y < my + tabS * kbBar.length) return kbBar[Math.floor((p.y - my) / tabS)]
        if (p.y < fh - tabS || p.y >= fh) return ""
        if (p.x >= fw - 2 * tabS && p.x < fw - tabS) return "hilite"
        if (p.x >= fw - 3 * tabS && p.x < fw - 2 * tabS) return "swipe"
        if (p.x >= fw - 4 * tabS && p.x < fw - 3 * tabS) return "ink"
        if (hwFeature && p.x >= fw - 5 * tabS && p.x < fw - 4 * tabS) return "write"
        return ""
    }
    // the front light bar (Ted, 2026-12-07): the right edge, mirroring the media column; landscape above
    // the bottom buttons, upright beside the pad. Fingers only: no pen, no palm (kbPress).
    function kbLightRect() {
        if (!imodeOn || !kb.pad) return null
        // landscape (Ted's drawing, 2026-12-07): the whole strip under the keyboard, down to the bottom buttons
        if (fw > fh) return {x: fw - tabS, y: kb.pad.y, w: tabS, h: fh - tabS - kbM - kb.pad.y}
        var b = kb.rowY - kbM, h = tabS * kbBar.length
        return {x: fw - tabS, y: b - h, w: tabS, h: h}
    }
    function kbLightHit(p) {
        var r = kbLightRect()
        return lightBar && r !== null && p.x >= r.x && p.x < r.x + r.w && p.y >= r.y && p.y < r.y + r.h
    }
    // Hidden until a finger swipes up or down there (Ted, 2026-12-07): then a sectioned arc gauge
    // hugging the right edge shows the level, and goes again a moment after the finger lifts.
    // The swipe moves the level from where it was: a full swipe over the gauge's height = 0 to 100%.
    property bool lightShown: false
    property real lightBulge: 48     // the gauge's curve: how far its middle reaches in from the edge
    property real lightThick: 24     // the gauge's band width (Ted 2026-12-07: the slimmer crescent, D)
    property real lightSpan: 400     // the gauge's height (landscape)
    Timer { id: lightHide; interval: 1200; onTriggered: win.lightShown = false }
    function kbLightSwipe(g, p) {
        var r = kbLightRect()
        if (!r) return
        if (!g.moved) {
            if (Math.abs(p.y - g.y0) < 24) return   // a tap or a rest: nothing
            g.moved = true; g.y0 = p.y; g.lv0 = Math.max(0, lightPct)
        }
        lightHide.stop(); lightShown = true
        var pct = Math.max(0, Math.min(10, Math.round((g.lv0 + (g.y0 - p.y) / r.h * 100) / 10))) * 10
        if (pct === lightPct) return
        lightPct = pct
        console.warn("LIGHT:" + pct)   // main.cpp sets the light itself and tells the PC
    }
    function kbMediaY() {  // top of the media column: landscape down to the bottom edge, upright down to the pad's foot
        return (fw > fh ? fh : kb.rowY - kbM) - tabS * kbBar.length
    }
    function kbDownAdd(key, d) {
        var m = Object.assign({}, kbDown), n = (m[key] || 0) + d   // a new object, so the bindings see the change
        if (n > 0) m[key] = n; else delete m[key]
        kbDown = m
    }

    // the top row (Ted): Esc, F1-F12, Print Screen, Insert, Delete. The rotate button was its last
    // key until 2026-12-06: it is a setting of the screen, so it sits with the bottom row's toggles now.
    readonly property var kbTop: ["esc", "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
                                  "printscreen", "insert", "delete"]
    readonly property var kbTopLabel: ({esc: "Esc", printscreen: "PrtSc", insert: "Ins", "delete": "Del"})
    // swipe typing: after a swiped word the top row shows the suggestions (the typed one first, black);
    // a tap on another replaces the word. Any key, or 5 s, brings the F-keys back.
    property var swipeCands: []
    property var kbTopCustom: []
    function kbTopText(n) {  // the label of a top-row key: a custom title for F1-F12, else the key's own
        var m = /^f(\d+)$/.exec(n), c = m ? kbTopCustom[parseInt(m[1]) - 1] : ""
        if (c) return c
        return kbTopLabel[n] !== undefined ? kbTopLabel[n] : n.toUpperCase()
    }
    function kbRow() { return swipeCands.length ? swipeCands : kbTop }
    // The largest size, from base down to min, at which a label fits a box of w x h in up to three
    // lines without breaking a word (measured with the real font). At min a long word may break.
    TextMetrics { id: fitTm }
    function fitSize(t, w, h, base, min, bold) {
        var words = String(t === undefined || t === null ? "" : t).split(/\s+/), ww = [], j
        fitTm.font.bold = !!bold; fitTm.font.pixelSize = 100
        for (j = 0; j < words.length; j++) { fitTm.text = words[j]; ww.push(fitTm.advanceWidth / 100) }
        fitTm.text = "n n"; var sp = fitTm.advanceWidth / 100
        fitTm.text = "nn"; sp -= fitTm.advanceWidth / 100
        var lh = fitTm.height / 100
        w *= 0.97
        for (var s = base; s > min; s--) {
            var lines = 1, cur = 0, ok = true
            for (j = 0; j < ww.length && ok; j++) {
                var x = ww[j] * s
                if (x > w) ok = false
                else if (cur > 0 && cur + sp * s + x <= w) cur += sp * s + x
                else { if (cur > 0) lines++; cur = x }
            }
            if (ok && lines <= 3 && lines * lh * s <= h) return s
        }
        return min
    }
    function swipeDone() { if (swipeCands.length) swipeCands = [] }
    Timer { id: swipeCandTimer; interval: 5000; onTriggered: win.swipeDone() }
    function kbUnits(p) {  // view pixels -> key units: x in key widths from the keys' left edge, y in rows from the top
        return [((p.x - kb.kx) / kb.u).toFixed(2), ((p.y - kb.ky) / kb.rh).toFixed(2)].join(",")
    }
    readonly property var kbRows: [
        [["`", "`", 1, "~"], ["1", "1", 1, "!"], ["2", "2", 1, "@"], ["3", "3", 1, "#"], ["4", "4", 1, "$"], ["5", "5", 1, "%"],
         ["6", "6", 1, "^"], ["7", "7", 1, "&"], ["8", "8", 1, "*"], ["9", "9", 1, "("], ["0", "0", 1, ")"], ["-", "-", 1, "_"],
         ["=", "=", 1, "+"], ["Bksp", "backspace", 2]],
        [["Tab", "tab", 1.5], ["Q", "q"], ["W", "w"], ["E", "e"], ["R", "r"], ["T", "t"], ["Y", "y"], ["U", "u"], ["I", "i"],
         ["O", "o"], ["P", "p"], ["[", "[", 1, "{"], ["]", "]", 1, "}"], ["\\", "\\", 1.5, "|"]],
        [["Caps", "capslock", 1.75], ["A", "a"], ["S", "s"], ["D", "d"], ["F", "f"], ["G", "g"], ["H", "h"], ["J", "j"],
         ["K", "k"], ["L", "l"], [";", ";", 1, ":"], ["'", "'", 1, "\""], ["Enter", "enter", 2.25]],
        [["Shift", "shift", 2.25], ["Z", "z"], ["X", "x"], ["C", "c"], ["V", "v"], ["B", "b"], ["N", "n"], ["M", "m"],
         [",", ",", 1, "<"], [".", ".", 1, ">"], ["/", "/", 1, "?"], ["Shift", "shift", 2.75]],
        [["Ctrl", "ctrl", 1.5], ["Win", "win", 1.25], ["Alt", "alt", 1.25], ["", "space", 5.5], ["Alt", "alt", 1.25],
         ["Ctrl", "ctrl", 1.25], ["←", "left"], ["↑", "up", 1, "", "top"], ["→", "right"]]
    ]
    readonly property var kbMods: ["shift", "ctrl", "alt", "win"]
    readonly property var kbRepeat: ["backspace", "space", "left", "right", "up", "down"]
    // Keys and the pad in view pixels: landscape = keys across the width, pad under them (laptop);
    // portrait = pad in the middle, keys at the bottom. Touchpad mode: the pad is all of it.
    property var kb: kbLayout(fw, fh, imode)
    function kbLayout(W, H, im) {
        var M = kbM, top = kbRowY + kbRowH + M, keys = [], pad
        if (im !== "hybrid") return {keys: [], pad: null, pbl: null, pbr: null, rowY: kbRowY, kx: 0, ky: 0, u: 1, rh: 1, sl: null, sr: null}
        var kw = W - 2 * M, u = kw / 15, land = W > H
        var rh = land ? u : Math.round(u * 1.1)
        // landscape: the top row at the top edge and the keys right under it (Ted: no gap);
        // upright: the mode tab keeps the bottom-right corner
        var ky = land ? M + kbRowH : H - tabS - 8 - 5 * rh
        for (var r = 0; r < kbRows.length; r++) {
            var x = M
            for (var c = 0; c < kbRows[r].length; c++) {
                var d = kbRows[r][c], w = (d[2] || 1) * u
                if (d[1] === "up") {  // the arrow column: up over down, half height each
                    keys.push({x: x, y: ky + r * rh, w: w, h: rh / 2, t: "↑", n: "up", up: ""})
                    keys.push({x: x, y: ky + r * rh + rh / 2, w: w, h: rh / 2, t: "↓", n: "down", up: ""})
                } else keys.push({x: x, y: ky + r * rh, w: w, h: rh, t: d[0], n: d[1], up: d[3] || ""})
                x += w
            }
        }
        var rowY = M
        if (land) { var py = ky + 5 * rh + M, pw = Math.min(W * 0.5, 1100); pad = {x: (W - pw) / 2, y: py, w: pw, h: H - M - py} }
        else {  // upright (Ted): the top row sits on the keys, the pad takes everything above
            rowY = ky - kbRowH
            pad = {x: tabS, y: M, w: W - 2 * tabS, h: rowY - 2 * M}   // the media column keeps the left edge, the light bar the right
        }
        // the left and right mouse buttons (Ted): a strip under the pad, held while a finger rests on it
        pad.h -= kbPadBtnH
        var pbl = {x: pad.x, y: pad.y + pad.h, w: pad.w / 2, h: kbPadBtnH}
        var pbr = {x: pad.x + pad.w / 2, y: pad.y + pad.h, w: pad.w / 2, h: kbPadBtnH}
        // stickers (Ted): pictures either side of the pad, landscape only; the media column keeps
        // the left edge and the bottom-right buttons stay clear
        var sl = null, sr = null
        if (land) {
            sl = {x: tabS + M, y: pad.y, w: pad.x - M - (tabS + M), h: pad.h + kbPadBtnH}
            sr = {x: pad.x + pad.w + M, y: pad.y, w: W - tabS - M - (pad.x + pad.w + M), h: H - tabS - M - pad.y}
        }
        return {keys: keys, pad: pad, pbl: pbl, pbr: pbr, rowY: rowY, kx: M, ky: ky, u: u, rh: rh, sl: sl, sr: sr}
    }
    function kbKeyAt(p) {
        var k = kb.keys
        for (var i = 0; i < k.length; i++)
            if (p.x >= k[i].x && p.x < k[i].x + k[i].w && p.y >= k[i].y && p.y < k[i].y + k[i].h) return i
        return -1
    }
    function kbRowAt(p) {  // index into kbRow() of the top-row key under p, or -1
        if (p.y < kb.rowY || p.y >= kb.rowY + kbRowH) return -1
        var row = kbRow(), cw = (fw - 2 * kbM) / Math.max(1, row.length)
        var i = Math.floor((p.x - kbM) / cw)
        return i >= 0 && i < row.length ? i : -1
    }
    function inPad(p) { var d = kb.pad; return d !== null && p.x >= d.x && p.x < d.x + d.w && p.y >= d.y && p.y < d.y + d.h }
    function padBtnAt(p) {  // "left" / "right": the button area under the pad at p, or ""
        var l = kb.pbl, r = kb.pbr
        if (l && p.x >= l.x && p.x < l.x + l.w && p.y >= l.y && p.y < l.y + l.h) return "left"
        if (r && p.x >= r.x && p.x < r.x + r.w && p.y >= r.y && p.y < r.y + r.h) return "right"
        return ""
    }
    property var padBtn: ({})      // "left" / "right" -> fingers resting on that button area (the PC holds the button)
    function padBtnAdd(n, d) {
        var b = Object.assign({}, padBtn), was = b[n] || 0, now = Math.max(0, was + d)   // a new object, so the bindings see the change
        if (now) b[n] = now; else delete b[n]
        padBtn = b
        if (!was && now) act("padbtn " + n + " 1")
        else if (was && !now) act("padbtn " + n + " 0")
    }
    property var kbHeld: ({})      // modifier name -> {n: fingers on it, used: a key fired while held}
    property var kbLocked: ({})    // modifier name -> true: tapped on its own, down until the next key
    property bool kbCaps: false
    property var kbTouch: ({})     // pointId (or "pen") -> {k: key, b: shortcut button, pad: bool, palm: bool}
    property var padPts: ({})      // pad contacts, view pixels
    property int padPalms: 0
    property int kbRepeatKey: -1
    property string kbRepeatBar: ""   // a volume key held in the bottom-left corner
    function kbReset() {
        for (var m in kbHeld) act("key " + m + " 0")
        for (var l in kbLocked) if (!kbHeld[l]) act("key " + l + " 0")
        for (var pb in padBtn) act("padbtn " + pb + " 0")
        padBtn = ({})
        kbHeld = ({}); kbLocked = ({}); kbTouch = ({}); padPts = ({}); padPalms = 0; kbDown = ({})
        kbRepeatTimer.stop(); kbRepeatKey = -1; kbRepeatBar = ""
        sendPad()
    }
    function kbModOn(n) { return !!kbHeld[n] || !!kbLocked[n] }
    function kbFire(i) {  // a key (not a modifier) goes to the PC; locked modifiers then let go
        var n = kb.keys[i].n
        act("keytap " + n)
        if (n === "capslock") kbCaps = !kbCaps
        var h = kbHeld
        for (var m in h) h[m].used = true
        kbHeld = h
        var l = kbLocked, any = false
        for (var lm in l) { if (!kbHeld[lm]) act("key " + lm + " 0"); any = true }
        if (any) kbLocked = ({})
    }
    function kbPress(id, p, size, pen) {
        var t = kbTouch
        var pbn = pen ? "" : padBtnAt(p)
        if (pbn !== "" && !(palmSize > 0 && size > palmSize * 1.5)) {  // a thumb lies flatter than a fingertip: more room than the palm limit
            t[id] = {pbtn: pbn}; kbTouch = t
            padBtnAdd(pbn, 1)
            return   // the button is down until this finger lifts, wherever it slides
        }
        if (!pen && palmSize > 0 && size > palmSize) {  // palm: decided at touch-down only, so a pad drag never turns into one
            t[id] = {palm: true}; kbTouch = t
            if (inPad(p)) { padPalms++; sendPad() }
            return
        }
        if (!pen && kbLightHit(p)) { t[id] = {light: true, y0: p.y, moved: false}; kbTouch = t; return }
        var b = kbBarAt(p)
        if (b !== "") {
            t[id] = {bar: b}; kbTouch = t
            if (b === "volumeup" || b === "volumedown") {  // volume: a step now, then more while held (Ted)
                act("keytap " + b); kbRepeatKey = -1; kbRepeatBar = b; kbRepeatTimer.interval = 400; kbRepeatTimer.restart()
            }
            return   // the others fire when the finger lifts
        }
        var r = kbRowAt(p)
        if (r >= 0) {
            if (swipeCands.length) { t[id] = {cand: r}; kbTouch = t; return }   // a suggestion: picked on lift
            var rn = kbTop[r]
            t[id] = {top: rn, r: r}; kbTouch = t   // types when the finger lifts, like the other keys
            kbDownAdd("t" + r, 1)
            return
        }
        if (!pen && inPad(p)) { t[id] = {pad: true}; kbTouch = t; var pp = padPts; pp[id] = p; padPts = pp; sendPad(); return }
        var k = kbKeyAt(p)
        t[id] = {k: k, sx: p.x, sy: p.y}; kbTouch = t
        if (k < 0) return
        kbDownAdd(k, 1)
        var n = kb.keys[k].n
        if (kbMods.indexOf(n) >= 0) {
            var h = kbHeld
            if (h[n]) h[n].n++
            else { h[n] = {n: 1, used: false, locked: !!kbLocked[n]}; if (!kbLocked[n]) act("key " + n + " 1") }
            kbHeld = h
        } else if (kbRepeat.indexOf(n) >= 0) { kbRepeatBar = ""; kbRepeatKey = k; kbRepeatTimer.interval = 400; kbRepeatTimer.restart() }
    }
    function kbMove(id, p) {
        var g = kbTouch[id]
        if (g && g.light) { kbLightSwipe(g, p); return }
        if (g && g.pad) { var pp = padPts; pp[id] = p; padPts = pp; sendPad() }
        // swipe typing: a finger that leaves a letter key by half a key width is spelling a word
        if (g && g.k !== undefined && g.k >= 0 && g.k < kb.keys.length) {
            if (!g.path) {
                if (Math.hypot(p.x - g.sx, p.y - g.sy) < kb.u * 0.5) return
                // gestures belong to the touchpad only (Ted, 2026-12-05): a finger that went down on a
                // key never becomes a pad finger, whether swipe typing is on or off
                if (!kbSwipe || !/^[a-z']$/.test(kb.keys[g.k].n)) return
                g.path = [kbUnits(Qt.point(g.sx, g.sy))]
                kbDownAdd(g.k, -1)
            }
            if (g.path.length < 400) g.path.push(kbUnits(p))
        }
    }
    function kbRelease(id, p) {
        var t = kbTouch, g = t[id]
        delete t[id]; kbTouch = t
        if (!g) return
        if (g.pbtn !== undefined) { padBtnAdd(g.pbtn, -1); return }
        if (g.light) { if (g.moved) lightHide.restart(); return }
        if (g.palm) { if (padPalms > 0 && inPad(p)) { padPalms--; sendPad() } return }
        if (g.bar !== undefined) {
            if (kbRepeatBar === g.bar) { kbRepeatTimer.stop(); kbRepeatBar = "" }
            if (g.bar === "volumeup" || g.bar === "volumedown") return   // already stepped while down
            if (kbBarAt(p) === g.bar) {
                if (g.bar === "hilite") { kbHi = !kbHi; act("kbhl " + (kbHi ? 1 : 0)); say(kbHi ? "Key highlight on" : "Key highlight off") }
                else if (g.bar === "swipe") { kbSwipe = !kbSwipe; act("kbswipe " + (kbSwipe ? 1 : 0)); say(kbSwipe ? "Swipe typing on" : "Swipe typing off") }
                else if (g.bar === "write") {
                    kbWrite = !kbWrite; act("kbwrite " + (kbWrite ? 1 : 0)); say(kbWrite ? "Pen writes text" : "Pen is the pen")
                    if (!kbWrite && !hwPad) hwReset()
                }
                else if (g.bar === "ink") {
                    kbInk = !kbInk; act("kbink " + (kbInk ? 1 : 0)); say(kbInk ? "Pen strokes on" : "Pen strokes off")
                    if (!kbInk) { endStroke(); clearInk(); penDown = false }
                }
                else act("keytap " + g.bar)
            }
            return
        }
        if (g.cand !== undefined) {
            if (g.cand < swipeCands.length && kbRowAt(p) === g.cand) act("swipepick " + g.cand)
            swipeDone()
            return
        }
        if (g.path) {  // the swipe ends: the PC guesses the word, types it, and sends back the suggestions
            kbMove(id, p)
            var step = Math.max(1, Math.ceil(g.path.length / 80)), out = []
            for (var i = 0; i < g.path.length; i += step) out.push(g.path[i])
            if (out[out.length - 1] !== g.path[g.path.length - 1]) out.push(g.path[g.path.length - 1])
            act("swipe " + (kbModOn("shift") ? 1 : 0) + " " + out.join(" "))
            var l = kbLocked, any = false   // a locked Shift was for this word only
            for (var lm in l) { if (!kbHeld[lm]) act("key " + lm + " 0"); any = true }
            if (any) kbLocked = ({})
            return
        }
        swipeDone()
        if (g.top !== undefined) {
            kbDownAdd("t" + g.r, -1)
            if (p.y > kb.rowY - 30 && p.y < kb.rowY + kbRowH + 30) act("keytap " + g.top)
            return
        }
        if (g.pad) { var pp = padPts; delete pp[id]; padPts = pp; sendPad(); return }
        if (g.k === undefined || g.k < 0 || g.k >= kb.keys.length) return   // the mode tab, or nothing under it
        kbDownAdd(g.k, -1)
        var key = kb.keys[g.k], n = key.n
        if (kbMods.indexOf(n) >= 0) {
            var h = kbHeld, e = h[n]
            if (!e) return
            if (--e.n > 0) { kbHeld = h; return }
            delete h[n]; kbHeld = h
            var l = kbLocked
            if (e.locked) { delete l[n]; act("key " + n + " 0") }        // tapped again: unlock
            else if (e.used) act("key " + n + " 0")                       // held for a combination
            else l[n] = true                                              // tapped on its own: locked for the next key
            kbLocked = l
            return
        }
        if (kbRepeatKey === g.k) {
            var repeated = kbRepeatTimer.interval < 400
            kbRepeatTimer.stop(); kbRepeatKey = -1
            if (repeated) return
        }
        // fires on lift, on the key it went down on, unless the finger slid well off it
        if (p.x > key.x - 30 && p.x < key.x + key.w + 30 && p.y > key.y - 30 && p.y < key.y + key.h + 30) kbFire(g.k)
    }
    Timer {
        id: kbRepeatTimer; interval: 400; repeat: true
        onTriggered: {
            if (win.kbRepeatBar !== "") { interval = 120; win.act("keytap " + win.kbRepeatBar); return }
            interval = 70; if (win.kbRepeatKey >= 0) win.kbFire(win.kbRepeatKey)
        }
    }
    property string lastPad: ""
    function sendPad() {  // the pad's contacts as fractions of the view, like sendTouch
        var dead = Date.now() - penSeen < 700
        var out = ["touch", dead ? "dead" : "live", padPalms]
        // in the (turned) frame's own axes: a finger moving right as the tablet is held moves the cursor right
        if (!dead) for (var id in padPts) out.push(id, (padPts[id].x / fw).toFixed(4), (padPts[id].y / fh).toFixed(4))
        var line = out.join(" ")
        if (line === lastPad) return
        lastPad = line
        act(line)
    }
    property bool tabPen: false    // the pen went down on the mode tab
    function imodePen(pv, touching) {  // true if the tablet takes the pen (the PC may still use it)
        if (imodeOn) return !kbInk     // hybrid: the pen is the PC's everywhere; ink only with "show strokes" on
        var p = toFrame(pv)
        if (touching && !tabPen && modeTabHit(p)) { tabPen = true; modeTouch(p); return true }
        if (tabPen) { if (!touching) tabPen = false; return true }
        return false
    }

    function drawBarIcon(c, n, cx, cy, on) {  // media keys and the highlight toggle, thin lines like the mode icon
        c.reset(); c.strokeStyle = "black"; c.fillStyle = "black"; c.lineWidth = 2.4; c.lineJoin = "round"; c.lineCap = "round"
        c.save(); c.translate(cx, cy); c.scale(1.25, 1.25); c.lineWidth = 2.4 / 1.25; c.beginPath()
        if (n === "playpause") {
            c.moveTo(-15, -12); c.lineTo(-15, 12); c.lineTo(2, 0); c.closePath()
            c.moveTo(9, -12); c.lineTo(9, 12); c.moveTo(16, -12); c.lineTo(16, 12)
        } else if (n === "swipe") {  // a finger's path through three dots; struck through while off
            c.moveTo(-16, 8); c.bezierCurveTo(-8, -18, 2, 18, 16, -8)
            c.stroke(); c.beginPath()
            c.arc(-16, 8, 3, 0, 2 * Math.PI); c.fill(); c.beginPath()
            c.arc(16, -8, 3, 0, 2 * Math.PI); c.fill(); c.beginPath()
            if (!on) { c.moveTo(-14, -14); c.lineTo(14, 14) }
        } else if (n === "ink") {  // a pen and the line it leaves; struck through while off
            c.moveTo(-2, 4); c.lineTo(10, -12); c.lineTo(15, -8); c.lineTo(3, 8); c.closePath()
            c.moveTo(-2, 4); c.lineTo(-4, 11); c.lineTo(3, 8)
            c.moveTo(-4, 11); c.bezierCurveTo(-10, 17, -12, 5, -18, 11)
            if (!on) { c.moveTo(-14, -14); c.lineTo(14, 14) }
        } else if (n === "write") {  // a pen over a written loop; struck through while off
            c.moveTo(4, -2); c.lineTo(14, -16); c.lineTo(19, -12); c.lineTo(9, 2); c.closePath()
            c.moveTo(4, -2); c.lineTo(2, 5); c.lineTo(9, 2)
            c.moveTo(-20, 14); c.bezierCurveTo(-14, 2, -8, 2, -10, 12); c.bezierCurveTo(-12, 20, -2, 18, 2, 10)
            c.bezierCurveTo(4, 16, 10, 18, 16, 12)
            if (!on) { c.moveTo(-14, -14); c.lineTo(14, 14) }
        } else if (n === "hilite") {  // a key cap; filled while highlighting is on
            c.rect(-15, -15, 30, 30); c.stroke(); c.beginPath()
            if (on) { c.rect(-9, -9, 18, 18); c.fill() }
            else { c.moveTo(-7, 7); c.lineTo(0, -7); c.lineTo(7, 7); c.moveTo(-4, 2); c.lineTo(4, 2) }   // an "A"
        } else {  // speaker, then + / - / x
            c.moveTo(-18, -6); c.lineTo(-11, -6); c.lineTo(-3, -13); c.lineTo(-3, 13); c.lineTo(-11, 6); c.lineTo(-18, 6); c.closePath()
            if (n === "volumeup") { c.moveTo(4, 0); c.lineTo(18, 0); c.moveTo(11, -7); c.lineTo(11, 7) }
            else if (n === "volumedown") { c.moveTo(4, 0); c.lineTo(18, 0) }
            else { c.moveTo(5, -7); c.lineTo(17, 7); c.moveTo(17, -7); c.lineTo(5, 7) }
        }
        c.stroke(); c.restore()
    }
    function drawModeIcon(c, m, cx, cy, col) {  // m = the mode drawn: tablet = pen, hybrid = keyboard; thin lines like the panel's
        c.reset(); c.strokeStyle = col; c.lineWidth = 2.4; c.lineJoin = "round"; c.lineCap = "round"
        c.save(); c.translate(cx, cy); c.scale(1.25, 1.25); c.beginPath()
        if (m === "tablet") { c.moveTo(-14, 14); c.lineTo(10, -10); c.lineTo(16, -4); c.lineTo(-8, 20); c.closePath(); c.moveTo(-18, 22); c.lineTo(-14, 14); c.lineTo(-8, 20); c.closePath() }
        else { c.rect(-24, -14, 48, 28); for (var i = 0; i < 4; i++) { c.moveTo(-16 + i * 10, -6); c.lineTo(-12 + i * 10, -6) } c.moveTo(-12, 4); c.lineTo(12, 4) }
        c.stroke(); c.restore()
    }
    function drawRotateIcon(c, cx, cy, size, lw) {  // Ted's rotate icon (24 x 24 viewBox), drawn as arcs and lines
        var k = size / 24
        c.reset(); c.strokeStyle = "black"; c.lineCap = "round"; c.lineJoin = "round"
        c.save(); c.translate(cx - 12 * k, cy - 12 * k); c.scale(k, k); c.lineWidth = (lw || 2.6) / k
        var ox = 11.966, oy = 12.05, r = 7.05
        c.beginPath(); c.moveTo(22, 12); c.lineTo(19, 15); c.lineTo(16, 12); c.stroke()             // arrow heads
        c.beginPath(); c.moveTo(2, 12); c.lineTo(5, 9); c.lineTo(8, 12); c.stroke()
        c.beginPath(); c.moveTo(19.016, 14); c.lineTo(19.016, 12.05)                                // upper arc
        c.arc(ox, oy, r, 0, Math.atan2(6.22 - oy, 8 - ox), true); c.stroke()
        c.beginPath(); c.arc(ox, oy, r, Math.atan2(17.845 - oy, 16.016 - ox), Math.PI, false)     // lower arc
        c.lineTo(5, 10); c.stroke()
        c.restore()
    }
    function clearInk() {
        stroke = null; last = null; lastStroke = null; held = null
        // only strokes: the e-paper pen-mode item also lives in `ink` and must stay
        for (var i = ink.children.length - 1; i >= 0; i--)
            if (ink.children[i].trail) ink.children[i].destroy()
    }

    // "snap W x y x y ...": the PC recognised a shape. Replace the stroke with the clean outline
    // (points as fractions of the digitizer, like the pen) and ignore the pen until it lifts.
    function snap(a) {
        var victim = stroke || lastStroke
        if (victim) victim.destroy()
        stroke = null; last = null; lastStroke = null
        if (mode !== "ink") return
        var w = 2 + 5 * parseFloat(a[0])
        var st = fader.createObject(ink, {})
        var prev = null
        for (var i = 1; i + 1 < a.length; i += 2) {
            var p = view.mapFromItem(win.contentItem, parseFloat(a[i]) * win.width, parseFloat(a[i + 1]) * win.height)
            if (prev) {
                var dx = p.x - prev.x, dy = p.y - prev.y
                seg.createObject(st, {x: prev.x, y: prev.y, len: Math.sqrt(dx * dx + dy * dy), w: w,
                                      rotation: Math.atan2(dy, dx) * 180 / Math.PI})
            }
            prev = p
        }
        if (penDown) held = st
        else if (fadeMs > 0) st.fade(fadeMs)
    }

    function hintHit(item, p) {
        if (!item.visible) return false
        var q = item.mapFromItem(view, p.x, p.y)
        return q.x >= -20 && q.y >= -20 && q.x < item.width + 20 && q.y < item.height + 20
    }
    // ---- panel: the fold tab and the buttons, by finger or pen
    function tabHit(p) {  // the side whose shortcut panel's tab is under p, or ""
        var t = tabAt(p)
        return t && t.k === "keys" ? t.s : ""
    }
    function inPanel(p) { return uiAt(p) !== null }

    // -1 / +1 on the profile arrows (only with more than one profile), 0 elsewhere
    function profileArrow(p) {
        var s = panelAt(p)
        if (s === "" || !sideOpen(s) || profileCount < 2 || p.y < profY || p.y >= profY + profH) return 0
        var x = p.x - sideX(s)
        return x < panelPx * 0.3 ? -1 : x >= panelPx * 0.7 ? 1 : 0
    }
    function buttonAt(p) {
        var s = panelAt(p)
        if (s === "" || !sideOpen(s) || p.y < headH || p.y >= view.height - footOf(s)) return -1
        var i = narrow ? Math.floor((p.y - headH + scrollOf(s)) / cellH) + (s === "right" ? 16 : 0)
                       : Math.floor((p.y - headH) / cellH) * 2 + (p.x - sideX(s) >= cellW ? 1 : 0) + (s === "right" ? 16 : 0)
        if (narrow && (i - (s === "right" ? 16 : 0)) >= 16) return -1
        return i < buttons.length ? i : -1
    }
    function setLatch(i, on) {
        var l = {}
        for (var key in latched) if (latched[key]) l[key] = true
        if (on) l[i] = true; else delete l[i]
        latched = l
    }
    function fold(s) { toggle("keys", s) }
    // Returns what was pressed: -2 for the fold tab, a button index, or -1.
    function pressAt(p) {
        var t = tabHit(p)
        if (t !== "") { fold(t); return t === "right" ? -6 : -2 }
        if (gestureBtnHit(p)) { gestureSheet = !gestureSheet; return -4 }
        if (lightHit(p)) { lightAt(p); return -5 }
        var arrow = profileArrow(p)
        if (arrow) { latched = ({}); act("profile " + (arrow > 0 ? "next" : "prev")); return -3 }
        var i = buttonAt(p)
        pressBtn(i)
        return i
    }
    function pressBtn(i) {
        if (i < 0) return
        var b = buttons[i]
        if (!b || b.kind === "none") return
        pressing = i
        if (b.kind === "tap") { act("press " + i); say(b.t) }
        else if (b.kind === "pen") { penOut = !penOut; act("pen " + (penOut ? 1 : 0)); say(penOut ? "Pen on" : "Pen off") }
        else if (b.kind === "snap") { snapOn = !snapOn; act("snap " + (snapOn ? 1 : 0)); say(snapOn ? "Shapes on" : "Shapes off") }
        else if (b.kind === "local") { clearInk() }
        else if (b.kind === "trace") { act("traceadjust") }
        else if (b.kind === "light") { act("light") }
        else if (b.kind === "mask") { act("maskinvert") }
        else if (b.kind === "hold") {
            if (latched[i]) { act("release " + i); setLatch(i, false); keepLatch = false; say(b.t + " released") }
            else { act("press " + i); setLatch(i, true); keepLatch = true; holdStart = Date.now() }
        }
    }
    // A quick tap locks a hold button down until it's tapped again; holding it with a finger
    // works like the key itself (down while touched). The pen always locks.
    function releaseBtn(i, byPen) {
        pressing = -1
        if (i < 0) return
        var b = buttons[i]
        if (!b || b.kind !== "hold" || !keepLatch) return
        keepLatch = false
        if (!byPen && Date.now() - holdStart > 400) { act("release " + i); setLatch(i, false) }
        else say(b.t + " locked: tap again to release")
    }

    // Each segment is its own small item rather than pixels in one big Canvas: a Canvas
    // re-uploads the whole 1620x2160 texture per change, so the e-paper backend refreshes a
    // large area every time. Small items keep each update to the few pixels the pen touched.
    function pen(px, py, pressure, touching, eraser, inRange) {
        if (inRange) {
            penSeen = Date.now()
            if (gMode !== "" && gMode !== "dead") { endGesture(); sendTouch() }  // the pen came back: a hand on the screen is a palm
        }
        var p = view.mapFromItem(win.contentItem, px, py)
        if (hwHover && !(mode === "ink" && imodeOn)) hwHover = false
        if (mode === "ink" && imodeOn && hwPen(p, pressure, touching, eraser, inRange)) { endStroke(); return }   // handwriting
        if (mode === "ink" && imodePen(p, touching)) { endStroke(); penDown = false; return }
        if (mode === "ink" && imodeOn) { inkPen(p, pressure, touching, eraser); return }   // Hybrid: strokes only, no panels under the pen
        if (anyHover && mode === "ink") peekPen(p, touching, inRange)
        var u = uiAt(p), mine = u !== null && !kindFingers(u.k)   // finger tap only: the pen draws through
        if (stripPen || (touching && mine && u.k !== "keys")) {  // the mask and tracing image panels take the pen (so does the PC)
            endStroke()
            if (touching && !stripPen) { stripPen = true; stripTouch(u, p) }
            if (!touching) stripPen = false
            return
        }
        if (penBtn !== -1 || (touching && mine)) {
            // the shortcut panel takes the pen; the PC ignores the pen over the panel too
            endStroke()
            if (touching && penBtn === -1) { penBtn = pressAt(p); if (penBtn === -1) penBtn = 99 }
            else if (touching && penBtn === -5 && lightHit(p)) lightAt(p)   // dragging along the light bar
            else if (!touching || !inPanel(p)) { if (penBtn >= 0 && penBtn !== 99) releaseBtn(penBtn, true); else pressing = -1; penBtn = -1 }
            return
        }
        if (sheetPen || (touching && gestureSheet)) {  // a tap closes the gestures sheet, and draws nothing
            endStroke()
            if (touching && !sheetPen) { gestureSheet = false; sheetPen = true }
            if (!touching) sheetPen = false
            return
        }
        inkPen(p, pressure, touching, eraser)
    }
    function inkPen(p, pressure, touching, eraser) {  // the pen on the drawing area: its trail
        penDown = touching
        if (held) {
            if (touching) return
            if (fadeMs > 0) held.fade(fadeMs)
            held = null
        }
        if (mode !== "ink" || !touching || eraser) { endStroke(); return }
        if (!stroke) { stroke = fader.createObject(ink, {}); last = p; return }
        var dx = p.x - last.x, dy = p.y - last.y
        var len = Math.sqrt(dx * dx + dy * dy)
        if (len < 2) return
        seg.createObject(stroke, {x: last.x, y: last.y, len: len, w: 2 + 5 * pressure,
                                  rotation: Math.atan2(dy, dx) * 180 / Math.PI})
        last = p
    }

    function endStroke() {
        if (stroke && fadeMs > 0) stroke.fade(fadeMs)
        if (stroke) lastStroke = stroke
        stroke = null; last = null
    }

    // ---- finger gestures on the drawing area
    //   two fingers: drag = pan (the PC holds Space and drags), pinch = zoom in / out
    //   three fingers: swipe right-to-left = undo, left-to-right = redo
    //   five fingers: twist = rotate the canvas (the PC holds the rotate key and drags in a circle)
    // Ignored while the pen is near the screen (that's a resting hand) and with 6+ fingers.
    property var gPts: ({})        // pointId -> {x, y}
    property string gMode: ""      // "" | pan | pinch | three | five | rotate | dead
    property var gAng0: ({})       // five fingers: pointId -> angle around the centroid at the start
    property real gRotSent: 0      // degrees last sent
    property int gMax: 0
    property real gD0: 0           // finger distance when the second finger landed
    property real gDLast: 0        // distance at the last zoom step
    property var gC0: null         // centroid when the current finger count began
    property var gSent: null       // last pan offset sent
    property var touchBtn: ({})    // pointId -> panel item, for fingers that landed on the panel
    // narrow panels: pointId -> {key, y0, s0, p, moved, pressed, btn} for a finger on a scrolling
    // part (touchBtn -7). A drag scrolls; a tap presses on lifting; holding still presses (hold keys)
    property var drags: ({})
    Timer {
        id: dragHold; interval: 350
        onTriggered: {
            var d = win.drags
            for (var k in d) {
                var g = d[k]
                if (g.moved || g.pressed || g.key === "mask" || g.key === "trace") continue
                g.pressed = true; g.btn = win.pressAt(g.p)
            }
            win.drags = d
        }
    }
    property real palmSize: 0      // contact size (panel units) above which a touch is a palm; 0 = off
    property var palms: ({})       // pointId -> true: contacts judged to be a palm, ignored until lifted
    property real gLastEv: 0       // last touch event of any kind, for the stuck-contact sweep
    property real swipeStep: 100   // three-finger swipe: px of drag per undo / redo step
    property int gSteps: 0         // net steps sent this swipe: < 0 undos, > 0 redos
    // taps: a touch (all fingers down and up again) that is short and barely moves
    property var gStart: ({})      // pointId -> where it landed
    property real gMoved: 0        // furthest any finger strayed this touch
    property real gT0: 0           // when the first finger landed
    property bool gTapOk: true     // nothing (pan, zoom, swipe, pen) happened this touch
    property int tapN: 0           // fingers of the tap series in progress
    property int tapK: 0           // taps so far in it

    function gList() { var l = []; for (var k in gPts) l.push(gPts[k]); return l }
    function centroid(l) {
        var x = 0, y = 0
        for (var i = 0; i < l.length; i++) { x += l[i].x; y += l[i].y }
        return {x: x / l.length, y: y / l.length}
    }
    function spread(l) { return Math.sqrt(Math.pow(l[0].x - l[1].x, 2) + Math.pow(l[0].y - l[1].y, 2)) }
    function fingerAngles(l, ids) {
        var c = centroid(l), out = {}
        for (var i = 0; i < ids.length; i++) { var p = gPts[ids[i]]; out[ids[i]] = Math.atan2(p.y - c.y, p.x - c.x) }
        return out
    }
    function twist() {  // mean turn of the five fingers since the start, in degrees (clockwise +)
        var ids = Object.keys(gPts), now = fingerAngles(gList(), ids), sum = 0, n = 0
        for (var i = 0; i < ids.length; i++) {
            if (!(ids[i] in gAng0)) continue
            var d = now[ids[i]] - gAng0[ids[i]]
            while (d > Math.PI) d -= 2 * Math.PI
            while (d < -Math.PI) d += 2 * Math.PI
            sum += d; n++
        }
        return n ? sum / n * 180 / Math.PI : 0
    }
    function endGesture() {
        if (gMode === "pan") act("pan end")
        if (gMode === "rotate") act("rotate end")
        gMode = "dead"   // until every finger is up
        gTapOk = false
    }
    // A finished touch: count it towards a tap series and report the series once no further
    // tap follows (the PC decides what "tap 1 3" etc. do; unassigned ones do nothing).
    function touchEnded() {
        // five fingers never land or lift quite together, so they get a little longer
        var tap = gTapOk && (gMax <= 3 || gMax === 5) && gMoved < 30 && Date.now() - gT0 < (gMax === 5 ? 500 : 350)
        if (!tap) { tapTimer.stop(); tapK = 0; return }
        if (tapTimer.running && tapN === gMax) tapK++
        else { tapN = gMax; tapK = 1 }
        tapTimer.restart()
    }
    // Contact size as Qt reports it (the panel's ABS_MT_TOUCH_MAJOR); 0 if the platform gives none.
    function touchSize(t) {
        var d = t.ellipseDiameters
        return d ? Math.max(d.width, d.height) : 0
    }
    // A palm: drop the contact and end whatever gesture it was part of. Sticky until it lifts,
    // because a palm often lands small at its edge and grows.
    function palmCheck(t) {
        if (palmSize <= 0 || touchSize(t) <= palmSize || palms[t.pointId]) return false
        var pl = palms; pl[t.pointId] = true; palms = pl
        console.warn("LOG:palm " + Math.round(touchSize(t)))
        if (t.pointId in gPts) { var g = gPts; delete g[t.pointId]; gPts = g }
        endGesture()
        return true
    }
    // A contact whose release got lost would block gestures for good: after 3 s with no touch
    // events at all, forget every contact.
    Timer {
        interval: 1000; repeat: true; running: Object.keys(win.gPts).length > 0
        onTriggered: if (Date.now() - win.gLastEv > 3000) {
            console.warn("LOG:touch sweep " + Object.keys(win.gPts).length)
            win.endGesture(); win.gPts = ({}); win.palms = ({}); win.fingersChanged(); win.sendTouch()
        }
    }
    Timer {  // changes settle, then one Content-mode pass (not while the pen is drawing)
        id: epDebounce; interval: 250
        onTriggered: {
            if (!win.penModeItem) return
            if (win.penDown || win.adj) { restart(); return }
            win.epRefreshing = true; win.epMode(); epNudge.flip = !epNudge.flip; win.requestUpdate(); epBack.restart()
        }
    }
    Timer { id: epBack; interval: 1500; onTriggered: { win.epRefreshing = false; win.epMode() } }
    // Whole-screen clean refresh (five fingers swiped down): black for a moment, then the page,
    // both in Content mode, which clears e-ink leftovers.
    function fullRefresh() {
        epDebounce.stop(); epRefreshing = true; epMode()
        epCover.visible = true; win.requestUpdate(); epUncover.restart()
    }
    Timer {
        id: epUncover; interval: 350
        onTriggered: { epCover.visible = false; epNudge.flip = !epNudge.flip; win.requestUpdate(); epBack.restart() }
    }
    Timer { id: tapTimer; interval: 330; onTriggered: { if (win.tapK > 0) win.act("tap " + win.tapN + " " + win.tapK); win.tapK = 0 } }
    // Adjusting the tracing image: one finger drags it, two zoom it (about its centre).
    property var adj: null         // {c, d, x, y, s} where the current finger count began
    function adjustChanged() {
        var l = gList(), n = l.length
        if (n === 0) {
            if (adj && adj.tap && adj.moved < 20 && hintHit(traceHint, adj.c)) {
                traceX = adj.x; traceY = adj.y; traceScale = adj.s
                act("traceadjust")  // "tap here when done"
            } else if (adj) act("trace " + traceX.toFixed(1) + " " + traceY.toFixed(1) + " " + traceScale.toFixed(4))
            adj = null; gMode = ""; gMax = 0; return
        }
        var first = !adj
        adj = {c: centroid(l), d: n > 1 ? spread(l) : 0, x: traceX, y: traceY, s: traceScale,
               tap: first ? n === 1 : false, moved: 0}
    }
    function adjustMoved() {
        var l = gList()
        if (!adj || !l.length) return
        var c = centroid(l)
        adj.moved = Math.max(adj.moved, Math.abs(c.x - adj.c.x) + Math.abs(c.y - adj.c.y))
        if (adj.moved > 5) imgMoved = true
        traceX = adj.x + c.x - adj.c.x
        traceY = adj.y + c.y - adj.c.y
        if (l.length > 1 && adj.d > 20) traceScale = Math.max(0.05, Math.min(20, adj.s * spread(l) / adj.d))
    }
    // Every contact to the PC as fractions of the view: "touch live|dead <palms> id x y ...". The PC
    // shows them on its live view and, in Windows-touch mode, injects them ("dead" = lift them all).
    function sendTouch() {
        var out = ["touch", gMode === "dead" || traceAdjust ? "dead" : "live", Object.keys(palms).length]
        for (var id in gPts)
            out.push(id, (gPts[id].x / view.width).toFixed(4), (gPts[id].y / view.height).toFixed(4))
        var line = out.join(" ")
        if (line === lastTouch) return  // a resting finger repeats itself many times a second
        lastTouch = line
        act(line)
    }
    property string lastTouch: ""
    function fingersChanged() {
        if (traceAdjust) { adjustChanged(); return }
        var l = gList(), n = l.length
        gMax = Math.max(gMax, n)
        if (n === 0) {
            if (gMode === "pan") act("pan end")
            if (gMode === "rotate") act("rotate end")
            if (gMax > 0 && !nativeTouch) touchEnded()
            gMode = ""; gMax = 0; gC0 = null; gMoved = 0; gTapOk = true; gStart = ({}); gT0 = 0; return
        }
        if (gT0 === 0) gT0 = Date.now()
        if (gMode === "dead") return
        if (gMax > 5 || Date.now() - penSeen < 700 || !gesturesOn || mode !== "ink") { endGesture(); return }
        if (nativeTouch) { gMode = "native"; return }
        if (gMode === "rotate" && n !== 5) { endGesture(); return }
        if (n === 5) {
            if (gMode === "three" && gSteps !== 0) { endGesture(); return }
            if (gMode === "pan") act("pan end")
            gMode = "five"; gC0 = centroid(l); gAng0 = fingerAngles(l, Object.keys(gPts)); gRotSent = 0
        } else if (gMode === "five") {
            gMode = "dead"   // a finger lifted before any turn: just a five-finger touch
        } else if (n === 3) {
            if (gMode === "pan") act("pan end")
            gMode = "three"; gC0 = centroid(l); gSteps = 0
        } else if (n === 2 && gMode === "") {
            gC0 = centroid(l); gD0 = spread(l); gDLast = gD0
        } else if (n < 2 && (gMode === "pan" || gMode === "pinch")) {
            endGesture()
        }
    }
    function fingersMoved() {
        if (traceAdjust) { adjustMoved(); return }
        var l = gList()
        for (var id in gPts) {
            var a = gPts[id], b = gStart[id]
            if (b) gMoved = Math.max(gMoved, Math.abs(a.x - b.x) + Math.abs(a.y - b.y))
        }
        if (nativeTouch) return
        if (gMode === "dead" || !gC0) return
        if (l.length === 2 && (gMode === "" || gMode === "pan" || gMode === "pinch")) {
            var c = centroid(l), d = spread(l)
            if (gMode === "") {
                if (gD0 > 0 && Math.abs(d / gD0 - 1) > 0.18) { gMode = "pinch"; gDLast = gD0 }
                else if (Math.abs(c.x - gC0.x) + Math.abs(c.y - gC0.y) > 30) { gMode = "pan"; act("pan begin"); gSent = {x: 0, y: 0} }
            }
            if (gMode !== "") gTapOk = false
            if (gMode === "pinch") {
                while (d / gDLast > 1.25) { act("zoomin"); gDLast *= 1.25; say("Zoom in") }
                while (d / gDLast < 0.8) { act("zoomout"); gDLast *= 0.8; say("Zoom out") }
            } else if (gMode === "pan") {
                var dx = c.x - gC0.x, dy = c.y - gC0.y
                if (Math.abs(dx - gSent.x) + Math.abs(dy - gSent.y) >= 3) {
                    act("pan " + Math.round(dx) + " " + Math.round(dy)); gSent = {x: dx, y: dy}
                }
            }
        } else if ((gMode === "five" || gMode === "rotate") && l.length === 5) {
            var a = twist()
            if (gMode === "five") {
                var c5 = centroid(l), dy5 = c5.y - gC0.y
                if (dy5 > 180 && Math.abs(c5.x - gC0.x) < dy5 * 0.6 && Math.abs(a) < 8) {
                    gMode = "dead"; gTapOk = false; clearInk(); fullRefresh(); say("Ink cleared"); act("inkcleared"); return
                }
                if (Math.abs(a) < 8) return
                gMode = "rotate"; gTapOk = false; act("rotate begin")
            }
            if (Math.abs(a - gRotSent) >= 1) { act("rotate " + a.toFixed(1)); gRotSent = a }
        } else if (gMode === "three" && l.length === 3) {
            // one undo per step of drag to the left, one redo per step to the right; dragging
            // back takes steps back. Mostly sideways only, so a vertical slide does nothing.
            var c3 = centroid(l), sx = c3.x - gC0.x, sy = c3.y - gC0.y
            if (gSteps === 0 && Math.abs(sx) < 1.5 * Math.abs(sy)) return
            var k = Math.floor(Math.abs(sx) / swipeStep), target = sx < 0 ? -k : k
            if (target === gSteps) return
            gTapOk = false
            while (gSteps > target) { act("undo"); gSteps-- }
            while (gSteps < target) { act("redo"); gSteps++ }
            say(gSteps < 0 ? "Undo " + (-gSteps) : gSteps > 0 ? "Redo " + gSteps : "No change")
        }
    }
    function fingersUp() {
        if (gMode === "three") { gMode = "dead"; if (gSteps !== 0) gTapOk = false }
    }

    Timer { id: toastTimer; interval: 1600; onTriggered: win.toast = "" }

    Component {  // one stroke, live or finished
        id: fader
        Item {
            id: st
            property bool trail: true
            function fade(ms) { hold.interval = ms; hold.start() }
            // E-ink can't fade smoothly (grey steps ghost and flash in the fast pen waveform),
            // so a trail holds for fadeMs after the pen lifts and is then removed in one update.
            Timer { id: hold; onTriggered: st.destroy() }
        }
    }

    Component {
        id: seg
        Item {  // zero-size pivot at the segment start; rotation turns it toward the end point
            property real len
            property real w
            Rectangle { x: -w / 2; y: -w / 2; width: len + w; height: w; radius: w / 2; color: "black"; antialiasing: false }
        }
    }

    Item {
        id: view
        width: rot % 2 ? win.height : win.width
        height: rot % 2 ? win.width : win.height
        anchors.centerIn: parent
        rotation: rot * 90

        // ------------------------------------------------ paper and tracing image, under the ink
        // Drawn once as plain black items: crisp 1-3 px lines stay sharp on e-ink, where
        // grey or anti-aliased strokes dither. Only the drawing area, never under the panel.
        Item {
            id: paperArea
            visible: win.mode === "ink"
            x: win.resL
            width: view.width - win.resL - win.resR; height: view.height
            clip: true
            Image {
                visible: win.traceSrc !== ""
                source: win.traceSrc
                asynchronous: true; cache: false; smooth: true
                sourceSize.width: 2400; sourceSize.height: 2400   // keep memory sane for huge photos
                fillMode: Image.PreserveAspectFit
                width: Math.max(1, view.width * win.traceScale); height: Math.max(1, view.height * win.traceScale)
                x: (paperArea.width - width) / 2 + win.traceX; y: (paperArea.height - height) / 2 + win.traceY
                opacity: win.traceOpacity
            }
            Loader {
                anchors.fill: parent
                active: win.paper !== "plain"
                sourceComponent: win.paper === "dots" || win.paper === "cross" ? marks : lines
            }
            Image {  // pen mask: shaded where the pen is held back
                visible: win.maskOn
                x: -paperArea.x; width: view.width; height: view.height
                source: win.maskSrc
                cache: false; smooth: true
                opacity: 0.4
            }
            Rectangle {  // while adjusting: a frame says fingers move the image
                visible: win.traceAdjust; anchors.fill: parent; anchors.margins: 6
                color: "transparent"; border.width: 6; border.color: "black"
                Rectangle {
                    id: traceHint
                    anchors.horizontalCenter: parent.horizontalCenter; y: 24; width: hint.width + 40; height: hint.height + 24
                    color: "black"; radius: 12
                    Text { id: hint; anchors.centerIn: parent; color: "white"; font.pixelSize: 26; font.bold: true
                           horizontalAlignment: Text.AlignHCenter
                           text: "Moving the image: 1 finger drags, 2 fingers zoom\nTap here when done" }
                }
            }
        }
        Component {  // families of parallel lines, each rotated about the centre
            id: lines
            Item {
                id: fam
                readonly property real step: win.paperStep
                readonly property var sets: win.paper === "lined" ? [[0, step, 2]]
                    : win.paper === "squared" ? [[0, step, 1], [90, step, 1]]
                    : win.paper === "blueprint" ? [[0, step, 1], [90, step, 1], [0, step * 5, 3], [90, step * 5, 3]]
                    : win.paper === "isometric" ? [[0, step * 0.866, 1], [60, step * 0.866, 1], [120, step * 0.866, 1]] : []
                readonly property real diag: Math.ceil(Math.sqrt(width * width + height * height) / step + 2) * step
                Repeater {
                    model: fam.sets
                    Item {
                        property var set: modelData
                        width: fam.diag; height: fam.diag
                        x: (fam.width - width) / 2; y: (fam.height - height) / 2
                        rotation: set[0]
                        Repeater {
                            model: Math.floor(fam.diag / parent.set[1]) + 1
                            Rectangle {
                                y: index * parent.set[1]; width: parent.width; height: parent.set[2]
                                color: "black"; antialiasing: false
                            }
                        }
                    }
                }
            }
        }
        Component {  // a dot or a small cross at every grid point
            id: marks
            Item {
                id: mk
                readonly property real step: win.paperStep
                readonly property int cols: Math.floor(width / step) + 1
                readonly property bool cross: win.paper === "cross"
                Repeater {
                    model: mk.cols * (Math.floor(mk.height / mk.step) + 1)
                    Item {
                        x: (index % mk.cols) * mk.step; y: Math.floor(index / mk.cols) * mk.step
                        Rectangle { visible: !mk.cross; x: -2; y: -2; width: 4; height: 4; color: "black"; antialiasing: false }
                        Rectangle { visible: mk.cross; x: -7; y: -1; width: 14; height: 2; color: "black"; antialiasing: false }
                        Rectangle { visible: mk.cross; x: -1; y: -7; width: 2; height: 14; color: "black"; antialiasing: false }
                    }
                }
            }
        }

        Item { id: ink; objectName: "ink"; anchors.fill: parent; z: win.imodeOn ? 800 : 0 }   // Hybrid: over the keyboard screen
        Item { id: hwLayer; anchors.fill: parent; z: 801 }   // handwriting waiting to be typed (hwPen)
        Rectangle { id: epCover; visible: false; anchors.fill: parent; color: "black"; z: 1000 }
        Rectangle {  // one pixel that changes on each refresh, so the scene graph has a frame to send
            id: epNudge; property bool flip: false
            x: view.width - 1; y: view.height - 1; width: 1; height: 1; color: flip ? "#fefefe" : "white"
        }

        Rectangle {  // active area that maps to the monitor
            visible: win.mode === "ink"
            x: win.area[0] * view.width; y: win.area[1] * view.height
            width: (win.area[2] - win.area[0]) * view.width; height: (win.area[3] - win.area[1]) * view.height
            color: "transparent"; border.color: "black"; border.width: 2
        }

        // ---------------------------------------------------------------- finger gestures sheet
        Rectangle {
            id: sheet
            visible: win.mode === "ink" && win.gestureSheet
            readonly property real areaX: win.resL
            readonly property real areaW: view.width - win.resL - win.resR
            width: Math.min(areaW - 80, 960); height: sheetCol.height + 64
            x: areaX + (areaW - width) / 2; y: Math.max(40, (view.height - height) / 2)
            color: "white"; border.width: 4; border.color: "black"; radius: 18
            Column {
                id: sheetCol
                x: 40; y: 32; width: sheet.width - 80; spacing: 0
                Text { text: "FINGER GESTURES"; font.pixelSize: 24; font.bold: true; font.letterSpacing: 4; color: "black"
                       bottomPadding: 18 }
                Repeater {
                    model: win.gestureList
                    Item {
                        width: sheetCol.width; height: 62
                        Rectangle { width: parent.width; height: 2; color: "black"; antialiasing: false }
                        Text { x: 0; y: 2; width: parent.width * 0.48; height: 60; verticalAlignment: Text.AlignVCenter
                               text: modelData[0]; font.pixelSize: 28; font.bold: true; color: "black"; elide: Text.ElideRight }
                        Text { x: parent.width * 0.5; y: 2; width: parent.width * 0.5; height: 60; verticalAlignment: Text.AlignVCenter
                               text: modelData[1]; font.pixelSize: 28; color: "black"; elide: Text.ElideRight }
                    }
                }
                Text { topPadding: 22; text: "Tap anywhere to close"; font.pixelSize: 22; color: "black" }
            }
        }

        // ---------------------------------------------------------------- mask and tracing image panels
        Repeater {
          model: ["mask", "trace"]
          Item {
            id: lp
            readonly property string kind: modelData
            readonly property bool isMask: kind === "mask"
            readonly property string side: isMask ? win.stripSide : win.tstripSide
            readonly property string active: isMask ? win.maskActive : win.traceActive
            readonly property bool firstOn: isMask ? win.maskInvert : win.traceAdjust
            visible: win.mode === "ink" && (isMask ? win.stripAvail && win.stripOpen : win.tstripAvail && win.tstripOpen)
            x: win.sideX(side); width: win.panelPx; height: view.height
            Rectangle { anchors.fill: parent; color: "white" }
            Rectangle { x: lp.side === "right" ? 0 : parent.width - 3; width: 3; height: parent.height; color: "black" }
            Rectangle {  // Invert (the mask in use) / Move (the image, with fingers)
                x: 12; y: 96; width: win.tileW; height: 70; radius: 12
                color: lp.firstOn ? "black" : "white"; border.width: 3; border.color: "black"
                Text { anchors.centerIn: parent; text: lp.isMask ? "Invert" : "Move"; font.pixelSize: 24; font.bold: true
                       color: lp.firstOn ? "white" : "black" }
            }
            Rectangle {  // None
                x: win.narrow ? 12 : 24 + win.tileW; y: win.narrow ? 176 : 96; width: win.tileW; height: 70; radius: 12
                color: lp.active === "" ? "black" : "white"; border.width: 3; border.color: "black"
                Text { anchors.centerIn: parent; text: "None"; font.pixelSize: 24; font.bold: true
                       color: lp.active === "" ? "white" : "black" }
            }
            Item {  // narrow: the tiles scroll inside this
            y: win.narrow ? win.stripTop : 0; width: parent.width; height: win.narrow ? win.listH(lp.kind) : parent.height
            clip: win.narrow
            Repeater {
                model: lp.isMask ? win.maskList : win.traceList
                Item {
                    property bool on: modelData.id === lp.active
                    x: win.narrow ? 12 : 12 + (index % 2) * (win.tileW + 12)
                    y: win.narrow ? index * (win.stripTileH + 10) - win.scrollOf(lp.kind)
                                  : win.stripTop + Math.floor(index / 2) * (win.stripTileH + 10)
                    width: win.tileW; height: win.stripTileH
                    visible: win.narrow || win.tileFits(lp.kind, Math.floor(index / 2))
                    Rectangle { width: parent.width; height: win.stripThumbH; color: "white"
                                border.width: parent.on ? 7 : 2; border.color: "black" }
                    Image { x: 4; y: 4; width: parent.width - 8; height: win.stripThumbH - 8
                            fillMode: lp.isMask ? Image.Stretch : Image.PreserveAspectFit
                            source: modelData.thumb ? "file://" + modelData.thumb : ""; cache: false; smooth: true }
                    Rectangle { y: win.stripThumbH + 4; width: parent.width; height: 38; radius: 8
                                color: parent.on ? "black" : "white" }
                    Text { x: 4; y: win.stripThumbH + 4; width: parent.width - 8; height: 38; verticalAlignment: Text.AlignVCenter
                           horizontalAlignment: Text.AlignHCenter; text: modelData.name; elide: Text.ElideRight
                           font.pixelSize: 20; font.bold: true; color: parent.on ? "white" : "black" }
                }
            }
            }
            Rectangle {  // narrow: where the list is scrolled to, along the panel's outer edge
                readonly property real total: (lp.isMask ? win.maskList : win.traceList).length * (win.stripTileH + 10)
                readonly property real h: win.listH(lp.kind)
                visible: win.narrow && total > h
                x: lp.side === "right" ? parent.width - 7 : 3; width: 4; radius: 2; color: "black"
                y: win.stripTop + (total > 0 ? win.scrollOf(lp.kind) / total * h : 0)
                height: total > 0 ? Math.max(24, h * h / total) : 0
            }
            Rectangle {  // Paper: the pattern under the ink; tap the left half for the previous one, the right half for the next
                visible: lp.isMask
                x: 12; y: win.paperTileY; width: parent.width - 24; height: win.paperTileH; radius: 12
                color: "white"; border.width: 3; border.color: "black"
                Text { x: 0; y: 12; width: parent.width; horizontalAlignment: Text.AlignHCenter; text: "PAPER"
                       font.pixelSize: 17; font.bold: true; font.letterSpacing: 2; color: "black" }
                Text { x: 10; y: 46; text: "◀"; font.pixelSize: 26; color: "black" }
                Text { x: parent.width - 10 - width; y: 46; text: "▶"; font.pixelSize: 26; color: "black" }
                Text { x: 40; y: 46; width: parent.width - 80; height: 40; horizontalAlignment: Text.AlignHCenter
                       verticalAlignment: Text.AlignVCenter; text: win.paperNames[win.paper] || win.paper
                       font.pixelSize: 23; font.bold: true; fontSizeMode: Text.HorizontalFit; minimumPixelSize: 14; color: "black" }
            }
          }
        }

        // ---------------------------------------------------------------- side panels
        Repeater {
          model: ["left", "right"]
          Item {
            id: panel
            readonly property string side: modelData
            readonly property bool main: side === win.mainSide   // has the gestures button and the light bar
            readonly property int first: side === "right" ? 16 : 0
            visible: side === "right" ? win.panelOnR && win.panelOpenR : win.panelOnL && win.panelOpen
            x: win.sideX(side); width: win.panelPx; height: view.height
            Rectangle { anchors.fill: parent; color: "white" }
            Rectangle { x: panel.side === "right" ? 0 : parent.width - 3; width: 3; height: parent.height; color: "black" }
            Text {  // the app's name beside the shortcuts tab (Ted: Ink, 34 px, beside the icon, x -16, y +2)
                readonly property real gap: win.tabS + 4 - 16
                visible: win.kinds(panel.side).length < 2   // other tabs in the row take its place
                x: panel.side === "right" ? 8 : gap; y: 2
                width: parent.width - 3 - gap - 8; height: win.tabS
                horizontalAlignment: panel.side === "right" ? Text.AlignRight : Text.AlignLeft
                verticalAlignment: Text.AlignVCenter
                text: "ReDrawable"; color: "black"
                font.family: nameFamily; font.weight: Font.DemiBold; font.pixelSize: 34
                fontSizeMode: Text.HorizontalFit; minimumPixelSize: 18
            }
            Item {  // profile row: < name >
                id: prof
                x: 16; y: win.profY; width: parent.width - 32; height: win.profH
                property bool many: win.profileCount > 1
                Rectangle { anchors.fill: parent; radius: 14; border.width: 3; border.color: "black"; color: "white" }
                Text {
                    x: prof.many ? 56 : 12; width: parent.width - 2 * x; anchors.verticalCenter: parent.verticalCenter
                    horizontalAlignment: Text.AlignHCenter; text: win.profileName; font.pixelSize: 26; font.bold: true
                    fontSizeMode: Text.HorizontalFit; minimumPixelSize: 14; elide: Text.ElideRight; color: "black"
                }
                Repeater {
                    model: prof.many ? 2 : 0
                    Item {  // solid triangles from 2 px rows, like the fold tab
                        x: index === 0 ? 16 : prof.width - 16 - 22; anchors.verticalCenter: parent.verticalCenter
                        width: 22; height: 30; rotation: index === 0 ? 180 : 0
                        Repeater {
                            model: 15
                            Rectangle {
                                property real w: 22 * (1 - Math.abs(index - 7) / 7.5)
                                y: index * 2; width: w; height: 2; color: "black"; antialiasing: false
                            }
                        }
                    }
                }
            }
            Rectangle {  // a short message, shown over the profile row for a moment
                visible: win.toast !== ""
                x: 16; y: win.profY; width: parent.width - 32; height: win.profH
                color: "white"; border.color: "black"; border.width: 3; radius: 14
                Text { anchors.fill: parent; anchors.margins: 12; text: win.toast; font.pixelSize: 21; font.bold: true; color: "black"
                       horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
            }
            Item {  // narrow: the buttons scroll inside this
            y: win.narrow ? win.headH : 0; width: parent.width; height: win.narrow ? win.areaOf(panel.side) : parent.height
            clip: win.narrow
            Repeater {
                model: Math.max(0, Math.min(16, win.buttons.length - panel.first))
                Item {
                    id: cell
                    readonly property int gi: panel.first + index   // the number the PC knows it by
                    property var b: win.buttons[gi]
                    property bool none: !b || b.kind === "none"
                    property bool on: win.pressing === gi || (b.kind === "hold" && !!win.latched[gi])
                                      || (b.kind === "pen" && win.penOut) || (b.kind === "snap" && win.snapOn)
                                      || (b.kind === "trace" && win.traceAdjust) || (b.kind === "light" && win.lightOn)
                                      || (b.kind === "mask" && win.maskInvert)
                    x: (index % win.cols) * win.cellW
                    y: win.narrow ? index * win.cellH - win.scrollOf(panel.side) : win.headH + Math.floor(index / 2) * win.cellH
                    width: win.cellW; height: win.cellH
                    Rectangle {
                        visible: !cell.none
                        anchors.fill: parent; anchors.margins: 8
                        radius: 14; border.width: 3; border.color: "black"
                        color: cell.on ? "black" : "white"
                        Column {
                            anchors.centerIn: parent; spacing: 6; width: parent.width - 12
                            Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: cell.b.t
                                   // up to three lines, smaller the more text there is
                                   // (set from handlers, not a binding: fitSize measures with a shared item)
                                   property real fs: 28
                                   function refit() { fs = win.fitSize(text, width, win.cellH - 64, 28, 16, true) }
                                   onTextChanged: refit(); onWidthChanged: refit(); Component.onCompleted: refit()
                                   font.bold: true; font.pixelSize: fs
                                   wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight
                                   color: cell.on ? "white" : "black" }
                            Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 18
                                   fontSizeMode: Text.HorizontalFit; minimumPixelSize: 12
                                   text: cell.b.kind === "pen" ? (win.penOut ? "on" : "off") : cell.b.kind === "snap" ? (win.snapOn ? "on" : "off")
                                       : cell.b.kind === "light" ? (win.lightBar ? win.lightPct + "%" : "")
                                       : cell.b.kind === "mask" ? (win.maskInvert ? "inverted" : "normal") : cell.b.kind === "trace" ? (win.traceAdjust ? "moving" : "image") : cell.b.s
                                   color: cell.on ? "white" : "black" }
                        }
                    }
                }
            }
            }
            Rectangle {  // narrow: where the buttons are scrolled to, along the panel's outer edge
                readonly property real total: Math.max(0, Math.min(16, win.buttons.length - panel.first)) * win.cellH
                readonly property real shown: win.areaOf(panel.side)
                visible: win.narrow && total > shown
                x: panel.side === "right" ? parent.width - 7 : 3; width: 4; radius: 2; color: "black"
                y: win.headH + (total > 0 ? win.scrollOf(panel.side) / total * shown : 0)
                height: total > 0 ? Math.max(24, shown * shown / total) : 0
            }
            Rectangle {  // opens the gestures sheet
                visible: panel.main && win.gesturesOn
                x: 16; y: win.gBtnY; width: parent.width - 32; height: win.gBtnH; radius: 14
                border.width: 3; border.color: "black"; color: win.gestureSheet ? "black" : "white"
                Canvas {  // narrow: one ringed dot, like a touch point, instead of the words
                    id: fingerIcon
                    visible: win.narrow
                    anchors.centerIn: parent; width: 56; height: 56
                    property bool inv: win.gestureSheet
                    onInvChanged: requestPaint()
                    onPaint: {
                        var c = getContext("2d"), fg = inv ? "white" : "black"
                        c.reset(); c.lineWidth = 4; c.strokeStyle = fg; c.fillStyle = fg
                        c.beginPath(); c.arc(28, 28, 20, 0, 2 * Math.PI, false); c.stroke()
                        c.beginPath(); c.arc(28, 28, 8, 0, 2 * Math.PI, false); c.fill()
                    }
                }
                Text { anchors.centerIn: parent; width: parent.width - 20; horizontalAlignment: Text.AlignHCenter
                       visible: !win.narrow
                       text: "Finger gestures"; font.pixelSize: 24; font.bold: true; fontSizeMode: Text.HorizontalFit
                       minimumPixelSize: 14; color: win.gestureSheet ? "white" : "black" }
            }
            Item {  // front light: ten steps, black up to the level; the left end turns it off
                visible: panel.main && win.lightBar
                x: 16; y: win.lightY - 34; width: parent.width - 32; height: win.lightH + 34
                Text { x: 6; y: 0; font.pixelSize: 21; font.bold: true; color: "black"; visible: !win.narrow
                       text: win.lightPct > 0 ? "Light " + win.lightPct + "%" : "Light off" }
                Row {
                    y: 34; height: win.lightH; spacing: 4
                    Repeater {
                        model: 10
                        Rectangle {
                            width: (parent.parent.width - 36) / 10; height: win.lightH; radius: 6
                            border.width: 3; border.color: "black"
                            color: (index + 1) * 10 <= win.lightPct ? "black" : "white"
                        }
                    }
                }
            }
        }
        }

        // The corner tabs: one per kind of panel on a side, in a row from that corner. Black while its
        // panel is open. Shapes from plain rectangles, so they stay crisp on e-ink.
        Repeater {
          model: [["left", "keys"], ["left", "mask"], ["left", "trace"], ["right", "keys"], ["right", "mask"], ["right", "trace"]]
          Item {
            id: ctab
            readonly property string side: modelData[0]
            readonly property string kind: modelData[1]
            readonly property int slot: win.kinds(side).indexOf(kind)
            readonly property bool on: win.kindOpen(kind, side)
            readonly property color fg: on ? "white" : "black"
            visible: slot >= 0 && win.tabShown(kind, side)
            x: win.tabX(side, Math.max(0, slot)); y: 0
            width: win.tabS; height: win.tabS
            Rectangle {  // shortcuts (Ted): no box, the icon alone, like the mode tab
                visible: ctab.kind !== "keys"
                x: 6; y: 6; width: parent.width - 12; height: parent.height - 12; radius: 26
                color: ctab.on ? "black" : "white"; border.width: 3; border.color: "black"
            }
            Repeater {  // shortcuts: four keys, thin outlines; filled while the panel is open
                model: ctab.kind === "keys" ? 4 : 0
                Rectangle { x: ctab.width / 2 - 19 + (index % 2) * 22; y: ctab.height / 2 - 19 + Math.floor(index / 2) * 22
                            width: 16; height: 16; radius: 3; color: ctab.on ? "black" : "white"
                            border.width: 2.4; border.color: "black" }
            }
            Rectangle {  // mask: a half-shaded square
                visible: ctab.kind === "mask"
                anchors.centerIn: parent; width: 38; height: 38; color: "transparent"
                border.width: 3; border.color: ctab.fg
                Rectangle { x: 3; y: 3; width: 16; height: 32; color: ctab.fg }
            }
            Rectangle {  // tracing image: a framed picture, a hill and a sun
                visible: ctab.kind === "trace"
                anchors.centerIn: parent; width: 44; height: 34; color: "transparent"
                border.width: 3; border.color: ctab.fg
                Repeater {
                    model: 8
                    Rectangle { x: 7 + (7 - index) * 1.5; y: 12 + index * 2; width: 3 + index * 3; height: 2; color: ctab.fg; antialiasing: false }
                }
                Rectangle { x: 30; y: 7; width: 7; height: 7; color: ctab.fg; antialiasing: false }
            }
          }
        }

        // Fingers: panel buttons, the fold tab and gestures. Mouse events are left alone, so the
        // pen never lands here.
        MultiPointTouchArea {
            anchors.fill: parent
            mouseEnabled: false
            maximumTouchPoints: 10
            onPressed: (pts) => {
                var changed = false
                win.gLastEv = Date.now()
                for (var i = 0; i < pts.length; i++) {
                    var t = pts[i], p = Qt.point(t.x, t.y)
                    console.warn("LOG:touch " + Math.round(t.x) + "," + Math.round(t.y) + " size " + Math.round(win.touchSize(t)))
                    if (win.modeDown(t.pointId, p, win.touchSize(t))) {  // the mode tab: it switches when a clean tap lifts
                        var tbm = win.touchBtn; tbm[t.pointId] = -1; win.touchBtn = tbm
                        continue
                    }
                    if (win.gestureSheet && !win.inPanel(p)) {  // a tap closes the sheet and does nothing else
                        win.gestureSheet = false
                        var tbx = win.touchBtn; tbx[t.pointId] = -1; win.touchBtn = tbx
                        continue
                    }
                    var sk = win.scrollKeyAt(p)
                    if (sk !== "") {  // narrow: a drag scrolls, a tap presses when the finger lifts
                        var tbd = win.touchBtn; tbd[t.pointId] = -7; win.touchBtn = tbd
                        var dd = win.drags
                        dd[t.pointId] = {key: sk, y0: t.y, s0: win.scrollOf(sk), p: p, moved: false, pressed: false, btn: -1}
                        win.drags = dd
                        dragHold.restart()
                        continue
                    }
                    var u = win.uiAt(p)
                    if (u && u.k !== "keys") {  // a mask or image tile, or their tab: done at once, the finger does nothing more
                        var tbs = win.touchBtn; tbs[t.pointId] = -1; win.touchBtn = tbs
                        win.stripTouch(u, p)
                        continue
                    }
                    if (win.inPanel(p)) {  // the panel answers even with the pen hovering: the other hand taps it
                        var tb = win.touchBtn; tb[t.pointId] = win.pressAt(p); win.touchBtn = tb
                        continue
                    }
                    if (win.palmCheck(t)) { changed = true; continue }
                    var g = win.gPts; g[t.pointId] = {x: t.x, y: t.y}; win.gPts = g
                    var st = win.gStart; st[t.pointId] = {x: t.x, y: t.y}; win.gStart = st
                    changed = true
                }
                if (changed) { win.fingersChanged(); win.sendTouch() }
            }
            onUpdated: (pts) => {
                var g = win.gPts, moved = false, palm = false
                win.gLastEv = Date.now()
                for (var i = 0; i < pts.length; i++) {
                    var t = pts[i]
                    if (win.touchBtn[t.pointId] === -7) {  // narrow: scrolling a panel
                        var dg = win.drags[t.pointId]
                        if (dg && !dg.pressed) {
                            if (!dg.moved && Math.abs(t.y - dg.y0) > 16) dg.moved = true
                            if (dg.moved) win.setScroll(dg.key, dg.s0 - (t.y - dg.y0))
                        }
                        continue
                    }
                    if (win.touchBtn[t.pointId] === -5) {  // a finger sliding along the light bar
                        var lp = Qt.point(t.x, t.y)
                        if (win.lightHit(lp)) win.lightAt(lp)
                        continue
                    }
                    if (g[t.pointId] && win.palmCheck(t)) { palm = true; continue }
                    if (g[t.pointId]) { g[t.pointId] = {x: t.x, y: t.y}; moved = true }
                }
                if (palm) { win.fingersChanged(); win.sendTouch(); return }
                if (moved) { win.gPts = g; win.fingersMoved(); win.sendTouch() }
            }
            onReleased: (pts) => {
                var g = win.gPts, changed = false
                win.gLastEv = Date.now()
                for (var i = 0; i < pts.length; i++) {
                    var t = pts[i]
                    win.modeUp(t.pointId, Qt.point(t.x, t.y))
                    if (win.palms[t.pointId]) {
                        var pl = win.palms; delete pl[t.pointId]; win.palms = pl
                        if (Object.keys(g).length === 0) changed = true
                        continue
                    }
                    if (t.pointId in win.touchBtn) {
                        var tb = win.touchBtn
                        if (tb[t.pointId] === -7) {
                            var dr = win.drags, de = dr[t.pointId]
                            delete dr[t.pointId]; win.drags = dr
                            if (de && de.pressed) { if (de.btn >= 0) win.releaseBtn(de.btn, false) }
                            else if (de && !de.moved) {
                                if (de.key === "mask" || de.key === "trace") win.stripTouch(win.uiAt(de.p), de.p)
                                else { var bi = win.pressAt(de.p); if (bi >= 0) win.releaseBtn(bi, false) }
                            }
                        }
                        if (tb[t.pointId] >= 0) win.releaseBtn(tb[t.pointId], false)
                        delete tb[t.pointId]; win.touchBtn = tb
                        continue
                    }
                    if (g[t.pointId]) {
                        if (win.gMode === "three") win.fingersUp()
                        delete g[t.pointId]; changed = true
                    }
                }
                if (changed) { win.gPts = g; win.fingersChanged(); win.sendTouch() }
            }
            onCanceled: (pts) => { win.modeCancel(); win.drags = ({}); win.endGesture(); win.gPts = ({}); win.palms = ({}); win.fingersChanged(); win.sendTouch(); win.pressing = -1 }
        }

        Repeater {  // 9 calibration crosshairs, reading order, 10% inset (matches the PDF sheet)
            model: win.mode === "targets" ? 9 : 0
            Item {
                property real u: [0.1, 0.5, 0.9][index % 3]
                property real v: [0.1, 0.5, 0.9][Math.floor(index / 3)]
                property bool hot: win.nextTarget === index + 1
                x: u * view.width; y: v * view.height
                Rectangle { x: -40; y: -1.5; width: 80; height: 3; color: "black" }
                Rectangle { x: -1.5; y: -40; width: 3; height: 80; color: "black" }
                Rectangle { x: -14; y: -14; width: 28; height: 28; color: "transparent"; border.width: 2; border.color: "black" }
                Rectangle { visible: hot; x: -34; y: -34; width: 68; height: 68; radius: 34
                            color: "transparent"; border.width: 6; border.color: "black" }
                Text { x: 22; y: v > 0.6 ? -60 : 22; text: index + 1; font.pixelSize: hot ? 44 : 30; font.bold: hot }
            }
        }

        Text {
            visible: win.mode === "targets"
            anchors.centerIn: parent; anchors.verticalCenterOffset: view.height * 0.2
            horizontalAlignment: Text.AlignHCenter
            font.pixelSize: 34
            text: win.nextTarget > 0 ? "Tap the centre of crosshair " + win.nextTarget : "Calibration targets"
        }

        // ------------------------------------------------ keyboard / touchpad screens (input modes)
        Item {
          id: imFrame
          width: win.fw; height: win.fh
          anchors.centerIn: parent
          rotation: win.kbTurned ? 90 : 0
          Item {
            id: kbScreen
            visible: win.imodeOn
            anchors.fill: parent
            Rectangle { anchors.fill: parent; color: "white" }
            Repeater {  // the shortcut row
                model: win.imodeOn ? win.kbRow() : []
                Rectangle {
                    property real cw: (win.fw - 2 * win.kbM) / Math.max(1, win.kbRow().length)
                    property bool cand: win.swipeCands.length > 0
                    property bool on: cand ? index === 0 : win.kbHi && !!win.kbDown["t" + index]
                    x: win.kbM + index * cw + 5; y: win.kb.rowY + 5; width: cw - 10; height: win.kbRowH - 10; radius: 14
                    color: on ? "black" : "white"; border.color: "black"; border.width: 3; antialiasing: false
                    Text { anchors.centerIn: parent; width: parent.width - 12; horizontalAlignment: Text.AlignHCenter
                           elide: Text.ElideRight; text: parent.cand ? modelData : win.kbTopText(modelData); color: parent.on ? "white" : "black"
                           // a title takes up to three lines, smaller the more text there is
                           wrapMode: parent.cand ? Text.NoWrap : Text.Wrap; maximumLineCount: parent.cand ? 1 : 3
                           // (set from handlers, not a binding: fitSize measures with a shared item)
                           property real fs: 28
                           function refit() { fs = win.fitSize(text, width, parent.height - 8, parent.cw < 100 ? 25 : parent.cw < 120 ? 28 : 34, 15, false) }
                           onTextChanged: refit(); onWidthChanged: refit(); Component.onCompleted: refit()
                           font.pixelSize: parent.cand ? 44 : fs }
                }
            }
            Repeater {  // the keys
                model: win.kb.keys
                Rectangle {
                    property var k: modelData
                    property bool on: win.kbModOn(k.n) || (k.n === "capslock" && win.kbCaps) || (win.kbHi && !!win.kbDown[index])
                    x: k.x + 5; y: k.y + 5; width: k.w - 10; height: k.h - 10; radius: 14
                    color: on ? "black" : "white"; border.color: "black"; border.width: 3; antialiasing: false
                    Text { anchors.centerIn: parent; text: parent.k.t; color: parent.on ? "white" : "black"
                           font.pixelSize: parent.k.t.length > 2 ? 36 : (parent.height < 100 ? 38 : 48) }
                    Text { visible: parent.k.up !== ""; x: 14; y: 8; text: parent.k.up; font.pixelSize: 28
                           color: parent.on ? "white" : "black" }
                }
            }
            Item {  // the pad and its two mouse buttons: one outline, a line over the buttons and one
                    // between them (Ted). The finger needs no mark: the PC's cursor moves.
                id: padBox
                property var d: win.kb.pad
                property real cut: d ? d.h - 5 : 0     // where the button strip starts, from the outline's top
                visible: d !== null
                x: d ? d.x + 5 : 0; y: d ? d.y + 5 : 0
                width: d ? d.w - 10 : 0; height: d ? d.h + win.kbPadBtnH - 10 : 0
                Rectangle { anchors.fill: parent; radius: 22; color: "white"; border.color: "black"; border.width: 3; antialiasing: false }
                Rectangle { x: 0; y: padBox.cut - 1; width: padBox.width; height: 3; color: "black"; antialiasing: false }
                Rectangle { x: Math.round(padBox.width / 2) - 1; y: padBox.cut; width: 3; height: padBox.height - padBox.cut; color: "black"; antialiasing: false }
                Repeater {  // a held button, when key highlight is on
                    model: ["left", "right"]
                    Rectangle {
                        visible: win.kbHi && !!win.padBtn[modelData]
                        x: index * padBox.width / 2 + 11; y: padBox.cut + 11
                        width: padBox.width / 2 - 22; height: padBox.height - padBox.cut - 22
                        radius: 12; color: "black"; antialiasing: false
                    }
                }
            }
            Repeater {  // stickers beside the pad
                model: ["left", "right"]
                Image {
                    property var r: modelData === "left" ? win.kb.sl : win.kb.sr
                    visible: r !== null && !!win.stickers[modelData]
                    property real k: Math.max(0.2, Math.min(2, Number(win.stickerScale[modelData] || 1)))
                    x: r ? r.x + r.w * (1 - k) / 2 : 0; y: r ? r.y + r.h * (1 - k) / 2 : 0
                    width: r ? r.w * k : 0; height: r ? r.h * k : 0
                    source: win.stickers[modelData] ? "file://" + win.stickers[modelData] : ""
                    // its own e-paper area in Content mode, so the colours stay as the Content pass drew them
                    property var mi: win.stickerModeItems.length > index ? win.stickerModeItems[index] : null
                    function fitMode() {
                        if (!mi) return
                        mi.parent = this
                        mi.x = 0; mi.y = 0
                        mi.width = visible ? width : 0; mi.height = visible ? height : 0
                    }
                    onMiChanged: fitMode()
                    onVisibleChanged: fitMode()
                    onWidthChanged: fitMode()
                    onHeightChanged: fitMode()
                    fillMode: Image.PreserveAspectFit; smooth: true; cache: false; asynchronous: false
                }
            }
            MultiPointTouchArea {
                anchors.fill: parent
                enabled: win.imodeOn
                mouseEnabled: false
                maximumTouchPoints: 10
                onPressed: (pts) => {
                    for (var i = 0; i < pts.length; i++) {
                        var t = pts[i], p = Qt.point(t.x, t.y)
                        if (win.modeDown(t.pointId, p, win.touchSize(t))) { var x = win.kbTouch; x[t.pointId] = {}; win.kbTouch = x; continue }
                        win.kbPress(t.pointId, p, win.touchSize(t), false)
                    }
                }
                onUpdated: (pts) => { for (var i = 0; i < pts.length; i++) win.kbMove(pts[i].pointId, Qt.point(pts[i].x, pts[i].y)) }
                onReleased: (pts) => {
                    for (var i = 0; i < pts.length; i++) {
                        var rp = Qt.point(pts[i].x, pts[i].y)
                        win.kbRelease(pts[i].pointId, rp)      // first: its key state belongs to the screen it went down on
                        win.modeUp(pts[i].pointId, rp)
                    }
                }
                onCanceled: (pts) => { win.modeCancel(); win.kbReset() }
            }
        }

        // ------------------------------------------------ hybrid's bottom corners: media keys, key-highlight toggle
        Repeater {
            model: win.imodeOn ? win.kbBar.concat(win.hwFeature ? ["hilite", "swipe", "ink", "write"] : ["hilite", "swipe", "ink"]) : []
            Canvas {
                property string n: modelData
                property bool hi: n === "swipe" ? win.kbSwipe : n === "ink" ? win.kbInk : n === "write" ? win.kbWrite : win.kbHi
                onHiChanged: requestPaint()
                x: n === "hilite" ? win.fw - 2 * win.tabS : n === "swipe" ? win.fw - 3 * win.tabS : n === "ink" ? win.fw - 4 * win.tabS
                   : n === "write" ? win.fw - 5 * win.tabS : 0
                y: index < win.kbBar.length ? win.kbMediaY() + index * win.tabS : win.fh - win.tabS
                width: win.tabS; height: win.tabS
                onPaint: win.drawBarIcon(getContext("2d"), n, width / 2, height / 2, hi)
            }
        }
        // ------------------------------------------------ hybrid's front light: an arc gauge on the right edge, shown while swiping
        Canvas {
            id: lightGauge
            property var r: win.kbLightRect()
            property int lv: win.lightPct
            visible: win.imodeOn && win.lightBar && win.lightShown && r !== null
            // wide enough for the curve and band (may reach left of the touch strip)
            // landscape: centred between the keyboard's last row and the bottom edge (Ted's drawing)
            property real gTop: win.fw > win.fh ? win.kb.ky + 5 * win.kb.rh : (r ? r.y : 0)
            x: win.fw - width; y: gTop; width: Math.max(win.tabS, win.lightBulge + win.lightThick + 8)
            height: win.fw > win.fh ? win.fh - gTop : (r ? r.h : 0)
            onLvChanged: requestPaint()
            onWidthChanged: requestPaint()
            onVisibleChanged: requestPaint()
            onPaint: {
                var c = getContext("2d")
                c.clearRect(0, 0, width, height)
                // an arc of a circle whose centre lies beyond the right edge: it bulges in from the edge
                // its ends run into the right edge, so the band hugs the side (Ted's drawing)
                var bulge = win.lightBulge, chord = Math.min(win.lightSpan, height - 40), R = (chord * chord / 4 + bulge * bulge) / (2 * bulge)
                var cx = width - bulge + R, cy = height / 2, th = Math.asin(chord / 2 / R)
                var n = 10, step = 2 * th / n, gap = 0.012, on = Math.round(Math.max(0, lv) / 10)
                c.lineCap = "butt"
                for (var i = 0; i < n; i++) {   // i = 0 at the bottom
                    var a0 = Math.PI - th + i * step + gap, a1 = Math.PI - th + (i + 1) * step - gap
                    c.beginPath(); c.arc(cx, cy, R, a0, a1, false)
                    c.lineWidth = win.lightThick; c.strokeStyle = "black"; c.stroke()
                    if (i >= on) {   // an empty section: outline only
                        c.beginPath(); c.arc(cx, cy, R, a0 + 0.004, a1 - 0.004, false)
                        c.lineWidth = win.lightThick - 6; c.strokeStyle = "white"; c.stroke()
                    }
                }
            }
        }

        // ------------------------------------------------ the mode tab: bottom right, a line icon only
        Item {
            visible: win.modeTabShown()
            x: win.fw - win.tabS; y: win.fh - win.tabS; width: win.tabS; height: win.tabS
            Canvas {
                anchors.fill: parent
                property string m: win.imode
                onMChanged: requestPaint()
                // shows the mode a tap switches TO (Ted, 2026-12-07): keyboard in Tablet mode, pen in Hybrid
                onPaint: win.drawModeIcon(getContext("2d"), m === "hybrid" ? "tablet" : "hybrid", width / 2, height / 2, "black")
            }
        }
        // ------------------------------------------------ a short message at the bottom edge
        Rectangle {
            visible: win.pillText !== "" && win.mode === "ink"
            z: 900
            width: Math.min(win.fw - 2 * win.tabS - 40, pillLabel.implicitWidth + 64); height: 68; radius: 34
            x: (win.fw - width) / 2; y: win.fh - height - 12
            color: "white"; border.color: "black"; border.width: 3; antialiasing: false
            Text { id: pillLabel; anchors.centerIn: parent; width: Math.min(implicitWidth, parent.width - 48)
                   text: win.pillText; font.pixelSize: 26; font.bold: true; color: "black"
                   horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight }
        }
        }  // imFrame

        Text {
            visible: !win.panelOn
            x: 30; y: 20
            font.pixelSize: 26; color: "black"
            text: win.status + "    (power button: back to notebooks)"
        }
    }
}
)QML";
