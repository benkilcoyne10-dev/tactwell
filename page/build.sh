# Copies the page into out/ and fills in the feedback form's backend address and public key.
set -eu
rm -rf out && mkdir out
cp *.html *.png *.svg *.mp4 out/ 2>/dev/null || true
sed -i "s#__BACKEND_URL__#${AMPLIFY_BACKEND_URL:-}#g; s#__BACKEND_KEY__#${AMPLIFY_BACKEND_PUBLISHABLE_KEY:-}#g" out/index.html
