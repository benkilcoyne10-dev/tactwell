# Copies the page into out/ and fills in the feedback form's backend address and public key.
set -eu
rm -rf out && mkdir out
cp *.html *.png *.svg *.mp4 out/ 2>/dev/null || true
sed -i "s#__BACKEND_URL__#${AMPLIFY_BACKEND_URL:-}#g; s#__BACKEND_KEY__#${AMPLIFY_BACKEND_PUBLISHABLE_KEY:-}#g" out/index.html

# Short links. Each visit shows in the access log under its own path, then the page forwards.
# On each release, change the tag in DOWNLOAD (the page's buttons all use /download/).
DOWNLOAD="https://github.com/benkilcoyne10-dev/tactwell/releases/tag/v0.1.4-beta.1"
link() {
  mkdir -p "out/$1"
  printf '<!doctype html><meta charset="utf-8"><title>Tactwell</title><meta name="robots" content="noindex"><meta http-equiv="refresh" content="0;url=%s"><link rel="canonical" href="%s"><p><a href="%s">Continue</a></p>\n' "$2" "$2" "$2" > "out/$1/index.html"
}
link download "$DOWNLOAD"
for s in hn reddit ig x yt; do link "$s" "/"; done
