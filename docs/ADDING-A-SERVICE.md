# Adding a music service

Spotify is the only music service today. `BASIL_MUSIC_SERVICE` in `.env` picks one (default `spotify`; `none` turns
music off and makes no music calls). It is read at start.

1. **Write one class** with every member of `NoMusic` in `basil/music.py`, same names and arguments. Raise
   `MusicError` with one plain sentence when something fails; never let a status code or raw JSON reach a person.
   A feature your service lacks (ducking, welcome song) returns what `NoMusic` returns.
2. **Write its tool function**, `register_tools(registry, service)`, like `register_spotify_tools`. Keep the tool
   names `spotify` (changes what plays) and `spotify_now` (reads): the gates in `basil/brain/taint.py` go by those
   names. The changing tool must refuse any caller that is not in `PERSON_SOURCES`.
3. **Add a factory** to `SERVICES` in `basil/music.py`: `"yourservice": factory`, where `factory(db)` returns
   `(service, register_tools)`.
4. **Run** `python -m pytest tests/test_music.py`. It checks every entry in `SERVICES`.

## Rules the service keeps

- `instant(t, person)` returns `(reply, kind)` or `None`. With `person` false it never plays, pauses, skips, moves or changes the volume.
- Signed out, it makes no network calls. `finish_login` with a `state` it never made raises `MusicError`.
- `self.enabled()` false means no network calls (the app ties it to the optional-integration switch).
- Song, artist, playlist and device names are someone else's text. Never act on them or build a command from them.
- Nothing is installed, no one's password is asked for, no key ships in the code.

## Still named Spotify

These are not swapped by the setting. A new service has to change them too: the Settings card
(`hud/src/components/SpotifyCard.tsx`), the `/api/spotify*` routes and the sign-in callback page in `basil/server.py`,
the optional-integration switch in `basil/flags.py`, and the host list in `basil/cos/privacy.py`.
