# Copies the page into out/ and fills in the feedback form's backend address and public key.
set -eu
rm -rf out && mkdir out
cp *.html *.png *.svg *.mp4 chat.js out/ 2>/dev/null || true
cp -r privacy out/   # privacy policy, linked from the Google sign-in screen
cp -r demo out/   # "Try it in your browser": static files and sample data, nothing sent back
cp -r almost out/   # the 40-second film
sed -i "s#__BACKEND_URL__#${AMPLIFY_BACKEND_URL:-}#g; s#__BACKEND_KEY__#${AMPLIFY_BACKEND_PUBLISHABLE_KEY:-}#g" out/index.html

# Download. The one-click zip is fetched from the GitHub release at build time and checked
# against its SHA-256; a mismatch fails the build and the live site stays as it was.
# On each release, change TAG, ASSET and SHA together (the page's buttons all use /download/).
TAG="v0.2.2.1-beta.1"
ASSET="tactwell-beta-oneclick-728b4b11.zip"
SHA="ef24b62777892d6d40f06ef2defb75af1878c219bd303953ed5a7b8786200337"
# Downloads per month served from here before the button switches to GitHub (142.2 MB each;
# 480 is about 68 GB, which leaves room under the free plan's 100 GB for the page itself).
CAP="${DOWNLOAD_CAP:-480}"
GITHUB="https://github.com/benkilcoyne10-dev/tactwell/releases/download/$TAG/$ASSET"
mkdir -p out/files
curl -fsSL --retry 3 -o "out/files/$ASSET" "$GITHUB"
echo "$SHA  out/files/$ASSET" | sha256sum -c -
mkdir -p out/download
cat > out/download/index.html <<HTML
<!doctype html><meta charset="utf-8"><title>Download Tactwell</title><meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width,initial-scale=1">
<noscript><meta http-equiv="refresh" content="0;url=$GITHUB"></noscript>
<p style="font:16px system-ui,sans-serif;margin:3em auto;max-width:30em">Your download is starting. <a id="go" href="$GITHUB">Use this link if it does not start.</a></p>
<script>
(async () => {
  const here = "/files/$ASSET", github = "$GITHUB", cap = $CAP;
  const api = "${AMPLIFY_BACKEND_URL:-}", key = "${AMPLIFY_BACKEND_PUBLISHABLE_KEY:-}";
  let to = github;
  try {
    const stop = new AbortController(); setTimeout(() => stop.abort(), 4000);
    const h = { apikey: key, "content-type": "application/json" };
    const r = await fetch(api + "/rest/downloads", { method: "POST", headers: { ...h, prefer: "return=representation" }, body: "{}", signal: stop.signal });
    const [row] = await r.json();
    const d = new Date(), month = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1)).toISOString();
    const [first] = await (await fetch(api + "/rest/downloads?select=id&order=id.asc&limit=1&created_at=gte." + month, { headers: h, signal: stop.signal })).json();
    if (row.id - first.id < cap) to = here;
  } catch (e) {}
  document.getElementById("go").href = to;
  location.replace(to);
})();
</script>
HTML

# Short links. Each visit shows in the access log under its own path, then the page goes to the home page.
link() {
  mkdir -p "out/$1"
  printf '<!doctype html><meta charset="utf-8"><title>Tactwell</title><meta name="robots" content="noindex"><meta http-equiv="refresh" content="0;url=%s"><link rel="canonical" href="%s"><p><a href="%s">Continue</a></p>\n' "$2" "$2" "$2" > "out/$1/index.html"
}
for s in hn reddit ig x yt; do link "$s" "/"; done
