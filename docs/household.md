# House guide

A plain-language guide to the things this homelab runs for the household.
The home page, <https://home.paulynomial.com>, links to everything below.

## Before anything else: turn Tailscale on

Most of our private things (photos, movies, documents, music, house controls)
only open when Tailscale is on. Tailscale is the app that puts your phone or
laptop on our private network wherever you are.

1. Install **Tailscale** from the App Store (iPhone, iPad, Mac).
2. Sign in with the account Paul invited you with.
3. Flip the switch to **Connected**. Leave it on; it uses very little battery.

If a page says it "can't find the server", Tailscale is off nine times out of
ten. Addresses ending in `border-enigmatic.ts.net` need it. Addresses ending in
`paulynomial.com` or `alexispaul.net` work anywhere.

## What everything is

| You want to | Open | Needs Tailscale |
| --- | --- | --- |
| Look at or back up photos | [Photos](https://immich.border-enigmatic.ts.net) (Immich; there is a phone app too) | Yes |
| Watch a movie or show | Apple TV: the **Infuse** app. Elsewhere: [Movies & TV](https://jellyfin.border-enigmatic.ts.net) (Jellyfin) | Yes, away from the Apple TV |
| Get a new movie | [Add a movie](https://radarr.border-enigmatic.ts.net) (Radarr): search, press Add | Yes |
| Get a new show | [Add a TV show](https://sonarr.border-enigmatic.ts.net) (Sonarr): search, press Add | Yes |
| Read a book | [Books](https://books.paulynomial.com) (Grimmory) | No |
| Get a new book | [Find a book](https://shelfmark.border-enigmatic.ts.net) (Shelfmark); it lands in Books | Yes |
| Play music on the speakers | [Music](https://music.border-enigmatic.ts.net) (Music Assistant), or AirPlay / Spotify Connect straight from your phone | Yes for the page |
| Find a scanned letter or bill | [Documents](https://paperless.border-enigmatic.ts.net) (Paperless) | Yes |
| Lights and heaters | [House controls](http://homeassistant.border-enigmatic.ts.net:8123) (Home Assistant; there is a phone app too) | Yes |
| See who is at Tidewood | [Tidewood booking](https://tidewood.alexispaul.net) | No |

A movie or show you add takes anywhere from a few minutes to a few hours to
appear. Nothing you can press in Movies & TV deletes anything.

## When something is not working

1. Check Tailscale is **Connected**.
2. Open [Status](https://uptime.border-enigmatic.ts.net). Green means the
   service is up and the problem is probably on your device: close and reopen
   the app or page.
3. Red, or still stuck: tell Paul which thing and what you saw. A screenshot
   helps. You cannot break anything by trying again.

Ad blocking for the whole house is done by AdGuard. If a site you need is
blocked, tell Paul the address and he can allow it.
