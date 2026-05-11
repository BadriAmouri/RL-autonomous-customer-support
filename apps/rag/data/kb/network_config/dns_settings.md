## DNS Settings and When to Change Them

**Category:** network_config
**Languages:** en, fr, ar

DNS (Domain Name System) is the address book of the internet — every time you type `algerietelecom.dz` your device must first ask a DNS server to translate the name into an IP address. Algeria Telecom's customers, by default, use the operator's own DNS servers. For most users this is fine, but a handful of common problems are caused or worsened by DNS issues.

### Symptoms of a DNS Problem

1. Most pages load, but a specific site times out with an error like "DNS_PROBE_FINISHED_NXDOMAIN".
2. Pages load very slowly the first time (sometimes ten seconds), then load fast once cached.
3. New apps cannot connect at all, while older apps still work — they hit different domain names.

A DNS issue can be confirmed by trying the same site from another network (a phone on mobile data, for instance). If the site works on mobile but not on home Wi-Fi, DNS is a likely cause.

### Alternative DNS Providers

Two free, fast, public DNS providers are widely used worldwide:

- **Cloudflare:** `1.1.1.1` and `1.0.0.1`. Marketed as the fastest globally; respects privacy.
- **Google:** `8.8.8.8` and `8.8.4.4`. Reliable, widely used, but Google logs queries.

### How to Change DNS

On the router (preferred — affects every device): admin UI → "WAN" or "Internet Settings" → "Primary DNS" / "Secondary DNS". Enter the values above and save. Power-cycle the router for the change to take effect on all devices.

On a single device: Settings → Network → Wi-Fi → details for the current SSID → DNS → "Manual". This affects only that one device on that one network.

### Switching Back

If a website that worked before breaks after changing DNS, switch back to "Automatic" or to the Algeria Telecom defaults (auto-acquired). Some content-distribution networks return different IPs depending on which DNS you query.
