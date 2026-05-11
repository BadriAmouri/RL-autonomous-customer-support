## ONT Reset Procedure

**Category:** fiber_modem
**Languages:** en, fr, ar

Resetting the Optical Network Terminal (ONT) is the most common first-line fix for fiber issues on the Algeria Telecom network: stuck PPPoE sessions, the modem still showing an old IP after a service change, a frozen admin interface, or one PC failing to acquire a DHCP lease when another works. There are two levels of reset and customers should always try the soft one first.

### Soft Reset (Power-Cycle)

A soft reset is just a clean power-cycle and preserves all configuration. Unplug the power adapter from the wall — not just from the modem — wait a full 30 seconds so capacitors fully drain, then reconnect. Wait two minutes for the ONT to re-register with the OLT and obtain a session. Most transient issues are cleared by this procedure alone.

### Factory Reset (Pinhole)

A factory reset wipes all customer configuration including any custom Wi-Fi SSID and password, port forwards, and IPv6 settings. Only use it when the soft reset fails or you no longer know the admin password. With a paperclip, press and hold the recessed RESET button on the back of the ONT for 10 seconds with the unit powered on. The lights will blink and the modem will reboot with factory defaults. After the reset, the admin password is whatever is printed on the bottom sticker (often `admin` / the serial number).

### After Reset

After a factory reset, re-enter the PPPoE credentials provided in your contract welcome letter if the ONT does not auto-provision. Restore your preferred Wi-Fi SSID and password from the admin web UI (typically at `http://192.168.1.1`).
