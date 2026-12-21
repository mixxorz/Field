# SPDX-License-Identifier: GPL-3.0-or-later

set -eu
trap 'osascript -e "display alert \"Field update failed. Reopen Field and retry.\""' EXIT
for i in $(seq 1 120); do kill -0 "$FIELD_PID" 2>/dev/null || break; sleep 1; done
if kill -0 "$FIELD_PID" 2>/dev/null; then exit 1; fi
test "$(/usr/bin/shasum -a 256 "$FIELD_PACKAGE" | cut -c1-64)" = "$FIELD_HASH"
stage=$(mktemp -d "$(dirname "$FIELD_APP")/.field.XXXXXX")
/usr/bin/ditto -x -k "$FIELD_PACKAGE" "$stage"
/usr/bin/codesign --verify --strict --deep "$stage/Field.app"
test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$stage/Field.app/Contents/Info.plist")" = audio.field.analyzer
mv "$FIELD_APP" "$stage/previous.app"
if ! mv "$stage/Field.app" "$FIELD_APP" || ! /usr/bin/open "$FIELD_APP"; then
    if test -e "$FIELD_APP"; then mv "$FIELD_APP" "$stage/failed.app"; fi
    mv "$stage/previous.app" "$FIELD_APP"
    exit 1
fi
trap - EXIT
