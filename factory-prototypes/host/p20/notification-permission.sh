#!/bin/sh
# OPERATOR STEP (P20, decision record 0113). Run by the operator, never by an automated suite or an agent.
#
# The scheduler tells you that a request waits with a macOS notification, posted through the system's own
# scripting tool (osascript). macOS shows such a notification under "Script Editor" and asks, the first time,
# whether to allow it. This script posts one test notification so that you can allow it once.
#
#   host/p20/notification-permission.sh --dry-run   show the command, post nothing
#   host/p20/notification-permission.sh             post the test notification
#
# If nothing appears: System Settings, Notifications, Script Editor, Allow Notifications.
. "$(dirname "$0")/common.sh"
[ "${1:-}" = "--dry-run" ] && DRY=1
[ "$(uname -s)" = "Darwin" ] || { say "This script is for macOS."; exit 2; }
run /usr/bin/osascript -e 'display notification "Factory: test 0000-0000 waits. Run: factory inbox" with title "Software factory"'
say "A notification titled \"Software factory\" should have appeared. It has no button and clicking it does nothing of the factory's."
say "What a real one says, and all it says: the kind of thing that waits, its short code, and the command to type."
