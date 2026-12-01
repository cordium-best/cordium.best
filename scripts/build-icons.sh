#!/bin/sh
set -eu
# Render the source SVG for browsers and connector clients that require PNG/ICO.
magick -background none -density 288 static/icon.svg -resize 192x192 static/icon-192.png
magick -background none -density 288 static/icon.svg -resize 180x180 static/apple-touch-icon.png
magick -background none -density 288 static/icon.svg -define icon:auto-resize=64,48,32,16 static/favicon.ico
