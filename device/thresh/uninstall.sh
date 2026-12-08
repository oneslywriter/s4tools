#!/bin/sh
# Removes s4tools threshold REC from the S-4. A run in progress is stopped first: it puts the track's input back
# and ends a take it started.
exec /opt/launcher/bin/launcher-pkg remove s4-thresh
