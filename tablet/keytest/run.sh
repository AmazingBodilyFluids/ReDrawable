#!/bin/sh
# Runs the keyboard feel test with the screen taken over, and always gives it back to xochitl.
# Same lock as the companion, so it never runs alongside ReDrawable's tablet screen.
DIR=$(cd "$(dirname "$0")" && pwd)
LOCK=/tmp/rmpp-companion.lock
if ! mkdir "$LOCK" 2>/dev/null; then
    OLD=$(cat "$LOCK/pid" 2>/dev/null)
    if [ -n "$OLD" ] && kill -0 "$OLD" 2>/dev/null; then
        echo "keytest: the ReDrawable tablet screen is running (pid $OLD); close ReDrawable first"
        exit 3
    fi
    rm -rf "$LOCK"; mkdir "$LOCK" || exit 3
fi
echo $$ > "$LOCK/pid"
restore() {
    trap - EXIT INT TERM HUP
    pkill -x keytest 2>/dev/null
    if ! systemctl is-active -q xochitl; then
        systemctl reset-failed xochitl 2>/dev/null
        systemctl start xochitl || { sleep 2; systemctl reset-failed xochitl; systemctl start xochitl; }
    fi
    { echo keytest > /sys/power/wake_unlock; } 2>/dev/null
    rm -rf "$LOCK"
    echo "keytest: screen returned to xochitl"
}
trap restore EXIT INT TERM HUP
{ echo keytest > /sys/power/wake_lock; } 2>/dev/null
systemctl stop xochitl
rm -f /tmp/epframebuffer.lock
sleep 1
QT_QUICK_BACKEND=epaper "$DIR/keytest" -platform epaper 2>&1 | tee "$DIR/keytest.log"
