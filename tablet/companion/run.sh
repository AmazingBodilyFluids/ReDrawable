#!/bin/sh
# Runs the companion with the screen taken over, and ALWAYS gives it back to xochitl:
# on normal exit, crash, SIGTERM, or the SSH session dropping (SIGHUP).
# Pattern and the wakelock lesson from github.com/MaximeRivest/quill (scripts/takeover.sh, MIT).
DIR=$(cd "$(dirname "$0")" && pwd)
LOCK=/tmp/rmpp-companion.lock
LOG="$DIR/last.log"
# One session at a time. A second takeover while one runs is what made xochitl abort with
# "Failed to lock epframebuffer"; mkdir is atomic, so it doubles as the lock.
if ! mkdir "$LOCK" 2>/dev/null; then
    OLD=$(cat "$LOCK/pid" 2>/dev/null)
    if [ -n "$OLD" ] && kill -0 "$OLD" 2>/dev/null; then
        # "ending": the old session is already in restore(), handing the screen back (the cable
        # went into a Wi-Fi session, or Connect came right after Disconnect). Wait for it.
        # "quiet" is set by the app once its PC has been silent for a minute on Wi-Fi (asleep,
        # crashed, out of range). Such a session is ended here and this one waits for its
        # restore(), so it starts exactly as it would after an ordinary disconnect.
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
    else
        rm -rf "$LOCK"; mkdir "$LOCK" || exit 3
    fi
fi
echo $$ > "$LOCK/pid"
# The PC may turn the front light to full (light-pad mode); this is what to put back.
FL=/sys/class/backlight/rm_frontlight
cat "$FL/brightness" > "$LOCK/light" 2>/dev/null
# bl_power 0 = lit, 4 = powered down. The notebook app powers the light down when its own light
# setting is off, and a brightness change does nothing until it is powered up again.
cat "$FL/bl_power" > "$LOCK/bl_power" 2>/dev/null
restore() {
    trap - EXIT INT TERM HUP
    : > "$LOCK/ending" 2>/dev/null   # a session that starts now waits for this one instead of giving up
    # $APP is the tee at the end of the pipe, so stop the app itself by name too.
    [ -n "$APP" ] && { pkill -x rmpp-companion 2>/dev/null || killall rmpp-companion 2>/dev/null; wait "$APP" 2>/dev/null; }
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
    rm -rf "$LOCK"
    echo "companion: screen returned to xochitl"
}
trap restore EXIT INT TERM HUP
# The app takes commands on stdin and quits on EOF. A background job in a non-interactive
# shell gets /dev/null as stdin, so keep the SSH stdin on fd 3 and hand it over explicitly.
exec 3<&0
# xochitl normally holds a wakelock; without one the tablet can autosleep mid-session and the
# resume path starts a second display engine on top of ours.
{ echo rmpp-companion > /sys/power/wake_lock; } 2>/dev/null
systemctl stop xochitl
rm -f /tmp/epframebuffer.lock
sleep 1
echo "companion: starting $(date)" > "$LOG"
# The rM1 / rM2 touch panels are mounted turned against the screen; reMarkable's Qt guide
# (developer.remarkable.com/documentation/qt_epaper) gives these settings. The Paper Pro needs none;
# the Paper Pro Move ("reMarkable Chiappa") is taken to lie like it (measured by others, not by us).
case "$(cat /sys/devices/soc0/machine 2>/dev/null)" in
    "reMarkable 2.0") export QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS="${QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS:-rotate=180:invertx}" ;;
    "reMarkable 1.0"|"reMarkable Prototype 1") export QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS="${QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS:-rotate=180}" ;;
esac
# PATIENT=1 (Wi-Fi): the PC sends no pings, so no stretch of silence on a stalled link ends the
# session. This loop passes the PC's lines through whole and gives the app its ping every second
# itself; EOF from the PC still ends it. Wi-Fi power saving, which stalls the link for seconds,
# is off until restore() puts it back.
feed() {
    part=
    while :; do
        if IFS= read -r -t 1 l <&3; then printf '%s\n' "$part$l"; part=
        elif [ $? -gt 128 ]; then part="$part$l"; echo ping
        else break; fi
    done
}
if [ -n "$PATIENT" ]; then
    iw dev wlan0 get power_save 2>/dev/null | sed -n 's/.*: //p' > "$LOCK/power_save"
    iw dev wlan0 set power_save off 2>/dev/null
    feed | QT_QUICK_BACKEND=epaper "$DIR/rmpp-companion" -platform "${COMPANION_PLATFORM:-epaper}" "$@" 2>&1 | tee -a "$LOG" &
else
    QT_QUICK_BACKEND=epaper "$DIR/rmpp-companion" -platform "${COMPANION_PLATFORM:-epaper}" "$@" <&3 2>&1 | tee -a "$LOG" &
fi
APP=$!
wait "$APP"
echo "companion: app exited" | tee -a "$LOG"
