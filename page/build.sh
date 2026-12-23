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
TAG="v0.2.4-beta.1"
ASSET="tactwell-beta-oneclick-ebe2bf1f.zip"
SHA="10203f78114e1e780fac966893fb08cb77e798b4263a686287031e6a2fae31f1"
# Downloads per month served from here before the button switches to GitHub (142.2 MB each;
# 480 is about 68 GB, which leaves room under the free plan's 100 GB for the page itself).
CAP="${DOWNLOAD_CAP:-480}"
GITHUB="https://github.com/benkilcoyne10-dev/tactwell/releases/download/$TAG/$ASSET"
mkdir -p out/files
curl -fsSL --retry 3 -o "out/files/$ASSET" "$GITHUB"
echo "$SHA  out/files/$ASSET" | sha256sum -c -
mkdir -p out/download
cat > out/download/index.html <<HTML
<!doctype html><html lang="en"><meta charset="utf-8"><title>Download Tactwell</title><meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width,initial-scale=1">
<noscript><meta http-equiv="refresh" content="0;url=$GITHUB"></noscript>
<style>
body{font:17px/1.55 system-ui,sans-serif;margin:3em auto;max-width:36em;padding:0 1.2em;color:#1b1f24;background:#fff}
h1{font-size:1.6em;margin:0 0 .3em}h2{font-size:1.15em;margin:1.8em 0 .4em}li{margin:.5em 0}code{font-size:.9em;overflow-wrap:anywhere}
@media(prefers-color-scheme:dark){body{color:#e8eaed;background:#14171a}a{color:#8ab4f8}}
</style>
<h1>Your download is starting</h1>
<p><a id="go" href="$GITHUB">Use this link if it does not start.</a> It is one zip file, about 140 MB, for Windows.</p>

<h2>Three steps</h2>
<ol>
<li><b>Unzip it.</b> Open your Downloads folder, right-click the zip and choose <b>Extract All</b>. Starting it from inside the zip does not work.</li>
<li><b>Open the folder named Tactwell</b> and double-click <b>Install Tactwell</b>.</li>
<li><b>Read the short terms and type agree.</b> Then press Enter once. Tactwell opens in your browser when it is ready. Free local chat is part of that and downloads about 2.5 GB. Type <b>none</b> instead if you want to look around first.</li>
</ol>

<h2>Windows will probably show a warning</h2>
<p>It says one of these:</p>
<ul>
<li><b>“The publisher could not be verified”</b>, with “Unknown Publisher”. If you got the file here, choose <b>Run</b>.</li>
<li><b>“Windows protected your PC”</b>. Choose <b>More info</b>, check that the name is Install Tactwell.cmd, then <b>Run anyway</b>.</li>
</ul>
<p>Windows shows this because Tactwell is not signed. Signing needs a certificate that a publisher pays for, and this is an early version made by one developer who has not bought one. The warning does not mean Windows found something wrong. It also does not mean Windows checked the file and found it safe. So go on only if the zip came from this page or from the <a href="https://github.com/benkilcoyne10-dev/tactwell/releases">release page</a>.</p>
<p>If Windows or your antivirus blocks the file and offers no way to go on, stop there and <a href="/#feedback">tell us what it said</a>. Please leave every protection on.</p>

<h2>Want to be sure it is the real file?</h2>
<p>Open PowerShell and run this line:</p>
<p><code>Get-FileHash "\$HOME\Downloads\\$ASSET"</code></p>
<p>The long code it prints should be the same as this one, in capital or small letters:</p>
<p><code>$SHA</code></p>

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
