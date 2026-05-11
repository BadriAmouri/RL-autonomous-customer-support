## Diagnosing Slow Internet Speed

**Category:** internet_speed
**Languages:** en, fr, ar

A complaint of "slow internet" almost always resolves to one of four very different problems, and the fix depends on which one it is. Run through this list before opening a ticket — the wrong fix wastes a service-call slot that another customer needs.

### Step 1: Test Where the Slowness Is

Run a speed test (`fast.com` or `speedtest.net`) from a device connected by Ethernet cable directly to the router. Note the download and upload numbers.

- If the wired test matches your contracted speed (within ~10 %), the problem is Wi-Fi inside your home, not the line.
- If the wired test is far below the contracted speed, the problem is the line itself or the router.

### Step 2: Most Common Causes

1. **Wi-Fi congestion.** Many devices share the same channel; speeds drop in the evening. Move to the 5 GHz band, or in the router admin UI change the 2.4 GHz channel to 1, 6, or 11.
2. **Distance from the router.** A weak signal lowers the achievable speed dramatically. See the signal-range guide.
3. **A single device hogging bandwidth.** A laptop running a torrent or a TV updating firmware can starve everything else. Check the router's device list for one device using all the upload or download.
4. **Network event upstream.** Slowness that affects the whole neighbourhood at the same time is an Algeria Telecom-side congestion event; check the operator's status page or social media.

### Step 3: Reset Path

If the wired test is far below contract and no upstream issue is reported, power-cycle the ONT and the router (separate units in most fiber installations), wait two minutes, then retest. Only after this should support be called.
