## Wi-Fi Says Connected But No Internet

**Category:** device_issues
**Languages:** en, fr, ar

A device shows the Wi-Fi icon as connected — full bars — but pages do not load and apps spin. This is the single most common ticket in the device-issues category. The Wi-Fi indicator only tells you that the device is associated with the router. It does *not* tell you that the router itself has working internet, that the device has been given an IP address, or that DNS is resolving names.

### Two-Step Diagnostic

1. **Check another device.** If a phone in the same room loads pages but the laptop does not, the issue is the laptop. If neither device loads pages, the issue is the router or the line.
2. **Forget and rejoin the network on the failing device.** On most operating systems this clears a stuck DHCP lease and is enough to recover.

### When Only One Device Fails

The most common causes, in order:

1. The device has a stuck DHCP lease and never got a valid IP. Forget the network and rejoin, or run `ipconfig /release && ipconfig /renew` on Windows.
2. A VPN client is still active and the VPN endpoint is unreachable. Disconnect the VPN.
3. The device's clock is wrong by more than a few minutes, which breaks HTTPS. Set the clock to "automatic".
4. The device's saved DNS server is unreachable. Set DNS to "automatic" or to Cloudflare (`1.1.1.1`) / Google (`8.8.8.8`).

### When All Devices Fail

The router has Wi-Fi but no internet. Look at the lights: if the WAN/Internet light is off or red, the upstream connection is down. Power-cycle the ONT and the router. If the WAN light stays red after a full reboot, log a ticket — the line itself is the issue.
