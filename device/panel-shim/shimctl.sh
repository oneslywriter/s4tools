#!/bin/sh
# shimctl.sh start|stop|status: restart the S-4 app with or without s4shim.so, changing nothing on disk.
#
# start  stops S4-service and the app the way the Launcher's factory entry does, then starts S4-service again
#        with /tmp/s4shim/bin first on its PATH, so its "S4" is the wrapper that preloads the shim.
# stop   the same with the normal PATH: the stock app, as after a reboot (which also undoes start).
# Both need the Launcher (/opt/launcher/apps/factory). Without it (a stock S-4, or after an OS update, which
# removes the Launcher) they stop nothing: the stock S30s4's environment for S4-service, and whether it writes
# /var/run/S4-service.pid, aren't recorded.
# Copy s4shim.so, S4 and this script to /tmp/s4shim first (a new s4shim.so under another name, then mv:
# never overwrite the one the app has loaded). The app restarts either way: an unsaved project
# is lost.
D=/tmp/s4shim
NORMAL=/sbin:/usr/sbin:/bin:/usr/bin

stop_service() {
    svc=$(cat /var/run/S4-service.pid 2>/dev/null)
    if [ -n "$svc" ]; then
        start-stop-daemon -K -q --retry INT/2/TERM/2/KILL/2 -p /var/run/S4-service.pid
    fi
    i=0
    while pidof S4 >/dev/null 2>&1 && [ $i -lt 50 ]; do sleep 0.2; i=$((i + 1)); done
    if pidof S4 >/dev/null 2>&1; then
        echo "the app is still running after 10 s: TERM"
        kill -TERM $(pidof S4) 2>/dev/null; sleep 3
        pidof S4 >/dev/null 2>&1 && { echo "KILL"; kill -KILL $(pidof S4) 2>/dev/null; sleep 1; }
    fi
    # the service tidies up for a moment after its app is gone; then give the display a moment, as the
    # stock scripts do
    i=0
    while [ -n "$svc" ] && [ -d /proc/$svc ] && [ $i -lt 50 ]; do sleep 0.2; i=$((i + 1)); done
    sleep 2
}

start_service() {   # $1: S4-service's PATH. The environment is the Launcher factory entry's.
    cd /opt/launcher/apps/factory || return 1
    # S4-service and the app inherit this shell's limits: clear a tool's memory cap and OOM setting (cap_memory)
    ulimit -v unlimited
    echo 0 >/proc/$$/oom_score_adj
    env -i USER=root HOME=/ TERM=vt102 SHELL=/bin/sh LAUNCHER_ROOT=/opt/launcher APP_ID=factory \
        APP_DIR=/opt/launcher/apps/factory APP_DATA=/opt/launcher/data/factory PATH="$1" \
        start-stop-daemon -b -S -m -p /var/run/S4-service.pid -x /usr/bin/S4-service || return 1
    # with -b it returns once it has forked, whether or not S4-service runs: look for it a moment later
    sleep 2
    p=$(cat /var/run/S4-service.pid 2>/dev/null)
    [ -n "$p" ] && [ -d /proc/$p ]
}

need_launcher() {   # before anything is stopped: without the Launcher, start_service can't start S4-service again
    [ -d /opt/launcher/apps/factory ] && return 0
    echo "no /opt/launcher/apps/factory: this needs the Launcher. Nothing was stopped"
    exit 1
}

start_failed() {
    echo "S4-service didn't start again, or quit at once (sh shimctl.sh status shows what runs); a reboot brings" \
        "the stock app back"
    exit 1
}

usb_audio() {
    # alsa_out (USB audio to a computer) can quit in the burst of xruns of the app's first half minute (seen
    # 2026-12-06: alive just after the restart, gone a minute later). Once the app's log has had no xrun for
    # 10 s, the stock script restarts it if it's gone. In the background, so this returns at once; $D/usb.log.
    setsid sh -c '
        i=0
        until jack_lsp 2>/dev/null | grep -q "^mix:out_10\$" || [ $i -ge 60 ]; do sleep 0.5; i=$((i + 1)); done
        n=-1; quiet=0; t=0
        while [ $quiet -lt 10 ] && [ $t -lt 120 ]; do
            m=$(grep -c xrun /tmp/torso/latest/torso.log 2>/dev/null)
            if [ "$m" = "$n" ]; then quiet=$((quiet + 1)); else quiet=0; n=$m; fi
            sleep 1; t=$((t + 1))
        done
        if pidof alsa_out >/dev/null 2>&1; then
            echo "alsa_out is running"
        else
            echo "alsa_out is gone: S4-jack-utils start"
            /usr/bin/S4-jack-utils start
        fi
    ' > $D/usb.log 2>&1 < /dev/null &
    echo "USB audio is checked once the app has settled: $D/usb.log"
}

case "$1" in
start)
    [ -f $D/s4shim.so ] && [ -f $D/S4 ] || { echo "copy s4shim.so and S4 to $D first"; exit 1; }
    need_launcher
    mkdir -p $D/bin && cp $D/S4 $D/bin/S4 && chmod 755 $D/bin/S4
    rm -f $D/off $D/started $D/retries
    stop_service
    start_service "$D/bin:$NORMAL" || start_failed
    echo "started with the shim"
    usb_audio
    ;;
stop)
    need_launcher
    stop_service
    start_service "$NORMAL" || start_failed
    echo "started without the shim"
    usb_audio
    ;;
status)
    p=$(cat /var/run/S4-service.pid 2>/dev/null)
    echo "S4-service ${p:-not running}: PATH=$(tr '\0' '\n' < /proc/$p/environ 2>/dev/null | sed -n 's/^PATH=//p')"
    a=$(pidof S4)
    n=$(grep -c s4shim /proc/$a/maps 2>/dev/null)
    echo "app ${a:-not running}: ${n:-0} shim mappings"
    if [ -e $D/off ]; then echo "$D/off is there: the wrapper starts the app without the shim"; fi
    ;;
*)
    echo "usage: $0 start|stop|status"; exit 2
    ;;
esac
