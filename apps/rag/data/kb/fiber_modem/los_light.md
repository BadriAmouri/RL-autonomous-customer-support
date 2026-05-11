## LOS Light Blinking Red on Fiber Modem

**Category:** fiber_modem
**Languages:** en, fr, ar

The LOS (Loss of Signal) indicator on an Algeria Telecom fiber modem blinks red when the optical path between the customer's ONT and the OLT at the exchange is interrupted. A blinking red LOS almost always means the fiber signal is not reaching the modem, and the cause is one of three things: a physical break or sharp bend in the fiber drop cable, a dirty or loose SC/APC connector at the ONT port, or an outage on the upstream side that the customer cannot fix from home. A solid red LOS that does not blink indicates the same loss condition has been continuous since the last power-cycle. None of the diagnostic steps below require opening the modem or removing the optical pigtail; they are all safe for a regular customer to perform.

### Diagnostic Steps

1. Look at the fiber cable running into the back of the modem. It must enter in a gentle curve with no kinks. Even a 90-degree bend can reduce light by 3 dB and trigger LOS.
2. Unscrew the SC/APC connector at the ONT port, inspect the ferrule tip for dust, and re-seat it firmly until it clicks.
3. Power-cycle the ONT: unplug the power adapter for 30 seconds, then plug it back in. Wait two minutes for the modem to re-register with the OLT.
4. If the LOS light is still red after 5 minutes of being fully booted, the fault is upstream — log a ticket with Algeria Telecom support; do not keep power-cycling, as repeated registration attempts can mask the real diagnostic.

### When to Call Support

Call support if LOS stays red after one full power-cycle and a connector re-seat, or if other homes in the neighbourhood report the same outage.
