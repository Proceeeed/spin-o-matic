# Security

## Reporting a problem
Please report security problems privately, not in a public issue: on GitHub, open the **Security** tab of this repository and choose
**Report a vulnerability**. Say which version you run (the Docker tag, or the commit), and how the problem can be reproduced.

This is a one-person project, made in spare time. I will answer as soon as I can, and say when a fix is out.

## What to expect from the jukebox
- It is built for a **home network**. Guests pick songs with no login, by design, so anyone who can reach it can queue, skip and change the
  deck. Do not expose it to the internet.
- Building decks, removing songs and the settings are behind a **host PIN**. Wrong guesses pause the sign-in for longer each time.
- Requests from other websites are refused, and only the addresses it knows are accepted (see `JUKEBOX_HOSTS` in `.env.example`).
- It only reads your music and Navidrome's database. Your files are never changed or uploaded.

Supported: the newest release only.
