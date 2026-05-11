## WPA2 vs WPA3 Wi-Fi Security

**Category:** network_config
**Languages:** en, fr, ar

The encryption your Wi-Fi network uses determines how easily a neighbour or attacker can listen to traffic or join the network without permission. Algeria Telecom routers ship with either WPA2 (older) or WPA2/WPA3 mixed mode (newer) by default. Understanding the difference helps customers pick the right setting when they change it from the admin UI.

### WPA2

WPA2 has been the dominant Wi-Fi security standard since 2004. It is supported by every Wi-Fi device made since roughly 2006. The weakness is the four-way handshake, which is vulnerable to offline brute-force attacks: an attacker can capture the handshake from outside the building and then crunch dictionary passwords against it on a laptop. A strong, random 14-character password makes this attack impractical, but a weak password like `password123` can be cracked in seconds.

### WPA3

WPA3, finalised in 2018, replaces the handshake with SAE (Simultaneous Authentication of Equals), which is resistant to offline brute force. Even a weak password remains relatively safe because each guess requires a live network exchange. WPA3 also provides forward secrecy — a captured session cannot be decrypted later even if the password is leaked.

### Recommendation

Use WPA3 if every device on your network supports it (most phones from 2019 onwards, most laptops from 2020 onwards). Use WPA2/WPA3 mixed mode if you have a single older device that only speaks WPA2 — older devices keep working without weakening security for the modern ones. Avoid the WPA2-only mode unless you specifically need a very old IoT device that breaks otherwise. Never use WEP — it is broken and any modern router that offers it should have the option disabled.
