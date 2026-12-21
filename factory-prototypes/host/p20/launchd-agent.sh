#!/bin/sh
# OPERATOR STEP (P20, decision record 0109). Run by the operator, never by an automated suite or an agent.
#
# The design runs the scheduler as a launchd agent in your GUI session: it starts at login, restarts after a crash,
# can post notifications, and sleeps with the Mac. P20 runs the same entry point from a terminal for its
# measurements; this script is here so the design's form exists and can be tried. It holds no key and asks none.
#
#   host/p20/launchd-agent.sh --dry-run --home <factory home>     print the property list and the commands
#   host/p20/launchd-agent.sh --home <factory home>               write it to ~/Library/LaunchAgents and load it
#   host/p20/launchd-agent.sh --unload                            stop and remove it
. "$(dirname "$0")/common.sh"
LABEL="dev.factory.scheduler"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
HOME_DIR=""; UNLOAD=0
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY=1 ;;
        --home) HOME_DIR="$2"; shift ;;
        --unload) UNLOAD=1 ;;
        *) say "unknown argument: $1"; exit 64 ;;
    esac
    shift
done
if [ "$UNLOAD" -eq 1 ]; then
    run launchctl bootout "gui/$(id -u)/$LABEL"
    run rm -f "$PLIST"
    exit 0
fi
[ -n "$HOME_DIR" ] || { say "usage: $0 [--dry-run] --home <factory home> | --unload"; exit 64; }
BODY="<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">
<plist version=\"1.0\"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>LimitLoadToSessionType</key><string>Aqua</string>
  <key>ProgramArguments</key><array>
    <string>$(command -v uv || echo uv)</string><string>run</string><string>--project</string><string>$FACTORY</string>
    <string>python</string><string>-m</string><string>p20.cli</string><string>--home</string><string>$HOME_DIR</string><string>run</string>
  </array>
  <key>EnvironmentVariables</key><dict><key>PYTHONPATH</key><string>$P20_PATH</string></dict>
  <key>WorkingDirectory</key><string>$FACTORY</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME_DIR/scheduler.log</string>
  <key>StandardErrorPath</key><string>$HOME_DIR/scheduler.log</string>
</dict></plist>"
if [ "$DRY" -eq 1 ]; then
    say "$BODY"
    say "+ write that to $PLIST"
    say "+ launchctl bootstrap gui/$(id -u) $PLIST"
    exit 0
fi
printf '%s\n' "$BODY" > "$PLIST"
run launchctl bootstrap "gui/$(id -u)" "$PLIST"
