#!/bin/sh
# Runs the companion with the screen taken over, and ALWAYS gives it back to xochitl:
# on normal exit, crash, SIGTERM, or the PC going away.
# Pattern and the wakelock lesson from github.com/MaximeRivest/quill (scripts/takeover.sh, MIT).
#
# Two parts, so that the PC can move between Wi-Fi and the cable without the notebook app
# coming back in between (Ted, 2026-12-06):
#   run.sh           what each SSH session from the PC runs. It starts the screen if none is up,
#                    or joins the one that is waiting for it, and then becomes the session relay
#                    (rmpp-companion --session): the PC's lines in, the screen's lines out.
#   run.sh --hold    the screen itself: xochitl stopped, the app running, xochitl back at the end.
#                    It runs apart from any SSH session (its own systemd unit where there is
#                    systemd-run), so a session ending does not take it along.
DIR=$(cd "$(dirname "$0")" && pwd)
LOCK=/tmp/rmpp-companion.lock
LOG="$DIR/last.log"
FL=/sys/class/backlight/rm_frontlight
UNIT=rmpp-companion-screen

restore() {
    trap - EXIT INT TERM
    : > "$LOCK/ending" 2>/dev/null   # a session that starts now waits for this one instead of giving up
    [ -n "$APP" ] && { kill "$APP" 2>/dev/null; wait "$APP" 2>/dev/null; }
    # The lock guarantees no other session owns the screen, so always leave xochitl running.
    if ! systemctl is-active -q xochitl; then
        # xochitl's unit has StartLimitBurst=4 per 10 min and OnFailure=emergency.target, so clear
        # the start counter before restarting it; repeated sessions must never trip that limit.
        systemctl reset-failed xochitl 2>/dev/null
        systemctl start xochitl || { sleep 2; systemctl reset-failed xochitl; systemctl start xochitl; }
    fi
    { echo rmpp-companion > /sys/power/wake_unlock; } 2>/dev/null
    [ -s "$LOCK/power_save" ] && iw dev wlan0 set power_save "$(cat "$LOCK/power_save")" 2>/dev/null
    [ -s "$LOCK/light" ] && cat "$LOCK/light" > "$FL/brightness" 2>/dev/null
    [ -s "$LOCK/bl_power" ] && cat "$LOCK/bl_power" > "$FL/bl_power" 2>/dev/null
    rm -f "$DIR"/trace.* "$DIR"/trace-* "$DIR"/tthumb-* "$DIR"/mask*.png "$DIR"/thumb*.png "$DIR"/sticker-*
    echo "companion: screen returned to xochitl"   # the session relay ends on this line
    rm -rf "$LOCK"
}

if [ "$1" = "--hold" ]; then
    exec >> "$LOG" 2>&1 < /dev/null
    echo $$ > "$LOCK/pid"
    # The PC may turn the front light to full (light-pad mode); this is what to put back.
    cat "$FL/brightness" > "$LOCK/light" 2>/dev/null
    # bl_power 0 = lit, 4 = powered down. The notebook app powers the light down when its own light
    # setting is off, and a brightness change does nothing until it is powered up again.
    cat "$FL/bl_power" > "$LOCK/bl_power" 2>/dev/null
    trap restore EXIT INT TERM
    trap '' HUP
    # xochitl normally holds a wakelock; without one the tablet can autosleep mid-session and the
    # resume path starts a second display engine on top of ours.
    { echo rmpp-companion > /sys/power/wake_lock; } 2>/dev/null
    systemctl stop xochitl
    rm -f /tmp/epframebuffer.lock
    sleep 1
    # The rM1 / rM2 touch panels are mounted turned against the screen; reMarkable's Qt guide
    # (developer.remarkable.com/documentation/qt_epaper) gives these settings. The Paper Pro needs none;
    # the Paper Pro Move ("reMarkable Chiappa") is taken to lie like it (measured by others, not by us).
    case "$(cat /sys/devices/soc0/machine 2>/dev/null)" in
        "reMarkable 2.0") export QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS="${QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS:-rotate=180:invertx}" ;;
        "reMarkable 1.0"|"reMarkable Prototype 1") export QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS="${QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS:-rotate=180}" ;;
    esac
    # Commands come from the FIFO the session relays write to; everything it prints goes to the log
    # they read from.
    QT_QUICK_BACKEND=epaper "$DIR/rmpp-companion" -platform "${COMPANION_PLATFORM:-epaper}" --fifo "$LOCK/in" &
    APP=$!
    wait "$APP"
    echo "companion: app exited"
    exit 0
fi

# ------------------------------------------------------------------------- one SSH session
# One screen at a time. A second takeover while one runs is what made xochitl abort with
# "Failed to lock epframebuffer"; mkdir is atomic, so it doubles as the lock.
JOIN=
if ! mkdir "$LOCK" 2>/dev/null; then
    OLD=$(cat "$LOCK/pid" 2>/dev/null)
    if [ -n "$OLD" ] && kill -0 "$OLD" 2>/dev/null; then
        # "open": the screen is waiting for its PC to come back over the other link (the cable
        # went in or out with Follow the cable). This session joins it; nothing restarts.
        # "ending": the old screen is already handing back to xochitl (Connect right after
        # Disconnect). Wait for it.
        # "quiet" is set by the app once its PC has been silent for a minute on Wi-Fi (asleep,
        # crashed, out of range). Such a screen is ended here and this session waits for its
        # restore(), so it starts exactly as it would after an ordinary disconnect.
        if [ -e "$LOCK/open" ] && [ ! -e "$LOCK/ending" ]; then
            JOIN=1
        else
            if [ -e "$LOCK/ending" ]; then
                echo "companion: waiting for the last session to hand the screen back (pid $OLD)"
            elif [ -e "$LOCK/quiet" ]; then
                echo "companion: ending a session whose PC went quiet (pid $OLD)"
                kill -TERM "$OLD" 2>/dev/null
            else
                echo "companion: already running (pid $OLD), not starting another"
                exit 3
            fi
            n=0
            while [ -d "$LOCK" ] && [ "$n" -lt 20 ]; do sleep 1; n=$((n + 1)); done
            if [ -d "$LOCK" ]; then
                echo "companion: the old session did not end, not starting another"
                exit 3
            fi
            mkdir "$LOCK" || exit 3
        fi
    else
        rm -rf "$LOCK"; mkdir "$LOCK" || exit 3
    fi
fi
# PATIENT=1 (Wi-Fi): the PC sends no pings, so no stretch of silence on a stalled link ends the
# session; the relay gives the app its ping every second itself. Wi-Fi power saving, which stalls
# the link for seconds, is off until restore() puts it back.
if [ -n "$PATIENT" ]; then
    [ -e "$LOCK/power_save" ] || iw dev wlan0 get power_save 2>/dev/null | sed -n 's/.*: //p' > "$LOCK/power_save"
    iw dev wlan0 set power_save off 2>/dev/null
fi
if [ -n "$JOIN" ]; then
    exec "$DIR/rmpp-companion" --session "$LOCK" "$LOG" --attach ${PATIENT:+--patient}
fi
echo $$ > "$LOCK/pid"   # until the screen writes its own: a second session in this instant finds the lock held
echo "companion: starting $(date)" > "$LOG"
# The screen must outlive this SSH session. Each SSH connection is a systemd unit of its own
# (dropbear@...), and what is left in it may be stopped with it, so the screen gets its own unit
# where systemd-run exists; otherwise it is put in the background with hang-ups ignored.
# It is given this session's environment, which is what the app has run with so far.
systemctl reset-failed "$UNIT" 2>/dev/null
set --
for v in HOME PATH USER LOGNAME SHELL LANG TZ COMPANION_PLATFORM COMPANION_NO_PENMODE QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS; do
    eval "x=\${$v-}"
    [ -n "$x" ] && set -- "$@" "--setenv=$v=$x"
done
if ! { command -v systemd-run >/dev/null 2>&1 &&
       systemd-run --quiet --collect --unit="$UNIT" "$@" sh "$DIR/run.sh" --hold 2>> "$LOG"; }; then
    echo "companion: no unit of its own (systemd-run), starting the screen in the background" >> "$LOG"
    ( trap '' HUP; exec sh "$DIR/run.sh" --hold ) < /dev/null > /dev/null 2>&1 &
fi
# The screen writes its own pid over ours as its first step. If it never does, say so and let go.
n=0
while [ "$(cat "$LOCK/pid" 2>/dev/null)" = "$$" ] && [ "$n" -lt 8 ]; do sleep 1; n=$((n + 1)); done
if [ "$(cat "$LOCK/pid" 2>/dev/null)" = "$$" ]; then
    echo "companion: the screen did not start"
    rm -rf "$LOCK"
    exit 4
fi
exec "$DIR/rmpp-companion" --session "$LOCK" "$LOG" ${PATIENT:+--patient}
