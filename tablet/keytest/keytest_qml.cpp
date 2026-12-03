// QML for the keyboard feel test (see keytest.cpp). Landscape view 2160 x 1620.
extern const char *KT_QML;
const char *KT_QML = R"QML(
import QtQuick

Window {
    id: win
    width: Screen.width
    height: Screen.height
    visible: true
    color: "white"
    property var modeItem: null
    property int modePen: -1
    property int modeUI: -1
    property int modeAnim: -1
    property int modeContent: -1
    property int modeMono: -1
    property string fb: "Mono"          // e-paper mode for the whole screen
    property bool hl: false            // highlight keys while pressed
    property string lay: "K2"
    property int rot: ktRot
    property string typed: ""
    property bool shiftOnce: false
    property bool caps: false
    property var down: ({})           // key index -> true while a finger holds it
    property var fingers: ({})        // pointId -> {k: key index or -1, palm: bool}
    property var padPt: null
    property real evT: 0
    property string evWhat: ""
    property int nTyped: 0
    property real firstT: 0

    onModeItemChanged: applyMode()
    onFbChanged: applyMode()
    function applyMode() {
        if (!modeItem) return
        var m = {"UI": modeUI, "Anim": modeAnim, "Content": modeContent, "Mono": modeMono, "Pen": modePen}[fb]
        if (m >= 0) { modeItem.mode = m; console.log("kt: feedback " + fb + " (mode " + m + ")") }
    }
    function mark(what) { evT = Date.now(); evWhat = what }
    function swapped() {
        if (evT > 0) { console.log("kt: frame " + (Date.now() - evT) + " ms after " + evWhat + " [" + fb + (hl ? "" : ", no highlight") + ", " + lay + "]"); evT = 0 }
    }

    // ---- layout: one array of keys; kind: k (types), mod, fn (shortcut / control row), pad
    readonly property var rows: [
        [["`","~"],["1","!"],["2","@"],["3","#"],["4","$"],["5","%"],["6","^"],["7","&"],["8","*"],["9","("],["0",")"],["-","_"],["=","+"],["Bksp","",2]],
        [["Tab","",1.5],["q"],["w"],["e"],["r"],["t"],["y"],["u"],["i"],["o"],["p"],["[","{"],["]","}"],["\\","|",1.5]],
        [["Caps","",1.75],["a"],["s"],["d"],["f"],["g"],["h"],["j"],["k"],["l"],[";",":"],["'","\""],["Enter","",2.25]],
        [["Shift","",2.25],["z"],["x"],["c"],["v"],["b"],["n"],["m"],[",","<"],[".",">"],["/","?"],["Shift","",2.75]],
        [["Ctrl","",1.5],["Win","",1.25],["Alt","",1.25],["Space","",5.5],["Alt","",1.25],["Ctrl","",1.25],["←"],["↑↓"],["→"]]]
    readonly property var shortcutsRow: ["Esc","Undo","Redo","Brush","Eraser","[","]","Fit","Save","Hand"]
    property var keys: build(lay, rot)
    function build(l, rotNow) {
        var out = [], W = rot % 2 ? 2160 : 1620, H = rot % 2 ? 1620 : 2160, M = 20
        // control row
        var ctl = ["UI","Anim","Mono","Highlight","K1","K2","Portrait","Clear","Exit"]
        var cw = (W - 2 * M) / ctl.length
        for (var i = 0; i < ctl.length; i++) out.push({x: M + i * cw, y: M, w: cw, h: 100, t: ctl[i], kind: "ctl"})
        // shortcut row
        var sw = (W - 2 * M) / shortcutsRow.length
        for (var j = 0; j < shortcutsRow.length; j++) out.push({x: M + j * sw, y: 290, w: sw, h: 120, t: shortcutsRow[j], kind: "fn"})
        var kx, ky, kw, rh, pad, u
        if (rot % 2 === 0) {  // portrait: pad in the middle, keyboard at the bottom near the hands
            kw = W - 2 * M; u = kw / 15; rh = Math.round(u * 1.1); kx = M; ky = H - M - 5 * rh
            pad = {x: M + 120, y: 430, w: W - 2 * M - 240, h: ky - M - 430}
        } else if (l === "K1") { var pw = 420; kw = W - pw - 3 * M; u = kw / 15; rh = 150; kx = M; ky = H - M - 5 * rh; pad = {x: 2 * M + kw, y: 430, w: pw, h: H - M - 430} }
        else { kw = W - 2 * M; u = kw / 15; rh = 141; kx = M; ky = 430; pad = {x: W / 2 - 450, y: ky + 5 * rh + M, w: 900, h: H - M - (ky + 5 * rh + M)} }
        for (var r = 0; r < rows.length; r++) {
            var x = kx
            for (var c = 0; c < rows[r].length; c++) {
                var d = rows[r][c], s = d[2] || 1
                var single = d[0].length === 1
                out.push({x: x, y: ky + r * rh, w: s * u, h: rh, t: d[0], up: d[1] || "", kind: (["Shift","Ctrl","Alt","Win","Caps"].indexOf(d[0]) >= 0) ? "mod" : "k"})
                x += s * u
            }
        }
        pad.t = ""; pad.kind = "pad"
        out.push(pad)
        console.log("kt: layout " + (rot % 2 ? l : "portrait") + " key pitch " + (u * 239.8 / 2160).toFixed(1) + " mm, row " + (rh * 239.8 / 2160).toFixed(1) + " mm")
        return out
    }
    function keyAt(p) {
        for (var i = 0; i < keys.length; i++) {
            var k = keys[i]
            if (p.x >= k.x && p.x < k.x + k.w && p.y >= k.y && p.y < k.y + k.h) return i
        }
        return -1
    }
    function setDown(i, on) { var d = down; if (on) d[i] = true; else delete d[i]; down = d }
    function shiftHeld() {
        for (var id in fingers) { var f = fingers[id]; if (f.k >= 0 && keys[f.k].t === "Shift") return true }
        return false
    }
    function fire(i) {
        var k = keys[i]
        if (k.kind === "ctl") {
            if (k.t === "Exit") { console.log("kt: exit tapped, " + nTyped + " keys typed"); Qt.quit(); return }
            if (k.t === "Clear") { typed = ""; mark("Clear"); return }
            if (k.t === "Highlight") { hl = !hl; mark("highlight toggle"); return }
            if (k.t === "K1" || k.t === "K2") { lay = k.t; rot = 3; mark("layout " + k.t); return }
            if (k.t === "Portrait") { rot = 0; mark("layout portrait"); return }
            fb = k.t; mark("feedback " + k.t); return
        }
        if (k.kind === "fn") { typed = (typed + " [" + k.t + "] ").slice(-90); mark("shortcut " + k.t); return }
        if (k.kind === "mod") {
            if (k.t === "Caps") caps = !caps
            else if (k.t === "Shift") shiftOnce = !shiftOnce
            mark(k.t); return
        }
        var t = k.t, sh = shiftOnce || shiftHeld()
        if (t === "Bksp") typed = typed.slice(0, -1)
        else if (t === "Space") typed += " "
        else if (t === "Enter") typed += " ↵ "
        else if (t === "Tab") typed += "    "
        else if (t.length === 1) {
            var ch = sh && k.up ? k.up : t
            if (/[a-z]/.test(t) && (sh !== caps)) ch = t.toUpperCase()
            typed += ch
        }
        typed = typed.slice(-90)
        if (shiftOnce && t !== "Shift") shiftOnce = false
        nTyped++
        if (firstT === 0) firstT = Date.now()
        if (nTyped % 25 === 0) console.log("kt: " + nTyped + " keys, " + Math.round(nTyped * 60000 / (Date.now() - firstT)) + " per minute")
        mark("key " + t)
    }
    Timer {  // hold to repeat: Backspace, arrows, Space
        id: rep; interval: 400; repeat: true
        property int k: -1
        onTriggered: { interval = 70; if (k >= 0) fire(k) }
    }

    Item {
        id: view
        width: win.rot % 2 ? win.height : win.width
        height: win.rot % 2 ? win.width : win.height
        anchors.centerIn: parent
        rotation: win.rot * 90

        Item { objectName: "ink"; anchors.fill: parent }

        Rectangle {  // typed line
            x: 20; y: 140; width: view.width - 40; height: 130; color: "white"; border.color: "black"; border.width: 3; radius: 12
            Text { anchors.fill: parent; anchors.margins: 24; verticalAlignment: Text.AlignVCenter; elide: Text.ElideLeft
                   font.pixelSize: 58; font.family: "Noto Sans"; text: win.typed + "|"; color: "black" }
        }
        Repeater {
            model: win.keys
            Rectangle {
                property var k: modelData
                property bool on: (win.hl && win.down[index] === true) || (k.kind === "ctl" && (k.t === win.fb || (win.rot % 2 ? k.t === win.lay : k.t === "Portrait") || (k.t === "Highlight" && win.hl)))
                                  || (k.t === "Caps" && win.caps) || (k.t === "Shift" && win.shiftOnce)
                x: k.x + 5; y: k.y + 5; width: k.w - 10; height: k.h - 10; radius: 14
                color: on ? "black" : "white"; border.color: "black"; border.width: 3
                antialiasing: false
                Text { anchors.centerIn: parent; text: k.t; color: parent.on ? "white" : "black"
                       font.pixelSize: k.t.length > 2 ? 38 : 50; font.family: "Noto Sans" }
                Text { visible: k.up !== undefined && k.up !== "" && k.t.length === 1 && !/[a-z]/.test(k.t)
                       x: 14; y: 8; text: k.up || ""; font.pixelSize: 30; color: parent.on ? "white" : "black" }
            }
        }
        Rectangle {  // finger on the pad
            visible: win.padPt !== null
            x: win.padPt ? win.padPt.x - 30 : 0; y: win.padPt ? win.padPt.y - 30 : 0
            width: 60; height: 60; radius: 30; color: "black"; antialiasing: false
        }

        MultiPointTouchArea {
            anchors.fill: parent
            mouseEnabled: true      // the pen can tap keys too
            maximumTouchPoints: 10
            function size(t) { var d = t.ellipseDiameters; return d ? Math.max(d.width, d.height) : 0 }
            onPressed: (pts) => {
                var f = win.fingers
                for (var i = 0; i < pts.length; i++) {
                    var t = pts[i], p = Qt.point(t.x, t.y)
                    if (size(t) > 20) { f[t.pointId] = {k: -1, palm: true}; console.log("kt: palm " + Math.round(size(t))); continue }
                    var k = win.keyAt(p)
                    f[t.pointId] = {k: k, palm: false, x0: t.x, y0: t.y}
                    if (k < 0) continue
                    if (win.keys[k].kind === "pad") { win.padPt = p; win.mark("pad down"); continue }
                    win.setDown(k, true)
                    win.mark("press " + win.keys[k].t)
                    var tt = win.keys[k].t
                    if (["Bksp","Space","←","→","↑↓"].indexOf(tt) >= 0) { rep.k = k; rep.interval = 400; rep.restart() }
                }
                win.fingers = f
            }
            onUpdated: (pts) => {
                for (var i = 0; i < pts.length; i++) {
                    var t = pts[i], f = win.fingers[t.pointId]
                    if (!f) continue
                    if (f.k >= 0 && win.keys[f.k].kind === "pad" && !f.palm) { win.padPt = Qt.point(t.x, t.y); win.mark("pad move") }
                }
            }
            onReleased: (pts) => {
                var f = win.fingers
                for (var i = 0; i < pts.length; i++) {
                    var t = pts[i], g = f[t.pointId]
                    delete f[t.pointId]
                    if (!g || g.palm || g.k < 0) continue
                    if (rep.k === g.k) { var repeated = rep.interval < 400; rep.stop(); rep.k = -1; if (repeated) { win.setDown(g.k, false); continue } }
                    if (win.keys[g.k].kind === "pad") { win.padPt = null; win.mark("pad up"); continue }
                    win.setDown(g.k, false)
                    // fires on lift, on the key it went down on, unless it slid well off it
                    var k = win.keys[g.k]
                    if (t.x > k.x - 30 && t.x < k.x + k.w + 30 && t.y > k.y - 30 && t.y < k.y + k.h + 30) win.fire(g.k)
                }
                win.fingers = f
            }
            onCanceled: (pts) => { win.fingers = ({}); win.down = ({}); win.padPt = null; rep.stop() }
        }
    }
}
)QML";
