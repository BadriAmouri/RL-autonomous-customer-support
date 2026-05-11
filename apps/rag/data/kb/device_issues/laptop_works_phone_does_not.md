## Laptop Has Internet But Phone Does Not (Same Wi-Fi)

**Category:** device_issues
**Languages:** en, fr, ar

When one device on the household Wi-Fi has full access and another device on the very same network does not, the line is healthy and the router is healthy — the problem is on the failing device. This is true whether the working device is the laptop and the failing one is the phone, or vice versa.

### Likely Causes

1. **Captive-portal redirect cached.** Phones often cache the "Sign in to network" page from another Wi-Fi (a café, a hotel) and try to redirect every page load. Forget the home network, rejoin, and the cached redirect is cleared.
2. **MAC filtering or parental controls.** If the router has a "Parental Control" rule blocking the phone — for example a bedtime schedule — the phone will associate to Wi-Fi normally but every web request is dropped. Check the router admin UI under "Parental Controls" or "Access Control".
3. **Power-saving radio mode.** Phones aggressively downclock the Wi-Fi radio when the screen is off and on some routers this triggers a disconnection bug. Toggle airplane mode off and back on.
4. **Private MAC address rotation.** iOS 14+ and Android 10+ rotate the MAC address per network, and if the rotated address has been blocklisted on the router (intentionally or not) the device cannot reach the internet. Turn off "Private Address" in the network settings for that SSID.

### Confirming the Diagnosis

Move the phone next to the laptop and run a speed test on both. If the phone's test fails specifically at the DNS-lookup step but the laptop's succeeds, it is one of the issues above. If both fail, the problem is the line.
